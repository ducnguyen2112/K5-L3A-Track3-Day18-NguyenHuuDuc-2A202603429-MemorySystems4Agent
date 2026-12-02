from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import re
import time
import unicodedata
from typing import Any, Callable

from agent_baseline import LIVE_SYSTEM_PROMPT, invoke_live_model
from config import LabConfig, load_config
from memory_store import (
    CompactMemoryManager, MemoryDecayPolicy, UserProfileStore, estimate_tokens,
    extract_profile_candidates, offline_answer, parse_facts, render_facts,
    select_profile_updates, thread_key,
)
from model_provider import build_chat_model


@dataclass
class AgentContext:
    user_id: str
    memory_path: str


class AdvancedAgent:
    """Persistent facts, confidence gating, optional decay, and compact history."""

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.profile_store = UserProfileStore(self.config.state_dir / "profiles")
        self.compact_memory = CompactMemoryManager(
            threshold_tokens=self.config.compact_threshold_tokens,
            keep_messages=self.config.compact_keep_messages,
            confidence_threshold=self.config.confidence_threshold,
        )
        self.thread_tokens: dict[str, int] = {}
        self.thread_prompt_tokens: dict[str, int] = {}
        self._thread_keys: dict[str, set[str]] = {}
        self.decay_policy: MemoryDecayPolicy | None = None
        self.clock: Callable[[], float] = time.time
        self.langchain_agent = None
        if self.config.live_mode and not self.force_offline:
            self.langchain_agent = self._maybe_build_langchain_agent()

    def configure_decay(self, policy: MemoryDecayPolicy | None, clock: Callable[[], float] | None = None) -> None:
        """Opt in without modifying the frozen LabConfig; tests can inject time."""
        self.decay_policy = policy
        if clock is not None:
            self.clock = clock

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        return self._run_turn(user_id, thread_id, message, self.langchain_agent is not None)

    def token_usage(self, thread_id: str) -> int:
        return sum(self.thread_tokens.get(key, 0) for key in self._thread_keys.get(thread_id, ()))

    def prompt_token_usage(self, thread_id: str) -> int:
        return sum(self.thread_prompt_tokens.get(key, 0) for key in self._thread_keys.get(thread_id, ()))

    def memory_file_size(self, user_id: str) -> int:
        # Keep the core contract: this metric measures Markdown profile bytes.
        return self.profile_store.file_size(user_id)

    def compaction_count(self, thread_id: str) -> int:
        return sum(self.compact_memory.compaction_count(key) for key in self._thread_keys.get(thread_id, ()))

    def _reply_offline(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        return self._run_turn(user_id, thread_id, message, False)

    def _run_turn(self, user_id: str, thread_id: str, message: str, live: bool) -> dict[str, Any]:
        key = thread_key(user_id, thread_id)
        candidates = extract_profile_candidates(message)
        accepted = [item for item in candidates if item.confidence >= self.config.confidence_threshold]
        self.profile_store.remember(user_id, accepted, self.clock())
        previous = deepcopy(self.compact_memory.state.get(key))
        try:
            self.compact_memory.append(key, "user", message)
            usage = None
            if live:
                messages = self._live_messages(user_id, thread_id)
                prompt_tokens = sum(estimate_tokens(item["content"]) for item in messages)
                answer, usage = invoke_live_model(self.langchain_agent, messages)
            else:
                prompt_tokens = self._estimate_prompt_context_tokens(user_id, thread_id)
                answer = self._offline_response(user_id, thread_id, message)
            self.compact_memory.append(key, "assistant", answer)
        except Exception:
            if previous is None:
                self.compact_memory.state.pop(key, None)
            else:
                self.compact_memory.state[key] = previous
            # Accepted user assertions remain in the profile even if generation fails.
            raise
        self._thread_keys.setdefault(thread_id, set()).add(key)
        self.thread_tokens[key] = self.thread_tokens.get(key, 0) + estimate_tokens(message) + estimate_tokens(answer)
        self.thread_prompt_tokens[key] = self.thread_prompt_tokens.get(key, 0) + prompt_tokens
        return {"response": answer, "prompt_tokens": prompt_tokens, "mode": "live" if live else "offline",
                "provider_usage": usage,
                "memory_decisions": [{"field": item.field, "value": item.value, "confidence": item.confidence,
                                      "accepted": item.confidence >= self.config.confidence_threshold}
                                     for item in candidates]}

    def _memory_context(self, user_id: str, thread_id: str) -> tuple[str, dict, dict, set[str]]:
        context = self.compact_memory.context(thread_key(user_id, thread_id))
        active, expired = self.profile_store.active_facts(user_id, self.decay_policy, self.clock())
        profile = self.profile_store.read_text(user_id)
        if self.decay_policy is not None:
            profile = "# User profile\n\n" + render_facts(active) + "\n"
            if expired:
                all_facts = self.profile_store.facts(user_id)
                def redact(text: str) -> str:
                    text = unicodedata.normalize("NFC", text)
                    for field in expired:
                        text = re.sub(re.escape(all_facts[field]), "[expired memory]", text, flags=re.I)
                    return text
                context["summary"] = redact("\n".join(
                    line for line in context["summary"].splitlines()
                    if not any(line.startswith(f"- {field}: ") for field in expired)
                ))
                context["messages"] = [{"role": item["role"], "content": redact(item["content"])}
                                       for item in context["messages"]]
        return profile, context, active, expired

    def _estimate_prompt_context_tokens(self, user_id: str, thread_id: str) -> int:
        profile, context, _, _ = self._memory_context(user_id, thread_id)
        return (estimate_tokens(profile) + estimate_tokens(context["summary"])
                + sum(estimate_tokens(item["content"]) for item in context["messages"]))

    def _offline_response(self, user_id: str, thread_id: str, message: str) -> str:
        _, context, active, expired = self._memory_context(user_id, thread_id)
        facts = parse_facts(context["summary"])
        for item in context["messages"]:
            if item["role"] == "user":
                facts.update(select_profile_updates(item["content"], self.config.confidence_threshold))
        facts.update(active)
        for field in expired:
            facts.pop(field, None)
        return offline_answer(facts, message)

    def _live_messages(self, user_id: str, thread_id: str) -> list[dict[str, str]]:
        profile, context, _, expired = self._memory_context(user_id, thread_id)
        system = LIVE_SYSTEM_PROMPT
        if expired:
            system += " Các field đã hết hạn, không được khôi phục từ lịch sử: " + ", ".join(sorted(expired)) + "."
        messages = [{"role": "system", "content": system}]
        if profile:
            messages.append({"role": "system", "content": "Hồ sơ hiện tại:\n" + profile})
        if context["summary"]:
            messages.append({"role": "system", "content": "Tóm tắt lịch sử:\n" + context["summary"]})
        return messages + context["messages"]

    def _maybe_build_langchain_agent(self):
        try:
            return build_chat_model(self.config.model)
        except ImportError:
            raise RuntimeError("Install lab/config/requirements-live.txt in a separate live environment.") from None
