import random
import re
import time
from collections import deque

NAME_PATTERN = re.compile(r"\b(olivia|oli|oliv)\b", re.IGNORECASE)
GREETING_PATTERN = re.compile(r"^(hi+|hey+|hello+|oy+|oye|suno|hii+|namaste)\b", re.IGNORECASE)
BORING_PATTERN = re.compile(r"^(ok+|okay|hmm+|hm+|k|gm|gn|good morning|good night|yes|no|haan|na|nice|lol|haha)$", re.IGNORECASE)
INTERESTING_PATTERN = re.compile(
    r"(\?|bhai|yaar|crush|love|breakup|exam|college|party|roast|drama|story|scene|cricket|ipl|movie|anime|song|batao|lagta hai|kya karu|kaisa|sach mein|wtf|bro|dost|ladki|ladka)",
    re.IGNORECASE,
)

FREQ_PROBS = {
    "low": 0.15,
    "normal": 0.35,
    "active": 0.65,
}


def is_interesting_group_message(text: str) -> bool:
    cleaned = (text or "").strip()
    if len(cleaned) < 8 or BORING_PATTERN.match(cleaned):
        return False
    if INTERESTING_PATTERN.search(cleaned):
        return True
    return len(cleaned.split()) >= 6


class GroupReplyGate:
    def __init__(
        self,
        bot_username: str = "",
        join_probability: float = 0.35,
        min_gap_seconds: int = 12,
        max_msgs_per_10min: int = 18,
        active_thread_seconds: int = 120,
    ) -> None:
        self.bot_username = bot_username.lstrip("@").lower()
        self.join_probability = join_probability
        self.min_gap_seconds = min_gap_seconds
        self.max_msgs_per_10min = max_msgs_per_10min
        self.active_thread_seconds = active_thread_seconds

        self._last_reply_ts: dict[int, float] = {}
        self._recent_replies: dict[int, deque[float]] = {}
        self._last_thread_user: dict[int, tuple[int, float]] = {}

    def set_bot_username(self, username: str) -> None:
        self.bot_username = (username or "").lstrip("@").lower()

    def record_bot_reply(self, chat_id: int, target_user_id: int) -> None:
        now = time.monotonic()
        self._last_reply_ts[chat_id] = now
        bucket = self._recent_replies.setdefault(chat_id, deque())
        bucket.append(now)
        self._prune_bucket(chat_id, now)
        self._last_thread_user[chat_id] = (target_user_id, now)

    def _prune_bucket(self, chat_id: int, now: float) -> None:
        bucket = self._recent_replies.get(chat_id)
        if not bucket:
            return
        while bucket and now - bucket[0] > 600:
            bucket.popleft()

    def should_reply(
        self,
        chat_id: int,
        user_id: int,
        text: str,
        is_reply_to_bot: bool = False,
        rng: random.Random | None = None,
        frequency_override: str | None = None,
    ) -> tuple[bool, str]:
        now = time.monotonic()
        self._prune_bucket(chat_id, now)

        cleaned = (text or "").strip()
        lower = cleaned.lower()
        is_mention = bool(self.bot_username and f"@{self.bot_username}" in lower)
        is_name_call = bool(NAME_PATTERN.search(cleaned))

        last_thread = self._last_thread_user.get(chat_id)
        is_active_thread = bool(
            last_thread and last_thread[0] == user_id and (now - last_thread[1]) <= self.active_thread_seconds
        )

        # Priority 1: Always respond when directly addressed
        if is_reply_to_bot:
            return True, "reply_to_bot"
        if is_mention:
            return True, "mention"
        if is_name_call:
            return True, "name_call"
        if is_active_thread and len(cleaned) >= 2:
            return True, "active_thread"

        # Priority 2: Smart Group Observer — join interesting conversations naturally
        last_ts = self._last_reply_ts.get(chat_id, 0.0)
        if now - last_ts < self.min_gap_seconds:
            return False, "cooldown"
        if len(self._recent_replies.get(chat_id, ())) >= self.max_msgs_per_10min:
            return False, "burst_cap"
        if BORING_PATTERN.match(cleaned):
            return False, "boring_skip"
        if len(cleaned) < 4 and not GREETING_PATTERN.search(cleaned):
            return False, "too_short"

        prob = FREQ_PROBS.get(frequency_override or "", self.join_probability)
        if is_interesting_group_message(cleaned):
            prob = min(0.85, prob + 0.25)

        roll = (rng or random).random()
        if roll < prob:
            return True, "contextual_join"
        return False, "skipped_natural"
