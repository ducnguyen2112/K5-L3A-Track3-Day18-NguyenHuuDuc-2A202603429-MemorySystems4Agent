from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import agent_advanced as advanced_module
import agent_baseline as baseline_module
import benchmark
from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import load_config
from memory_store import MemoryDecayPolicy, estimate_tokens, extract_profile_candidates, thread_key

pytestmark = pytest.mark.cp5


def bonus_config(tmp_path: Path, **changes):
    return replace(load_config(tmp_path), state_dir=tmp_path / 'state', **changes)


@pytest.mark.parametrize('threshold,expected', [(0.3, 'Sa Đéc'), (0.7, 'Pleiku')])
def test_confidence_threshold_changes_persistent_memory(tmp_path, threshold, expected):
    config = bonus_config(tmp_path, confidence_threshold=threshold)
    agent = AdvancedAgent(config, force_offline=True)
    agent.reply('a', 'learn', 'Mình đang sống ở Pleiku.')
    result = agent.reply('a', 'learn', 'Có lẽ mình đang sống ở Sa Đéc.')
    assert result['memory_decisions'][0]['confidence'] == 0.4
    assert result['memory_decisions'][0]['accepted'] == (threshold <= 0.4)
    restarted = AdvancedAgent(config, force_offline=True)
    assert restarted.profile_store.facts('a')['location'] == expected
    assert expected in restarted.reply('a', 'fresh', 'Hiện tại mình ở đâu?')['response']
    corrected = restarted.reply('a', 'correction', 'Mình đính chính: giờ mình đang ở Sa Đéc.')
    assert corrected['memory_decisions'][0]['accepted']
    assert restarted.profile_store.facts('a')['location'] == 'Sa Đéc'


def test_confidence_is_scored_per_sentence():
    candidates = extract_profile_candidates('Có lẽ mình ở Pleiku. Mình tên là Khánh Ly.')
    assert [(item.field, item.confidence) for item in candidates] == [('location', 0.4), ('name', 0.95)]


@pytest.mark.parametrize('message', [
    'Mình đang sống ở Pleiku phải không?',
    'Giả sử mình sống ở Sa Đéc.',
    'Mình làm họa sĩ chỉ là câu đùa.',
    'Hà Nội chỉ là nơi đi họp, mình không sống ở đó.',
])
def test_hard_exclusions_still_apply_at_zero_threshold(tmp_path, message):
    agent = AdvancedAgent(bonus_config(tmp_path, confidence_threshold=0), force_offline=True)
    agent.reply('a', 'test', message)
    assert agent.profile_store.facts('a') == {}


def test_low_confidence_fact_cannot_reenter_through_summary(tmp_path):
    config = bonus_config(tmp_path, compact_threshold_tokens=60, compact_keep_messages=2)
    agent = AdvancedAgent(config, force_offline=True)
    agent.reply('a', 'long', 'Có lẽ đồ uống yêu thích là trà sen.')
    for index in range(8):
        agent.reply('a', 'long', 'Ghi chú về độ trễ và lịch sử hội thoại. ' * 12 + str(index))
    answer = agent.reply('a', 'long', 'Đồ uống yêu thích là gì?')['response']
    assert 'trà sen' not in answer
    assert 'favorite_drink' not in agent.profile_store.facts('a')
    assert agent.compaction_count('long') > 0


def test_decay_survives_restart_and_queries_do_not_refresh_memory(tmp_path):
    config = bonus_config(tmp_path)
    clock = [0.0]
    policy = MemoryDecayPolicy()
    agent = AdvancedAgent(config, force_offline=True)
    agent.configure_decay(policy, clock=lambda: clock[0])
    agent.reply('a', 'learn', 'Mình tên là Khánh Ly. Đồ uống yêu thích là trà sen.')
    for day, remembered in [(0, True), (7, True), (14, False)]:
        clock[0] = day * 86400.0
        restarted = AdvancedAgent(config, force_offline=True)
        restarted.configure_decay(policy, clock=lambda: clock[0])
        answer = restarted.reply('a', f'day:{day}', 'Mình tên gì và đồ uống yêu thích là gì?')['response']
        assert ('trà sen' in answer) == remembered
        assert 'Khánh Ly' in answer  # Identity is explicitly protected by the default policy.
        assert restarted.profile_store.read_metadata('a')['favorite_drink']['confirmed_at'] == 0
    # Decay is a retrieval policy, not destruction of the persisted assertion.
    assert restarted.profile_store.facts('a')['favorite_drink'] == 'trà sen'
    restarted.reply('a', 'confirm', 'Đồ uống yêu thích là trà sen.')
    assert 'trà sen' in restarted.reply('a', 'fresh', 'Đồ uống yêu thích là gì?')['response']
    metadata = restarted.profile_store.read_metadata('a')['favorite_drink']
    assert metadata['confirmed_at'] == 14 * 86400 and metadata['confirmations'] == 2


