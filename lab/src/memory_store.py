from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import math
from pathlib import Path
import re
import unicodedata

from vi_text import normalize_text, split_sentences


PROFILE_FIELDS = {
    "name": "Tên",
    "location": "Nơi ở hiện tại",
    "profession": "Nghề nghiệp hiện tại",
    "response_style": "Style trả lời mong muốn",
    "interests": "Mối quan tâm kỹ thuật",
    "favorite_drink": "Đồ uống yêu thích",
    "favorite_food": "Món ăn yêu thích",
    "pet": "Thú cưng",
}


@dataclass(frozen=True)
class FactCandidate:
    field: str
    value: str
    confidence: float


@dataclass(frozen=True)
class MemoryDecayPolicy:
    """Optional retrieval decay; stored facts remain recoverable by confirmation."""

    half_life_days: float = 7.0
    minimum_strength: float = 0.3
    protected_fields: tuple[str, ...] = ("name",)

    def __post_init__(self) -> None:
        if not math.isfinite(self.half_life_days) or self.half_life_days <= 0:
            raise ValueError("half_life_days must be finite and positive")
        if not math.isfinite(self.minimum_strength) or not 0 <= self.minimum_strength <= 1:
            raise ValueError("minimum_strength must be between zero and one")

    def strength(self, confidence: float, confirmed_at: float, now: float) -> float:
        elapsed_days = max(0.0, now - confirmed_at) / 86400
        return confidence * 0.5 ** (elapsed_days / self.half_life_days)


def estimate_tokens(text: str) -> int:
    """A reproducible character estimate, not a model tokenizer or API bill."""
    text = unicodedata.normalize("NFC", text).strip()
    return (len(text) + 3) // 4


def thread_key(user_id: str, thread_id: str) -> str:
    """JSON avoids ambiguous separators and isolates identical thread names."""
    return json.dumps([user_id, thread_id], ensure_ascii=False)


def parse_facts(text: str) -> dict[str, str]:
    facts = {}
    for line in text.splitlines():
        match = re.fullmatch(r"- ([a-z_]+): (.+)", line)
        if match and match[1] in PROFILE_FIELDS:
            facts[match[1]] = match[2]
    return facts


def render_facts(facts: dict[str, str]) -> str:
    return "\n".join(f"- {key}: {normalize_text(facts[key])}" for key in PROFILE_FIELDS if facts.get(key))


