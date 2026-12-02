from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import unicodedata

import pytest

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import load_config
from memory_store import (
    CompactMemoryManager, UserProfileStore, estimate_tokens, extract_profile_updates,
    thread_key,
)


def make_config(tmp_path: Path):
    return replace(load_config(tmp_path), state_dir=tmp_path / "state",
                   compact_threshold_tokens=160, compact_keep_messages=2, live_mode=False)


def test_user_markdown_read_write_edit(tmp_path: Path) -> None:
    store = UserProfileStore(tmp_path / "profiles")
    assert store.read_text("new-user") == ""
    path = store.write_text("user", "Tên: Bảo Trâm\nNơi ở: Pleiku và Pleiku\n")
    store.write_text("User", "Hồ sơ độc lập")
    assert store.path_for("User") != path
    assert store.edit_text("user", "Pleiku", "Sa Đéc") is True
    assert store.read_text("user") == "Tên: Bảo Trâm\nNơi ở: Sa Đéc và Pleiku\n"
    assert store.edit_text("user", "không tồn tại", "X") is False
    assert store.file_size("user") == len(store.read_text("user").encode("utf-8"))
    assert UserProfileStore(store.root_dir).read_text("user") == store.read_text("user")
    assert store.read_text("User") == "Hồ sơ độc lập"


def test_compact_trigger(tmp_path: Path) -> None:
    manager = CompactMemoryManager(threshold_tokens=100, keep_messages=2)
    original = [{"role": "user", "content": "Mình tên là Bảo Trâm."}]
    original += [{"role": "user", "content": "Nhật ký triển khai hệ thống và các bước kiểm tra. " * 12 + str(i)}
                 for i in range(12)]
    for item in original:
        manager.append("long", item["role"], item["content"])
    context = manager.context("long")
    assert context["messages"] == original[-2:]
    assert context["compactions"] >= 2
    assert "Bảo Trâm" in context["summary"]
    assert len(context["summary"]) < sum(len(item["content"]) for item in original[:-2])
    assert manager.context("other")["messages"] == []
    assert manager.compaction_count("other") == 0