def test_expired_fact_cannot_reappear_from_old_thread_summary(tmp_path):
    config = bonus_config(tmp_path, compact_threshold_tokens=60, compact_keep_messages=2)
    clock = [0.0]
    agent = AdvancedAgent(config, force_offline=True)
    agent.configure_decay(MemoryDecayPolicy(), clock=lambda: clock[0])
    agent.reply('a', 'long', 'Đồ uống yêu thích là trà sen.')
    for index in range(8):
        agent.reply('a', 'long', 'Ghi chú hệ thống phần mềm và giám sát. ' * 12 + str(index))
    assert agent.compaction_count('long') > 0
    clock[0] = 14 * 86400.0
    answer = agent.reply('a', 'long', 'Đồ uống yêu thích là gì?')['response']
    assert 'trà sen' not in answer
    assert 'trà sen' not in json.dumps(agent._live_messages('a', 'long'), ensure_ascii=False)


def test_reconfirmation_keeps_fact_active_longer(tmp_path):
    config = bonus_config(tmp_path)
    clock = [0.0]
    agent = AdvancedAgent(config, force_offline=True)
    agent.configure_decay(MemoryDecayPolicy(), clock=lambda: clock[0])
    for user in ('frequent', 'untouched'):
        agent.reply(user, 'learn', 'Đồ uống yêu thích là trà sen.')
    clock[0] = 7 * 86400.0
    agent.reply('frequent', 'confirm', 'Đồ uống yêu thích là trà sen.')
    clock[0] = 14 * 86400.0
    assert 'trà sen' in agent.reply('frequent', 'fresh', 'Đồ uống yêu thích là gì?')['response']
    assert 'trà sen' not in agent.reply('untouched', 'fresh', 'Đồ uống yêu thích là gì?')['response']


def test_decay_is_opt_in_and_can_be_disabled(tmp_path):
    config = bonus_config(tmp_path)
    agent = AdvancedAgent(config, force_offline=True)
    clock = [0.0]
    agent.configure_decay(None, clock=lambda: clock[0])
    agent.reply('a', 'learn', 'Đồ uống yêu thích là trà sen.')
    clock[0] = 365 * 86400.0
    assert 'trà sen' in agent.reply('a', 'fresh', 'Đồ uống yêu thích là gì?')['response']
    agent.configure_decay(MemoryDecayPolicy())
    assert 'trà sen' not in agent.reply('a', 'decayed', 'Đồ uống yêu thích là gì?')['response']
    agent.configure_decay(None)
    assert 'trà sen' in agent.reply('a', 'restored', 'Đồ uống yêu thích là gì?')['response']


@pytest.mark.parametrize('half_life', [0, -1, float('inf'), float('nan')])
def test_invalid_decay_policies_are_rejected(half_life):
    with pytest.raises(ValueError):
        MemoryDecayPolicy(half_life_days=half_life)


class FakeModel:
    """Unit-test double only. Never used to produce live-provider evidence."""

    def __init__(self):
        self.calls = []
        self.fail = False

    def invoke(self, messages):
        self.calls.append(deepcopy(messages))
        if self.fail:
            raise ValueError('sk-fake-value-must-not-appear-in-errors')
        return SimpleNamespace(content='Phản hồi từ model thử nghiệm.',
                               usage_metadata={'input_tokens': 17, 'output_tokens': 6, 'total_tokens': 23})


@pytest.mark.parametrize('agent_class,module', [(BaselineAgent, baseline_module), (AdvancedAgent, advanced_module)])
def test_live_routing_and_exact_prompt_accounting(tmp_path, monkeypatch, agent_class, module):
    model = FakeModel()
    config = bonus_config(tmp_path, live_mode=True)
    received = []
    def factory(provider):
        received.append(provider)
        return model
    monkeypatch.setattr(module, 'build_chat_model', factory)
    agent = agent_class(config)
    result = agent.reply('a', 'one', 'Mình tên là Khánh Ly.')
    assert received == [config.model]
    assert result['mode'] == 'live' and len(model.calls) == 1
    assert result['provider_usage'] == {'input_tokens': 17, 'output_tokens': 6, 'total_tokens': 23}
    assert result['prompt_tokens'] == sum(estimate_tokens(item['content']) for item in model.calls[0])
    assert agent.prompt_token_usage('one') == result['prompt_tokens']
    assert model.calls[0][-1] == {'role': 'user', 'content': 'Mình tên là Khánh Ly.'}


@pytest.mark.parametrize('agent_class,module', [(BaselineAgent, baseline_module), (AdvancedAgent, advanced_module)])
def test_force_offline_never_builds_a_provider(tmp_path, monkeypatch, agent_class, module):
    def forbidden(*args, **kwargs):
        raise AssertionError('Offline mode must not construct a live provider')
    monkeypatch.setattr(module, 'build_chat_model', forbidden)
    agent = agent_class(bonus_config(tmp_path, live_mode=True), force_offline=True)
    assert agent.reply('a', 'one', 'Xin chào')['mode'] == 'offline'


