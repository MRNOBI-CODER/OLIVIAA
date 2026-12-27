import random
import re
from collections import deque

SLOP_PATTERNS = [
    re.compile(r"\bas an ai\b[^.!?\n]*[.!?]?", re.IGNORECASE),
    re.compile(r"\bas a language model\b[^.!?\n]*[.!?]?", re.IGNORECASE),
    re.compile(r"\bi('?m| am) a(n)? (ai|virtual|digital) assistant\b[^.!?\n]*[.!?]?", re.IGNORECASE),
    re.compile(r"\bhow can i (help|assist) you( today)?\b[.!?]?", re.IGNORECASE),
    re.compile(r"\bi('?m| am) here to (help|assist)( you)?\b[.!?]?", re.IGNORECASE),
    re.compile(r"\bi('?d| would) be happy to (help|assist)[^.!?\n]*[.!?]?", re.IGNORECASE),
    re.compile(r"\bfeel free to (ask|let me know|reach out)[^.!?\n]*[.!?]?", re.IGNORECASE),
    re.compile(r"\blet me know if you need anything else\b[^.!?\n]*[.!?]?", re.IGNORECASE),
    re.compile(r"^\s*(certainly|sure thing|of course|absolutely)!\s*", re.IGNORECASE),
]

MD_BOLD_RE = re.compile(r"\*\*([^\*\n]+)\*\*")
MD_UNDER_RE = re.compile(r"__([^_\n]+)__")
ROLEPLAY_ACTION_RE = re.compile(r"\*(?![*\s])([^\*\n]{1,60}?)(?<!\s)\*")
BULLET_PREFIX_RE = re.compile(r"(?m)^\s*[-*•]\s+")


def strip_ai_slop(text: str) -> str:
    cleaned = (text or "").strip()
    for pattern in SLOP_PATTERNS:
        cleaned = pattern.sub("", cleaned)
    # Remove accidental markdown formatting so Olivia types like a real girl on Telegram
    cleaned = MD_BOLD_RE.sub(r"\1", cleaned)
    cleaned = MD_UNDER_RE.sub(r"\1", cleaned)
    # Strip stage directions / roleplay actions like *laughs*, *smiles softly*, *The image shows...*
    cleaned = ROLEPLAY_ACTION_RE.sub("", cleaned)
    cleaned = BULLET_PREFIX_RE.sub("", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    return cleaned.strip()


def compute_typing_delay(text: str) -> float:
    base = 0.10
    per_char = min(len(text) * 0.002, 0.22)
    jitter = random.uniform(-0.02, 0.05)
    return max(0.08, min(0.35, base + per_char + jitter))


def chunk_reply(text: str, max_chunks: int = 3) -> list[str]:
    clean = text.strip()
    if not clean:
        return []
    if "\n\n" not in clean and len(clean) <= 110:
        # Naturally split 2-line replies (single newline) into 2 crisp texting bubbles when both lines are substantial
        lines = [ln.strip() for ln in clean.splitlines() if ln.strip()]
        if len(lines) == 2 and min(len(lines[0]), len(lines[1])) >= 8:
            return lines
        return [clean]

    parts = [p.strip() for p in re.split(r"\n{2,}", clean) if p.strip()]
    if len(parts) == 1 and len(clean) > 160:
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", clean) if s.strip()]
        grouped: list[str] = []
        buf = ""
        for s in sentences:
            if not buf:
                buf = s
            elif len(buf) + len(s) + 1 <= 150:
                buf = f"{buf} {s}"
            else:
                grouped.append(buf)
                buf = s
        if buf:
            grouped.append(buf)
        parts = grouped

    if len(parts) <= max_chunks:
        return parts
    return parts[: max_chunks - 1] + [" ".join(parts[max_chunks - 1 :])]


class AntiRepetitionBuffer:
    def __init__(self, maxlen: int = 10) -> None:
        self._maxlen = maxlen
        self._history: dict[int, deque[str]] = {}

    def _opener(self, text: str) -> str:
        words = re.findall(r"[a-zA-Z0-9]+", text.lower())
        return " ".join(words[:2])

    def is_repetitive(self, chat_id: int, candidate: str) -> bool:
        buf = self._history.get(chat_id)
        if not buf or not candidate.strip():
            return False
        norm = candidate.strip().lower()
        opener = self._opener(candidate)
        for prev in buf:
            if norm == prev:
                return True
            if opener and len(opener.split()) >= 2 and opener == self._opener(prev):
                return True
        return False

    def record(self, chat_id: int, reply: str) -> None:
        buf = self._history.setdefault(chat_id, deque(maxlen=self._maxlen))
        buf.append(reply.strip().lower())
