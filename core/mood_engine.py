import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

ALLOWED_MOODS = {
    "happy",
    "normal",
    "sad",
    "angry",
    "jealous",
    "excited",
    "tired",
    "overthinking",
    "calm",
    "serious",
    "shy",
    "playful",
    "disappointed",
    "emotional",
}

MOOD_RULES: list[tuple[re.Pattern, str, float, str]] = [
    (re.compile(r"\b(sorry|maaf|galti ho gayi|bura laga)\b", re.I), "calm", 0.55, "user apologized"),
    (re.compile(r"\b(sad|dukh|ro raha|ro rahi|depressed|akela|hurt|toot gaya|cry)\b", re.I), "emotional", 0.75, "user feeling low"),
    (re.compile(r"\b(pagal|idiot|stupid|bakwas|chup|hatt|gussa|bhak)\b", re.I), "angry", 0.65, "user teased/provoked"),
    (re.compile(r"\b(cute|sundar|pyari|beautiful|crush|miss you|love you|jaan)\b", re.I), "shy", 0.65, "sweet compliment"),
    (re.compile(r"\b(haha|hehe|lol|lmao|roast|masti|joke|funny|😂|🤣)\b", re.I), "playful", 0.70, "fun banter"),
    (re.compile(r"\b(party|jeet gaya|pass ho gaya|awesome|yay|excited|treat)\b", re.I), "excited", 0.75, "good news"),
    (re.compile(r"\b(neend|thak gaya|tired|sleepy|so ja|good night|gn)\b", re.I), "tired", 0.50, "late/tired vibe"),
]


def _utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


@dataclass
class MoodState:
    primary_mood: str = "normal"
    secondary_mood: str | None = None
    intensity: float = 0.25
    reason: str = ""
    updated_at: datetime | None = None
    decay_at: datetime | None = None

    def to_dict(self) -> dict:
        return {
            "primary_mood": self.primary_mood,
            "secondary_mood": self.secondary_mood,
            "intensity": round(self.intensity, 2),
            "reason": self.reason,
            "updated_at": self.updated_at or datetime.now(timezone.utc),
            "decay_at": self.decay_at,
        }


def apply_decay(state: dict | None, now: datetime | None = None) -> dict:
    current_time = _utc(now) if now else datetime.now(timezone.utc)
    if not state:
        return MoodState(updated_at=current_time).to_dict()

    mood = state.get("primary_mood", "normal")
    decay_at = state.get("decay_at")
    if mood != "normal" and isinstance(decay_at, datetime) and current_time >= _utc(decay_at):
        return MoodState(
            primary_mood="normal",
            secondary_mood=None,
            intensity=0.25,
            reason="",
            updated_at=current_time,
            decay_at=None,
        ).to_dict()
    return state


def transition_mood(
    target_mood: str,
    intensity: float,
    reason: str = "",
    duration_minutes: int = 90,
    now: datetime | None = None,
) -> dict:
    current_time = _utc(now) if now else datetime.now(timezone.utc)
    safe_mood = target_mood if target_mood in ALLOWED_MOODS else "normal"
    clamped = max(0.0, min(1.0, intensity))
    decay_at = None if safe_mood == "normal" else current_time + timedelta(minutes=duration_minutes)
    return MoodState(
        primary_mood=safe_mood,
        intensity=clamped,
        reason=reason[:160],
        updated_at=current_time,
        decay_at=decay_at,
    ).to_dict()


def infer_mood_shift(user_text: str, now: datetime | None = None) -> dict | None:
    """Detect natural emotional cues in user text so Olivia's mood evolves live."""
    text = (user_text or "").strip()
    if not text:
        return None
    for pattern, target, intensity, reason in MOOD_RULES:
        if pattern.search(text):
            return transition_mood(target, intensity, reason=reason, duration_minutes=60, now=now)
    return None