def test_live_payload_contains_profile_summary_and_current_message_once(tmp_path, monkeypatch):
    model = FakeModel()
    monkeypatch.setattr(advanced_module, 'build_chat_model', lambda provider: model)
    agent = AdvancedAgent(bonus_config(tmp_path, live_mode=True, compact_threshold_tokens=70, compact_keep_messages=2))
    agent.reply('a', 'long', 'Mình tên là Khánh Ly. Mình sống ở Pleiku.')
    for index in range(5):
        agent.reply('a', 'long', 'Ghi chú hạ tầng và đo độ trễ. ' * 12 + str(index))
    question = 'Mình tên gì?'
    result = agent.reply('a', 'long', question)
    payload = model.calls[-1]
    assert sum(item['role'] == 'user' and item['content'] == question for item in payload) == 1
    assert any(item['content'].startswith('Hồ sơ hiện tại:') and 'Khánh Ly' in item['content'] for item in payload)
    assert any(item['content'].startswith('Tóm tắt lịch sử:') for item in payload)
    assert result['prompt_tokens'] == sum(estimate_tokens(item['content']) for item in payload)


def test_live_baseline_does_not_send_facts_into_a_fresh_thread(tmp_path, monkeypatch):
    model = FakeModel()
    monkeypatch.setattr(baseline_module, 'build_chat_model', lambda provider: model)
    agent = BaselineAgent(bonus_config(tmp_path, live_mode=True))
    agent.reply('a', 'old', 'Mình tên là Khánh Ly.')
    agent.reply('a', 'fresh', 'Mình tên gì?')
    assert 'Khánh Ly' not in json.dumps(model.calls[-1], ensure_ascii=False)
    assert agent.memory_file_size('a') == 0


@pytest.mark.parametrize('agent_class,module', [(BaselineAgent, baseline_module), (AdvancedAgent, advanced_module)])
def test_failed_live_calls_do_not_duplicate_history_or_counters(tmp_path, monkeypatch, agent_class, module):
    model = FakeModel()
    monkeypatch.setattr(module, 'build_chat_model', lambda provider: model)
    agent = agent_class(bonus_config(tmp_path, live_mode=True))
    agent.reply('a', 'one', 'Xin chào')
    usage_before = agent.token_usage('one'), agent.prompt_token_usage('one')
    model.fail = True
    with pytest.raises(RuntimeError) as error:
        agent.reply('a', 'one', 'Lượt bị lỗi')
    assert 'sk-fake-value' not in str(error.value)
    assert (agent.token_usage('one'), agent.prompt_token_usage('one')) == usage_before
    model.fail = False
    agent.reply('a', 'one', 'Lượt bị lỗi')
    assert sum(item['content'] == 'Lượt bị lỗi' for item in model.calls[-1]) == 1


def test_live_comparison_preflight_does_not_claim_success(tmp_path):
    result = benchmark.run_live_comparison(bonus_config(tmp_path, live_mode=False))
    assert result['live_verified'] is False
    assert result['status'] == 'configuration_required'


@pytest.mark.parametrize('usage,expected', [
    ({'input_tokens': 7, 'output_tokens': 3, 'total_tokens': None}, {'input_tokens': 7, 'output_tokens': 3, 'total_tokens': 10}),
    ({'input_tokens': 7, 'output_tokens': 3}, {'input_tokens': 7, 'output_tokens': 3, 'total_tokens': 10}),
    ({}, None),
])
def test_provider_usage_is_separate_and_missing_usage_is_not_zero(usage, expected):
    model = SimpleNamespace(invoke=lambda messages: SimpleNamespace(content='ok', usage_metadata=usage))
    answer, recorded = baseline_module.invoke_live_model(model, [{'role': 'user', 'content': 'test'}])
    assert answer == 'ok' and recorded == expected


def test_live_comparison_protocol_with_mock_provider(tmp_path, monkeypatch):
    model = FakeModel()
    monkeypatch.setattr(baseline_module, 'build_chat_model', lambda provider: model)
    monkeypatch.setattr(advanced_module, 'build_chat_model', lambda provider: model)
    result = benchmark.run_live_comparison(bonus_config(tmp_path, live_mode=True))
    assert result['live_verified']
    assert len(model.calls) == 10
    assert [(entry['mode'], entry['metrics']['agent_name']) for entry in result['comparisons']] == [
        ('offline', 'Baseline'), ('offline', 'Advanced'), ('live', 'Baseline'), ('live', 'Advanced')]
    live = [entry for entry in result['comparisons'] if entry['mode'] == 'live']
    assert all(entry['calls_with_usage'] == 5 for entry in live)
    assert all(entry['provider_usage']['total_tokens'] == 115 for entry in live)
    assert all(set(message) == {'role', 'content'} for call in model.calls for message in call)


def test_memory_bonus_evidence_is_repeatable(tmp_path):
    config = bonus_config(tmp_path)
    first = benchmark.run_memory_bonus(config)
    second = benchmark.run_memory_bonus(config)
    assert first == second
    assert first['confidence']['low_threshold']['profile']['location'] == 'Sa Đéc'
    assert first['confidence']['high_threshold']['profile']['location'] == 'Pleiku'
    assert first['decay']['snapshots'][2]['strength'] < 0.3
    assert first['decay']['metadata_bytes'] > 0