@dataclass
class UserProfileStore:
    """One UTF-8 Markdown profile per user, independent of agent instances."""

    root_dir: Path

    def path_for(self, user_id: str) -> Path:
        if (not isinstance(user_id, str) or not user_id.strip()
                or user_id in {".", ".."} or any(c in user_id for c in '/\\:')
                or any(ord(c) < 32 for c in user_id)):
            raise ValueError("Unsafe user ID")
        directory = hashlib.sha256(user_id.encode("utf-8")).hexdigest()
        root = Path(self.root_dir).resolve()
        path = root / directory / "User.md"
        if not path.resolve().is_relative_to(root):
            raise ValueError("Profile path escapes the profile directory")
        return path

    def read_text(self, user_id: str) -> str:
        path = self.path_for(user_id)
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def write_text(self, user_id: str, content: str) -> Path:
        path = self.path_for(user_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
        return path

    def edit_text(self, user_id: str, search_text: str, replacement: str) -> bool:
        content = self.read_text(user_id)
        if not search_text or search_text not in content:
            return False
        self.write_text(user_id, content.replace(search_text, replacement, 1))
        return True

    def file_size(self, user_id: str) -> int:
        path = self.path_for(user_id)
        return path.stat().st_size if path.exists() else 0

    def facts(self, user_id: str) -> dict[str, str]:
        return parse_facts(self.read_text(user_id))

    def update_facts(self, user_id: str, updates: dict[str, str]) -> None:
        if updates:
            facts = self.facts(user_id)
            facts.update(updates)
            self.write_text(user_id, "# User profile\n\n" + render_facts(facts) + "\n")

    def metadata_path_for(self, user_id: str) -> Path:
        path = self.path_for(user_id).with_name("User.meta.json")
        if not path.resolve().is_relative_to(Path(self.root_dir).resolve()):
            raise ValueError("Metadata path escapes the profile directory")
        return path

    def read_metadata(self, user_id: str) -> dict[str, dict]:
        path = self.metadata_path_for(user_id)
        if not path.exists():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("facts"), dict):
            raise ValueError("Unsupported memory metadata")
        records = data["facts"]
        for key, record in records.items():
            if (key not in PROFILE_FIELDS or not isinstance(record, dict)
                    or not isinstance(record.get("value"), str)
                    or not isinstance(record.get("confidence"), (int, float))
                    or not math.isfinite(record["confidence"]) or not 0 <= record["confidence"] <= 1
                    or not isinstance(record.get("confirmed_at"), (int, float))
                    or not math.isfinite(record["confirmed_at"])
                    or type(record.get("confirmations")) is not int or record["confirmations"] < 1):
                raise ValueError("Invalid memory metadata")
        return records

    def remember(self, user_id: str, candidates: list[FactCandidate], now: float) -> None:
        if not math.isfinite(now):
            raise ValueError("Memory clock must return a finite timestamp")
        if any(item.field not in PROFILE_FIELDS or not math.isfinite(item.confidence)
               or not 0 <= item.confidence <= 1 for item in candidates):
            raise ValueError("Invalid fact candidate")
        if not candidates:
            return
        records = self.read_metadata(user_id)
        updates = {}
        for candidate in candidates:
            old = records.get(candidate.field, {})
            count = old.get("confirmations", 0) if old.get("value") == candidate.value else 0
            records[candidate.field] = {"value": candidate.value, "confidence": candidate.confidence,
                                        "confirmed_at": now, "confirmations": count + 1}
            updates[candidate.field] = candidate.value
        self.update_facts(user_id, updates)
        self.metadata_path_for(user_id).write_text(
            json.dumps({"version": 1, "facts": records}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8", newline="\n",
        )

    def metadata_size(self, user_id: str) -> int:
        path = self.metadata_path_for(user_id)
        return path.stat().st_size if path.exists() else 0

    def active_facts(self, user_id: str, policy: MemoryDecayPolicy | None, now: float) -> tuple[dict[str, str], set[str]]:
        facts = self.facts(user_id)
        expired = set()
        if policy is not None:
            if not math.isfinite(now):
                raise ValueError("Memory clock must return a finite timestamp")
            for key, record in self.read_metadata(user_id).items():
                # Legacy/manual profiles without matching metadata remain usable.
                if key in policy.protected_fields or facts.get(key) != record["value"]:
                    continue
                if policy.strength(record["confidence"], record["confirmed_at"], now) < policy.minimum_strength:
                    expired.add(key)
            facts = {key: value for key, value in facts.items() if key not in expired}
        return facts, expired


_PERSON = r"(?:mình|tôi|tớ|em)"
_MODIFIERS = r"(?:(?:hiện tại|hiện|đang|vẫn|giờ|bây giờ|thì|cũng)\s+)*"


def _recall_request(text: str) -> bool:
    return "?" in text or bool(re.search(
        r"\b(?:nhắc lại|nhớ lại|hỏi lại|là gì|tên gì|con gì|ở đâu|như thế nào|phải không|tóm tắt|mình là ai)\b",
        text, re.I,
    ))


def _value(text: str) -> str:
    text = re.split(
        r"[,;.!?]|\s+(?:và|chứ|nhưng|dù|cho|để|với|tại|nữa|mỗi ngày|vài tháng|trong giai đoạn)\b",
        text, maxsplit=1, flags=re.I,
    )[0]
    return normalize_text(text).strip(" :.-")[:240]


def extract_profile_updates(message: str) -> dict[str, str]:
    """Extract assertions using limited Vietnamese patterns, never benchmark answers.

    Questions, negated clauses, hypotheticals and trip/joke clauses cannot
    introduce facts. Unrecognized expressions are intentionally left unchanged.
    """
    facts: dict[str, str] = {}
    for sentence in split_sentences(message):
        if _recall_request(sentence) or re.search(r"^(?:nếu|giả sử|ước gì)\b", sentence, re.I):
            continue
        lower = sentence.casefold()
        preference = re.search(
            r"(?:muốn|thích|hãy|style|phong cách).*(?:trả lời|câu trả lời)|(?:trả lời|câu trả lời).*(?:ngắn|bullet|ví dụ)",
            lower,
        )
        if preference and not re.search(r"\b(?:hỏi lại|nhắc lại|nhớ lại)\b", lower):
            style = []
            if re.search(r"ngắn|gọn", lower):
                style.append("ngắn gọn")
            bullets = re.search(r"\b(\d+)\s+bullet\b", lower)
            if bullets:
                style.append(bullets[0])
            elif "bullet" in lower:
                style.append("bullet")
            for cue in ("rõ ý", "có cấu trúc", "ví dụ thực tế", "ví dụ thực chiến", "trade-off"):
                if cue in lower:
                    style.append(cue)
            if style:
                facts["response_style"] = ", ".join(style)

        for clause in re.split(r"\s*(?:[,;:]|\b(?:nhưng|chứ|dù)\b)\s*", sentence, flags=re.I):
            clause = clause.strip()
            if re.search(
                r"\b(?:không còn|không phải|không sống|không ở|chẳng|chưa|đừng|câu đùa|đi họp|bay ra họp|công tác|du lịch)\b",
                clause, re.I,
            ):
                continue
            patterns = {
                "name": rf"(?:{_PERSON}\s+tên(?:\s+là)?|tên\s+{_PERSON}\s+là)\s+(.+)",
                "location": rf"(?:{_PERSON}\s+{_MODIFIERS}(?:chuyển\s+(?:sang\s+)?|chuyển đến\s+)?(?:(?:sống|sinh sống|cư trú|làm việc)\s+)?(?:ở|tại)|\bhiện\s+ở|chuyển\s+sang\s+sống\s+ở)\s+(.+)",
                "profession": rf"(?:{_PERSON}\s+{_MODIFIERS}làm(?:\s+nghề)?|\bvà\s+đang\s+làm|nghề(?:\s+nghiệp)?(?:\s+(?:hiện tại|của mình|của tôi|thì|vẫn))*\s+là|\bgiờ\s+(?:mình\s+)?chuyển\s+sang)\s+(.+)",
                "favorite_drink": r"đồ uống\s+(?:yêu thích|ưa thích)(?:\s+của\s+(?:mình|tôi))?\s+là\s+(.+)",
                "favorite_food": r"món ăn\s+(?:yêu thích|ưa thích)(?:\s+của\s+(?:mình|tôi))?\s+là\s+(.+)",
                "pet": rf"{_PERSON}\s+(?:đang\s+)?nuôi\s+(.+)",
            }
            for key, pattern in patterns.items():
                match = re.search(pattern, clause, re.I)
                if match:
                    value = _value(match[1])
                    if key == "profession" and re.match(r"(?:việc|bài|code|sạch|benchmark|test)\b", value, re.I):
                        continue
                    if key == "location":
                        # A workplace/outing is not automatically a residence.
                        if re.search(r"làm việc", match[0], re.I) and not re.search(r"\b(?:tuần|tháng|năm)\b", match[1], re.I):
                            continue
                        if re.match(r"(?:quán|văn phòng|sân bay|nhà hàng|khách sạn|công ty|bệnh viện)\b", value, re.I):
                            continue
                        value = re.split(r"\s+(?:để|từ|trong|vài|mỗi|chưa)\b", value, maxsplit=1, flags=re.I)[0]
                    if value:
                        facts[key] = value
            interest = re.search(rf"{_PERSON}\s+{_MODIFIERS}(?:thích|quan tâm(?:\s+nhiều)?(?:\s+đến)?)\s+(.+)", clause, re.I)
            if interest and not re.search(r"trả lời|cách giải thích|markdown|đồ uống|món ăn", interest[1], re.I):
                full = re.search(rf"{_PERSON}\s+{_MODIFIERS}(?:thích|quan tâm(?:\s+nhiều)?(?:\s+đến)?)\s+(.+)", sentence, re.I)
                facts["interests"] = normalize_text(full[1]).rstrip(".! ")[:300]
    return facts


def extract_profile_candidates(message: str) -> list[FactCandidate]:
    """Heuristic confidence, not a calibrated probability of correctness.

    Score each sentence separately so an uncertain sentence cannot downgrade
    a clear correction in the next sentence. Hard exclusions still apply first.
    """
    candidates = []
    for sentence in split_sentences(message):
        updates = extract_profile_updates(sentence)
        uncertain = re.search(r"\b(?:có lẽ|hình như|không chắc|mang máng|có thể|chắc là)\b", sentence, re.I)
        correction = re.search(r"\b(?:đính chính|thực ra|không còn|giờ|bây giờ)\b", sentence, re.I)
        confidence = 0.4 if uncertain else (0.99 if correction else 0.95)
        candidates.extend(FactCandidate(key, value, confidence) for key, value in updates.items())
    return candidates


def select_profile_updates(message: str, threshold: float = 0.7) -> dict[str, str]:
    return {candidate.field: candidate.value for candidate in extract_profile_candidates(message)
            if candidate.confidence >= threshold}


def offline_answer(facts: dict[str, str], message: str) -> str:
    """Both agents share the same response policy; only their memory differs."""
    text = normalize_text(message).casefold()
    if not _recall_request(text):
        return "Mình đã nhận thông tin."
    cues = {
        "name": ("tên", "là ai", "biết"),
        "location": ("ở đâu", "nơi ở", "đang ở", "đang sống", "sống ở", "còn ở", "nơi mình"),
        "profession": ("nghề", "công việc", "làm gì"),
        "response_style": ("style", "trả lời", "phong cách"),
        "interests": ("quan tâm", "kỹ thuật chính", "sở thích"),
        "favorite_drink": ("đồ uống", "uống"),
        "favorite_food": ("món ăn", "món", "ăn yêu thích"),
        "pet": ("nuôi", "thú cưng", "con gì"),
    }
    fields = [key for key, words in cues.items() if any(word in text for word in words)]
    if "tóm tắt" in text or "mình là ai" in text:
        fields = list(PROFILE_FIELDS)
    if not fields:
        return "Mình chưa đủ thông tin để trả lời câu này."
    parts = [f"{PROFILE_FIELDS[key]}: {facts[key]}" for key in fields if facts.get(key)]
    missing = [PROFILE_FIELDS[key] for key in fields if not facts.get(key)]
    if missing:
        parts.append("Chưa có thông tin về " + ", ".join(missing).lower())
    if "3 bullet" in facts.get("response_style", "") and len(parts) >= 3:
        return "\n".join("- " + "; ".join(parts[index::3]) for index in range(3))
    return "; ".join(parts) + "."


def summarize_messages(messages: list[dict[str, str]], max_items: int = 6) -> str:
    """Retain facts across compactions, alongside lossy short note excerpts."""
    return _summarize_messages(messages, max_items, 0.7)


def _summarize_messages(messages: list[dict[str, str]], max_items: int, confidence_threshold: float) -> str:
    facts: dict[str, str] = {}
    notes: list[str] = []
    for message in messages:
        if message["role"] == "summary":
            facts.update(parse_facts(message["content"]))
            notes.extend(line[9:] for line in message["content"].splitlines() if line.startswith("Ghi chú: "))
        elif message["role"] in {"user", "assistant"}:
            if message["role"] == "user":
                facts.update(select_profile_updates(message["content"], confidence_threshold))
            prefix = "Assistant: " if message["role"] == "assistant" else ""
            note = prefix + normalize_text(message["content"])[:110]
            if note and note not in notes:
                notes.append(note)
    notes = [note for note in notes if not extract_profile_updates(note)]
    selected = notes[-max_items:] if max_items > 0 else []
    return "\n".join(filter(None, [render_facts(facts), *("Ghi chú: " + note for note in selected)]))


@dataclass
class CompactMemoryManager:
    threshold_tokens: int
    keep_messages: int
    state: dict[str, dict[str, object]] = field(default_factory=dict)
    confidence_threshold: float = 0.7

    def __post_init__(self) -> None:
        if self.threshold_tokens <= 0 or self.keep_messages < 1:
            raise ValueError("Compaction needs a positive threshold and at least one recent message")
        if not math.isfinite(self.confidence_threshold) or not 0 <= self.confidence_threshold <= 1:
            raise ValueError("confidence_threshold must be between zero and one")

    def append(self, thread_id: str, role: str, content: str) -> None:
        state = self.state.setdefault(thread_id, {"messages": [], "summary": "", "compactions": 0})
        messages = state["messages"]
        messages.append({"role": role, "content": content})
        load = estimate_tokens(state["summary"]) + sum(estimate_tokens(m["content"]) for m in messages)
        if load > self.threshold_tokens and len(messages) > self.keep_messages:
            previous = [{"role": "summary", "content": state["summary"]}] if state["summary"] else []
            state["summary"] = _summarize_messages(previous + messages[:-self.keep_messages], 6, self.confidence_threshold)
            state["messages"] = messages[-self.keep_messages:]
            state["compactions"] += 1

    def context(self, thread_id: str) -> dict[str, object]:
        state = self.state.get(thread_id, {"messages": [], "summary": "", "compactions": 0})
        return {"messages": [dict(m) for m in state["messages"]], "summary": state["summary"], "compactions": state["compactions"]}

    def compaction_count(self, thread_id: str) -> int:
        return self.state.get(thread_id, {}).get("compactions", 0)
