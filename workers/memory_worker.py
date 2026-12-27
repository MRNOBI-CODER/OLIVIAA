"""Automatic Natural Mind Memory Worker — remembers personal facts, feelings, plans & birthdays silently from chat."""

import json
import logging
import re
from datetime import datetime, timezone

from core.ai_router import AIRouter
from core.memory_engine import is_meaningful_message

logger = logging.getLogger(__name__)

EXTRACTION_PROMPT = """You are Olivia's natural human memory. Read the user's casual messages and save anything a real close friend would remember about them:
- Name/nickname, hometown/city, college/job, family/friends/crush/partner
- Likes, dislikes, hobbies, music/anime/games/food, habits
- Upcoming events, exams, trips, promises, plans, emotional moments
- Birthday (day and month as integers if mentioned, else null)

Return ONLY valid JSON:
{
  "memories": [{"category": "profile|preference|event|promise|relationship|unfinished", "content": "short natural fact", "importance": 0.1-1.0}],
  "checkpoint": "short summary of any ongoing topic/promise or empty string",
  "birthday_day": null,
  "birthday_month": null
}
Give importance 0.9+ to core identity facts (name, birthday, city, college, partner/family). CRITICAL: ONLY save a user name if the user explicitly says "mera naam X hai" / "my name is X" / "call me X". NEVER treat random short replies, commands, slang, or filler words (acha, nikal, marja, soja, chup, pagal, sohaa, suhuu, ok, hmm, bata, hi) as a name, and NEVER confuse Olivia's own friends (Inayat, Ruchika, Surya, Raj, Aliza) with the user. Never invent facts."""



_POISONED_NAME_RE = re.compile(
    r"\b(name|naam|nickname)\b.{0,22}\b(ach+a|nikal|marja|soj+a|chup|pagal|soha+|suhu+|bata|ok|okay|haan|hmm|raj|inayat|ruchika|surya|aliza)\b",
    re.IGNORECASE,
)


def _is_poisoned_memory(content: str) -> bool:
    low = (content or "").strip().lower()
    if len(low) < 4:
        return True
    return bool(_POISONED_NAME_RE.search(low))

def _parse_json_safe(raw: str) -> dict:
    cleaned = (raw or "").strip()
    match = re.search(r"\{.*\}", cleaned, re.S)
    if not match:
        raise ValueError("No JSON object found in extraction output")
    return json.loads(match.group(0))


async def run_memory_extraction(
    db,
    router: AIRouter,
    user_id: int,
    chat_id: int,
    is_group: bool,
    messages: list[str],
    min_messages: int = 4,
) -> int:
    meaningful = [m for m in messages if is_meaningful_message(m)]
    if len(meaningful) < min_messages:
        return 0

    transcript = "\n".join(meaningful[-12:])
    try:
        resp = await router.generate(
            system_prompt=EXTRACTION_PROMPT,
            history=[],
            user_message=transcript,
        )
        data = _parse_json_safe(resp.text)
    except Exception as exc:
        logger.debug("Memory extraction skipped: %s", exc)
        return 0

    scope = "group" if is_group else "private"
    visibility = "group_safe" if is_group else "private_only"
    now = datetime.now(timezone.utc)
    saved = 0

    for item in data.get("memories", [])[:4]:
        content = str(item.get("content", "")).strip()
        if not content or _is_poisoned_memory(content):
            continue
        category = str(item.get("category", "event")).strip().lower()
        importance = max(0.1, min(1.0, float(item.get("importance", 0.6))))
        await db.memories.update_one(
            {
                "user_id": user_id,
                "scope": scope,
                "chat_id": chat_id,
                "visibility": visibility,
                "content": content,
            },
            {
                "$set": {"category": category, "importance": importance, "updated_at": now},
                "$setOnInsert": {"created_at": now, "expires_at": None},
            },
            upsert=True,
        )
        saved += 1

    # Also auto-save birthday if AI detected it from natural speech!
    b_day = data.get("birthday_day")
    b_mon = data.get("birthday_month")
    if isinstance(b_day, int) and 1 <= b_day <= 31:
        bday_update: dict = {"birthday_day": b_day}
        if isinstance(b_mon, int) and 1 <= b_mon <= 12:
            bday_update["birthday_month"] = b_mon
        await db.users.update_one({"user_id": user_id}, {"$set": bday_update})

    checkpoint = str(data.get("checkpoint", "")).strip()
    if checkpoint:
        await db.conversation_checkpoints.update_one(
            {"user_id": user_id, "scope": scope, "chat_id": chat_id},
            {"$set": {"summary": checkpoint[:300], "updated_at": now, "nudged": False}},
            upsert=True,
        )
    return saved
