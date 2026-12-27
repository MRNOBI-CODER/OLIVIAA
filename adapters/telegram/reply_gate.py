import random
import re
import time
from collections import deque

NAME_PATTERN = re.compile(r"\b(olivia|oli|oliv)\b", re.IGNORECASE)
BORING_PATTERN = re.compile(
    r"^(ok+|okay|hmm+|hm+|k|gm|gn|good morning|good night|yes|no|haan|na|nice|lol|haha|same|true|acha|accha|done|op|gg)$",
    re.IGNORECASE,
)
DEEP_TOPIC_PATTERN = re.compile(
    r"(crush|love|breakup|heartbreak|ex |cheat|miss you|akela|alone|depressed|sad|cry|ro raha|ro rahi|"
    r"drama|fight|lafda|war|expose|scam|exam|result|college|career|job|life|advice|kya karu|"
    r"sach mein|confess|secret|promise|trust|dost|dhoka|pyar|shaadi|family|mummy|papa|bgmi|khelte|movie|anime|cricket|ipl|party)",
    re.IGNORECASE,
)

# Rare, smart chime-in rates so Olivia feels natural like a real girl (NOT a spammy bot)
FREQ_PROBS = {
    "low": 0.03,
    "normal": 0.07,
    "active": 0.14,
}


def is_interesting_group_message(text: str) -> bool:
    cleaned = (text or "").strip()
    if len(cleaned) < 18 or BORING_PATTERN.match(cleaned):
        return False
    return bool(DEEP_TOPIC_PATTERN.search(cleaned))


class GroupReplyGate:
    def __init__(
        self,
        bot_username: str = "",
        join_probability: float = 0.07,
        min_gap_seconds: int = 45,
        max_msgs_per_10min: int = 6,
        active_thread_seconds: int = 0,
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
        is_reply_to_other: bool = False,
        rng: random.Random | None = None,
        frequency_override: str | None = None,
    ) -> tuple[bool, str]:
        now = time.monotonic()
        self._prune_bucket(chat_id, now)

        cleaned = (text or "").strip()
        lower = cleaned.lower()
        is_mention = bool(self.bot_username and f"@{self.bot_username}" in lower)
        is_name_call = bool(NAME_PATTERN.search(cleaned))

        # Priority 1: Always respond when directly addressed
        if is_reply_to_bot:
            return True, "reply_to_bot"
        if is_mention:
            return True, "mention"
        if is_name_call:
            return True, "name_call"

        # Never butt into a reply explicitly meant for another human
        if is_reply_to_other:
            return False, "reply_to_other_user"

        if self.active_thread_seconds > 0:
            last_thread = self._last_thread_user.get(chat_id)
            if last_thread and last_thread[0] == user_id and (now - last_thread[1]) <= self.active_thread_seconds and len(cleaned) >= 2:
                return True, "active_thread"

        # Priority 2: Smart Silent Observer — only rarely jump into genuinely deep/spicy group topics
        last_ts = self._last_reply_ts.get(chat_id, 0.0)
        if now - last_ts < self.min_gap_seconds:
            return False, "cooldown"
        if len(self._recent_replies.get(chat_id, ())) >= self.max_msgs_per_10min:
            return False, "burst_cap"
        if not is_interesting_group_message(cleaned):
            return False, "observer_silent"

        prob = FREQ_PROBS.get(frequency_override or "", self.join_probability)
        roll = (rng or random).random()
        if roll < prob:
            return True, "deep_topic_join"
        return False, "skipped_natural"