def test_cross_session_recall(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    baseline = BaselineAgent(config, force_offline=True)
    advanced = AdvancedAgent(config, force_offline=True)
    taught = "Mình tên là Bảo Trâm. Mình sống ở Pleiku. Mình làm kỹ sư điện."
    for agent in (baseline, advanced):
        agent.reply("first", "learn", taught)
        assert "Bảo Trâm" in agent.reply("first", "learn", "Mình tên gì?")["response"]
    restarted = AdvancedAgent(config, force_offline=True)
    answer = restarted.reply("first", "fresh", "Mình tên gì, ở đâu và làm nghề gì?")["response"]
    assert all(value in answer for value in ("Bảo Trâm", "Pleiku", "kỹ sư điện"))
    assert "Bảo Trâm" not in baseline.reply("first", "fresh", "Mình tên gì?")["response"]
    restarted.reply("second", "fresh", "Mình tên là Khải Hoàng. Mình ở Sa Đéc.")
    first = restarted.reply("first", "fresh", "Mình tên gì và ở đâu?")["response"]
    assert "Bảo Trâm" in first and "Pleiku" in first
    assert "Khải Hoàng" not in first and "Sa Đéc" not in first


def test_compact_reduces_prompt_load_on_long_thread(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    baseline = BaselineAgent(config, force_offline=True)
    advanced = AdvancedAgent(config, force_offline=True)
    for i in range(25):
        message = "Nhật ký giám sát độ trễ và chất lượng hệ thống trong ngày. " * 10 + str(i)
        baseline.reply("reader", "long", message)
        advanced.reply("reader", "long", message)
    assert advanced.compaction_count("long") > 1
    assert 0 < advanced.prompt_token_usage("long") < baseline.prompt_token_usage("long")


@pytest.mark.parametrize("user", ["../escape", "..\\escape", "C:/escape", "", ".."])
def test_unsafe_user_ids_are_rejected(tmp_path: Path, user: str) -> None:
    with pytest.raises(ValueError):
        UserProfileStore(tmp_path / "profiles").write_text(user, "outside")
    assert not (tmp_path / "escape").exists()


@pytest.mark.parametrize("agent_class", [BaselineAgent, AdvancedAgent])
def test_same_thread_name_does_not_mix_users(tmp_path: Path, agent_class) -> None:
    agent = agent_class(make_config(tmp_path), force_offline=True)
    agent.reply("a", "shared", "Mình tên là Ánh Dương.")
    agent.reply("b", "shared", "Mình tên là Nhật Minh.")
    answer = agent.reply("a", "shared", "Mình tên gì?")["response"]
    assert "Ánh Dương" in answer and "Nhật Minh" not in answer


def test_correction_and_question_leave_only_current_facts(tmp_path: Path) -> None:
    agent = AdvancedAgent(make_config(tmp_path), force_offline=True)
    agent.reply("writer", "old", "Mình ở Pleiku. Mình làm kỹ sư điện.")
    agent.reply("writer", "update", "Mình không còn ở Pleiku, giờ mình chuyển sang sống ở Sa Đéc.")
    agent.reply("writer", "update", "Mình không còn làm kỹ sư điện nữa, giờ chuyển sang giáo viên.")
    before = agent.profile_store.read_text("writer")
    agent.reply("writer", "question", "Mình đang ở Pleiku và làm kỹ sư điện phải không?")
    assert agent.profile_store.read_text("writer") == before
    answer = agent.reply("writer", "fresh", "Hiện tại mình ở đâu và làm nghề gì?")["response"]
    assert "Sa Đéc" in answer and "giáo viên" in answer
    assert "Pleiku" not in answer and "kỹ sư điện" not in answer


def test_prompt_counts_profile_and_current_message_once(tmp_path: Path) -> None:
    config = replace(make_config(tmp_path), compact_threshold_tokens=100_000)
    agent = AdvancedAgent(config, force_offline=True)
    agent.reply("reader", "one", "Mình tên là Ánh Dương.")
    before = agent.compact_memory.context(thread_key("reader", "one"))
    profile = agent.profile_store.read_text("reader")
    message = "Mình tên gì?"
    expected_prompt = (estimate_tokens(profile) + estimate_tokens(before["summary"])
                       + sum(estimate_tokens(item["content"]) for item in before["messages"])
                       + estimate_tokens(message))
    previous = agent.prompt_token_usage("one")
    result = agent.reply("reader", "one", message)
    assert result["prompt_tokens"] == expected_prompt
    assert agent.prompt_token_usage("one") - previous == expected_prompt


def test_compact_on_off_preserves_recall_while_reducing_prompt(tmp_path: Path) -> None:
    small = AdvancedAgent(make_config(tmp_path / "compact"), force_offline=True)
    large = AdvancedAgent(replace(make_config(tmp_path / "full"), compact_threshold_tokens=1_000_000), force_offline=True)
    for agent in (small, large):
        agent.reply("reader", "long", "Mình tên là Thảo Vy. Mình ở Pleiku.")
        for i in range(15):
            agent.reply("reader", "long", "Ghi chú về việc đo tài nguyên và theo dõi độ trễ. " * 12 + str(i))
        agent.reply("reader", "long", "Giờ mình đang ở Sa Đéc chứ không còn ở Pleiku.")
        answer = agent.reply("reader", "long", "Mình tên gì và ở đâu?")["response"]
        assert "Thảo Vy" in answer and "Sa Đéc" in answer and "Pleiku" not in answer
    assert small.compaction_count("long") > 0
    assert large.compaction_count("long") == 0
    assert small.prompt_token_usage("long") < large.prompt_token_usage("long")


def test_extraction_accepts_unicode_and_ignores_hypotheticals() -> None:
    message = unicodedata.normalize("NFD", "Mình tên là Ánh Dương. Mình sống ở Sa Đéc.")
    assert extract_profile_updates(message)["name"] == "Ánh Dương"
    assert extract_profile_updates(message)["location"] == "Sa Đéc"
    assert extract_profile_updates("Nếu mình sống ở Tokyo thì sao?") == {}
    assert extract_profile_updates("Mình đang sống ở Tokyo phải không?") == {}


@pytest.mark.parametrize("question", [
    "Nhắc lại giúp mình tên và nghề nghiệp.",
    "Bạn thử nhớ lại đồ uống yêu thích của mình là gì.",
    "Nhắc lại giúp mình: tên, món ăn yêu thích và mình nuôi con gì.",
    "Mình tên gì.",
])
def test_recall_requests_without_question_marks_do_not_edit_profiles(tmp_path: Path, question: str) -> None:
    agent = AdvancedAgent(make_config(tmp_path), force_offline=True)
    agent.reply("a", "learn", "Mình tên là Mỹ Hạnh. Đồ uống yêu thích là trà sen. Mình nuôi một bé mèo.")
    original = agent.profile_store.read_text("a")
    answer = agent.reply("a", "recall", question)["response"]
    assert agent.profile_store.read_text("a") == original
    if "tên" in question:
        assert "Mỹ Hạnh" in answer


def test_work_venue_does_not_replace_residence(tmp_path: Path) -> None:
    agent = AdvancedAgent(make_config(tmp_path), force_offline=True)
    agent.reply("a", "learn", "Mình sống ở Pleiku.")
    agent.reply("a", "work", "Hôm nay mình làm việc ở quán trà gần bờ hồ.")
    agent.reply("a", "work", "Mình đang làm việc ở Tokyo.")
    assert agent.profile_store.facts("a")["location"] == "Pleiku"
    agent.reply("a", "move", "Mình đang làm việc ở Sa Đéc vài tháng để gặp nhóm thường xuyên hơn.")
    assert agent.profile_store.facts("a")["location"] == "Sa Đéc"


def test_summary_keeps_latest_fact_across_repeated_compaction() -> None:
    manager = CompactMemoryManager(threshold_tokens=60, keep_messages=2)
    manager.append("one", "user", "Mình tên là Mai Chi. Mình ở Pleiku.")
    for i in range(8):
        manager.append("one", "user", "Ghi chú đo hiệu năng và tài nguyên. " * 15 + str(i))
    manager.append("one", "user", "Giờ mình đang ở Sa Đéc chứ không còn ở Pleiku.")
    for i in range(8):
        manager.append("one", "user", "Thêm bối cảnh đo thời gian phản hồi. " * 15 + str(i))
    summary = manager.context("one")["summary"]
    assert "Mai Chi" in summary and "Sa Đéc" in summary
    assert "Pleiku" not in summary
    assert manager.compaction_count("one") > 2


def test_assistant_only_history_still_creates_a_summary() -> None:
    manager = CompactMemoryManager(threshold_tokens=40, keep_messages=1)
    manager.append("one", "assistant", "Hướng dẫn sao lưu trước khi cập nhật. " * 10)
    manager.append("one", "assistant", "Bước gần nhất")
    assert "sao lưu" in manager.context("one")["summary"]
    assert manager.context("one")["messages"] == [{"role": "assistant", "content": "Bước gần nhất"}]
