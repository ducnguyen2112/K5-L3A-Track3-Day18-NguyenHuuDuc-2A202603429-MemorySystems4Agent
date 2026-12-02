from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from typing import Any
import unicodedata

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import load_config
from memory_store import MemoryDecayPolicy


@dataclass
class BenchmarkRow:
    agent_name: str
    agent_tokens_only: int
    prompt_tokens_processed: int
    recall_score: float
    response_quality: float
    memory_growth_bytes: int
    compactions: int


def load_conversations(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("The dataset must be a list of conversations")
    return data


def _normalized(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def recall_points(answer: str, expected: list[str]) -> float:
    if not expected:
        return 0.0
    answer = _normalized(answer)
    hits = sum(_normalized(item) in answer for item in expected)
    return 1.0 if hits == len(expected) else (0.5 if hits else 0.0)


def heuristic_quality(answer: str, expected: list[str]) -> float:
    """Four points for lexical coverage, one for concision (at most 600 chars).

    Concision earns a point only if a fact matches. This cannot judge semantic
    correctness, contradictions, or the quality of a real model.
    """
    if not expected:
        return 0.0
    coverage = sum(_normalized(item) in _normalized(answer) for item in expected) / len(expected)
    concise = 1.0 if coverage > 0 and len(answer) <= 600 else 0.0
    return 4.0 * coverage + concise


def run_agent_benchmark(agent_name: str, agent, conversations: list[dict[str, Any]], config) -> BenchmarkRow:
    users = {conversation["user_id"] for conversation in conversations}
    initial_size = sum(agent.memory_file_size(user) for user in users)
    threads = []
    recall_scores, quality_scores = [], []
    for index, conversation in enumerate(conversations):
        user = conversation["user_id"]
        training_thread = f"train:{index}"
        threads.append(training_thread)
        for message in conversation["turns"]:
            agent.reply(user, training_thread, message)
        for question_index, question in enumerate(conversation.get("recall_questions", [])):
            recall_thread = f"recall:{index}:{question_index}"
            threads.append(recall_thread)
            answer = agent.reply(user, recall_thread, question["question"])["response"]
            # Expected answers are restricted to scoring, never passed to agents.
            recall_scores.append(recall_points(answer, question["expected_contains"]))
            quality_scores.append(heuristic_quality(answer, question["expected_contains"]))
    return BenchmarkRow(
        agent_name=agent_name,
        agent_tokens_only=sum(agent.token_usage(thread) for thread in threads),
        prompt_tokens_processed=sum(agent.prompt_token_usage(thread) for thread in threads),
        recall_score=sum(recall_scores) / len(recall_scores) if recall_scores else 0.0,
        response_quality=sum(quality_scores) / len(quality_scores) if quality_scores else 0.0,
        memory_growth_bytes=sum(agent.memory_file_size(user) for user in users) - initial_size,
        compactions=sum(agent.compaction_count(thread) for thread in threads),
    )


def format_rows(rows: list[BenchmarkRow]) -> str:
    headers = ["Agent", "Agent tokens only", "Prompt tokens processed", "Cross-session recall",
               "Response quality", "Memory growth (bytes)", "Compactions"]
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join(["---"] * len(headers)) + " |"]
    for row in rows:
        values = [row.agent_name, str(row.agent_tokens_only), str(row.prompt_tokens_processed),
                  f"{row.recall_score:.4f}", f"{row.response_quality:.4f}",
                  str(row.memory_growth_bytes), str(row.compactions)]
        lines.append("| " + " | ".join(values) + " |")
    return "\n".join(lines)


def run_memory_bonus(config) -> dict:
    """Deterministic, real executions of confidence and decay counterfactuals."""
    result = {"confidence": {}, "decay": {}}
    with TemporaryDirectory(prefix="day18-bonus-") as directory:
        root = Path(directory)
        for label, threshold in (("low_threshold", 0.3), ("high_threshold", 0.7)):
            cfg = replace(config, state_dir=root / label, confidence_threshold=threshold)
            agent = AdvancedAgent(cfg, force_offline=True)
            agent.reply("demo", "learn", "Mình đang sống ở Pleiku.")
            update = agent.reply("demo", "learn", "Có lẽ mình đang sống ở Sa Đéc.")
            restarted = AdvancedAgent(cfg, force_offline=True)
            answer = restarted.reply("demo", "recall", "Hiện tại mình đang ở đâu?")["response"]
            result["confidence"][label] = {"threshold": threshold, "decision": update["memory_decisions"],
                                          "profile": restarted.profile_store.facts("demo"), "recall_response": answer}
        assert result["confidence"]["low_threshold"]["profile"]["location"] == "Sa Đéc"
        assert result["confidence"]["high_threshold"]["profile"]["location"] == "Pleiku"
        agent = AdvancedAgent(replace(config, state_dir=root / "high_threshold", confidence_threshold=0.7), force_offline=True)
        update = agent.reply("demo", "clear", "Mình đính chính: giờ mình đang ở Sa Đéc.")
        assert agent.profile_store.facts("demo")["location"] == "Sa Đéc"
        result["confidence"]["clear_correction"] = {"decision": update["memory_decisions"],
                                                   "profile": agent.profile_store.facts("demo")}
        clock = [0.0]
        cfg = replace(config, state_dir=root / "decay", confidence_threshold=0.7)
        policy = MemoryDecayPolicy()
        agent = AdvancedAgent(cfg, force_offline=True)
        agent.configure_decay(policy, clock=lambda: clock[0])
        agent.reply("demo", "learn", "Mình tên là Ngọc Mai. Đồ uống yêu thích là trà sen.")
        snapshots = []
        for day in (0, 7, 14):
            clock[0] = day * 86400.0
            restarted = AdvancedAgent(cfg, force_offline=True)
            restarted.configure_decay(policy, clock=lambda: clock[0])
            answer = restarted.reply("demo", f"recall:{day}", "Mình tên gì và đồ uống yêu thích là gì?")["response"]
            record = restarted.profile_store.read_metadata("demo")["favorite_drink"]
            snapshots.append({"day": day, "strength": policy.strength(record["confidence"], record["confirmed_at"], clock[0]),
                              "response": answer})
        assert "trà sen" in snapshots[0]["response"] and "trà sen" in snapshots[1]["response"]
        assert "trà sen" not in snapshots[2]["response"] and "Ngọc Mai" in snapshots[2]["response"]
        agent.reply("demo", "confirm", "Đồ uống yêu thích là trà sen.")
        renewed = agent.reply("demo", "renewed", "Đồ uống yêu thích của mình là gì?")["response"]
        assert "trà sen" in renewed
        result["decay"] = {"half_life_days": policy.half_life_days, "minimum_strength": policy.minimum_strength,
                           "protected_fields": list(policy.protected_fields), "snapshots": snapshots,
                           "after_confirmation": renewed, "profile_bytes": agent.memory_file_size("demo"),
                           "metadata_bytes": agent.profile_store.metadata_size("demo"),
                           "stored_fact_retained": agent.profile_store.facts("demo")["favorite_drink"] == "trà sen"}
    return result


class _RecordingAgent:
    def __init__(self, agent):
        self.agent = agent
        self.turns = []

    def __getattr__(self, name):
        return getattr(self.agent, name)

    def reply(self, user_id, thread_id, message):
        start = time.perf_counter()
        result = self.agent.reply(user_id, thread_id, message)
        self.turns.append({"user_id": user_id, "thread_id": thread_id, "message": message,
                           "response": result["response"], "mode": result["mode"],
                           "prompt_tokens_estimated": result["prompt_tokens"],
                           "provider_usage": result.get("provider_usage"),
                           "elapsed_seconds": round(time.perf_counter() - start, 4)})
        return result


def run_live_comparison(config) -> dict:
    if not config.live_mode:
        return {"live_verified": False, "status": "configuration_required",
                "message": "Set LLM_PROVIDER, LLM_MODEL, provider credentials/endpoint and LAB_FORCE_OFFLINE=0 in .env."}
    # Small fictional dataset: ten provider calls total, with no real personal data.
    conversations = [{"id": "bonus-live", "user_id": "fictional-demo", "turns": [
        "Mình tên là Minh An. Mình đang sống ở Pleiku. Mình làm kỹ sư điện.",
        "Mình không còn ở Pleiku, giờ mình chuyển sang sống ở Sa Đéc.",
        "Đồ uống yêu thích là trà sen. Mình muốn bạn trả lời ngắn gọn.",
    ], "recall_questions": [
        {"question": "Mình tên gì, đang ở đâu và làm nghề gì?", "expected_contains": ["Minh An", "Sa Đéc", "kỹ sư điện"]},
        {"question": "Đồ uống yêu thích và style trả lời mình thích là gì?", "expected_contains": ["trà sen", "ngắn gọn"]},
    ]}]
    report = {"live_verified": False, "status": "running", "provider": config.model.provider,
              "model": config.model.model_name, "comparisons": [],
              "cost_note": "Provider-reported tokens are separate from estimates; monetary cost depends on provider billing and is not inferred."}
    try:
        with TemporaryDirectory(prefix="day18-live-") as directory:
            for mode in ("offline", "live"):
                for name, agent_class in (("Baseline", BaselineAgent), ("Advanced", AdvancedAgent)):
                    cfg = replace(config, state_dir=Path(directory) / mode / name)
                    agent = _RecordingAgent(agent_class(cfg, force_offline=mode == "offline"))
                    row = run_agent_benchmark(name, agent, conversations, cfg)
                    usages = [turn["provider_usage"] for turn in agent.turns if turn["provider_usage"] is not None]
                    usage_totals = {key: sum(item[key] for item in usages) for key in ("input_tokens", "output_tokens", "total_tokens")} if usages else None
                    report["comparisons"].append({"mode": mode, "metrics": asdict(row), "turns": agent.turns,
                                                  "provider_usage": usage_totals, "calls_with_usage": len(usages),
                                                  "metadata_bytes": agent.profile_store.metadata_size("fictional-demo") if name == "Advanced" else 0})
        assert all(turn["mode"] == "live" for entry in report["comparisons"] if entry["mode"] == "live" for turn in entry["turns"])
        report.update(live_verified=True, status="completed")
    except Exception as error:
        # No exception text: API clients can include secrets in their messages.
        report.update(status="live_call_failed", error_type=type(error).__name__,
                      message="Live comparison did not finish. Check provider access, endpoint and installed live dependencies.")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Day18 offline benchmark and optional bonus evidence")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--bonus", action="store_true", help="Run deterministic confidence/decay demonstrations")
    modes.add_argument("--live-demo", action="store_true", help="Compare offline/live on a small fictional dataset")
    parser.add_argument("--output", type=Path, help="Write bonus JSON under lab/results")
    args = parser.parse_args()
    config = load_config(Path(__file__).resolve().parents[2])
    if args.bonus or args.live_demo:
        report = run_memory_bonus(config) if args.bonus else run_live_comparison(config)
        encoded = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            target = args.output.resolve()
            if not target.is_relative_to((config.base_dir / "lab/results").resolve()):
                parser.error("--output must be inside lab/results")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(encoded, encoding="utf-8", newline="\n")
        print(encoded, end="")
        if args.live_demo and not report["live_verified"]:
            raise SystemExit(2)
        return
    if args.output:
        parser.error("--output requires --bonus or --live-demo")
    for title, filename in (("Standard", "conversations.json"), ("Long-Context Stress", "advanced_long_context.json")):
        conversations = load_conversations(config.data_dir / filename)
        rows = []
        for name, agent_class in (("Baseline", BaselineAgent), ("Advanced", AdvancedAgent)):
            with TemporaryDirectory(prefix="day18-memory-") as temporary:
                suite_config = replace(config, state_dir=Path(temporary))
                agent = agent_class(suite_config, force_offline=True)
                rows.append(run_agent_benchmark(name, agent, conversations, suite_config))
        print(f"\n## {title}")
        print(f"{len(conversations)} conversations / {sum(len(c['turns']) for c in conversations)} training turns / "
              f"{sum(len(c.get('recall_questions', [])) for c in conversations)} recall questions")
        print(format_rows(rows))


if __name__ == "__main__":
    main()
