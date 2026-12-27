import re
from typing import Any

TRIVIAL_MESSAGES = {"ok", "okay", "hmm", "hm", "k", "lol", "haha", "hehe", "nice", "yes", "no", "haan", "na", "hi", "hey"}

PERSONAL_FACT_PATTERNS = re.compile(
    r"\b(mera naam|my name|i am from|main .* se hoon|mera birthday|birthday|bday|janamdin|paida|pasand|favourite|favorite|love|hate|college|school|exam|paper|job|office|business|girlfriend|boyfriend|crush|wife|husband|bestie|dost|bhai|behen|mummy|papa|promise|plan|kal |aaj |gym|bgmi|anime|cricket|patna|nalanda|delhi|mumbai|bihar|tarik|tarikh|tareekh)\b",
    re.IGNORECASE,
)


def build_memory_query(user_id: int, chat_id: int = 0, is_group: bool = False) -> dict[str, Any]:
    """Unified global memory per user across all DMs and groups so Olivia remembers every user everywhere."""
    return {"user_id": user_id}


def is_meaningful_message(text: str) -> bool:
    cleaned = (text or "").strip().lower()
    if len(cleaned) < 4:
        return False
    if cleaned in TRIVIAL_MESSAGES:
        return False
    return True


def has_instant_memory_cue(text: str) -> bool:
    """Trigger immediate natural mind-save whenever user shares personal facts, plans, feelings, or birthday."""
    cleaned = (text or "").strip()
    if len(cleaned) < 10:
        return False
    return bool(PERSONAL_FACT_PATTERNS.search(cleaned))


def rank_relevant_memories(docs: list[dict[str, Any]], query_text: str, limit: int = 15) -> list[str]:
    """Always preserve core high-importance profile memories (>=0.85) + relevance-ranked conversational memories."""
    q_words = set(re.findall(r"[a-zA-Z0-9\u0900-\u097F]{3,}", (query_text or "").lower()))
    scored: list[tuple[float, str]] = []
    seen: set[str] = set()
    for d in docs:
        content = (d.get("content") or "").strip()
        if not content:
            continue
        norm = content.lower()
        # Filter out poisoned filler-word name memories (e.g. "User's name is Acha")
        if re.search(r"\b(name|naam|nickname)\b.{0,22}\b(ach+a|nikal|marja|soj+a|chup|pagal|soha+|suhu+|bata|ok|okay|haan|hmm|raj|inayat|ruchika|surya|aliza)\b", norm):
            continue
        if norm in seen:
            continue
        seen.add(norm)
        imp = float(d.get("importance", 0.5))
        c_words = set(re.findall(r"[a-zA-Z0-9\u0900-\u097F]{3,}", norm))
        overlap = len(q_words & c_words)
        core_boost = 0.6 if imp >= 0.85 else 0.0
        score = imp + core_boost + (overlap * 0.45)
        scored.append((score, content))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [text for _, text in scored[:limit]]


FOLLOWUP_PATTERNS = re.compile(
    r"\b(exam|paper|test|interview|tabiyat|bukhar|sick|bimar|result|trip|travel|flight|train|doctor|fever|headache|kal )\b",
    re.IGNORECASE,
)


def has_followup_cue(text: str) -> bool:
    """Detect events/health/exams Olivia should naturally ask about in a future chat."""
    cleaned = (text or "").strip()
    return len(cleaned) >= 8 and bool(FOLLOWUP_PATTERNS.search(cleaned))


def compute_familiarity_label(message_count: int) -> str:
    if message_count >= 50:
        return "Bestie"
    if message_count >= 20:
        return "Close Dost"
    if message_count >= 5:
        return "Friend"
    return "Stranger"
