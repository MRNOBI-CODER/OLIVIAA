"""Background scheduler for proactive DMs and group silence detection."""

import logging
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)


async def find_silent_groups(db, silence_minutes: int = 60) -> list[dict]:
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=silence_minutes)
    cursor = db.groups.find({
        "last_activity_at": {"$lte": cutoff},
        "silence_nudged": {"$ne": True},
        "silence_enabled": {"$ne": False},
    }).limit(10)
    return await cursor.to_list(length=10)


async def find_proactive_candidates(db, min_gap_hours: int = 20) -> list[dict]:
    cutoff = datetime.now(timezone.utc) - timedelta(hours=min_gap_hours)
    cursor = db.conversation_checkpoints.find({
        "scope": "private",
        "updated_at": {"$lte": cutoff},
        "nudged": {"$ne": True},
    }).limit(10)
    candidates = await cursor.to_list(length=10)
    allowed: list[dict] = []
    for cp in candidates:
        user = await db.users.find_one({"user_id": cp["user_id"]})
        if user and not user.get("proactive_opt_out", False) and user.get("followup_enabled", True):
            allowed.append(cp)
    return allowed
