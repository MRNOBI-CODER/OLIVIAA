from datetime import datetime, timedelta, timezone

import pytest

from core.ai_router import _extract_gemini_text, _merge_gemini_contents
from core.mood_engine import apply_decay
from core.prompt_builder import build_system_prompt, load_identity
from modules.game.anime_quiz import QUESTIONS, QUIZ_REWARD_CENTS, get_question, pick_random_question


def test_merge_gemini_contents_merges_consecutive_user_messages():
    history = [
        {"role": "assistant", "content": "leading model msg should drop"},
        {"role": "user", "content": "hi"},
        {"role": "user", "content": "kya kar rahi ho"},
        {"role": "assistant", "content": "bas padhai"},
        {"role": "user", "content": "sun na"},
    ]
    contents = _merge_gemini_contents(history, "ek baat bata")
    assert contents[0]["role"] == "user"
    assert len(contents) == 3
    assert [c["role"] for c in contents] == ["user", "model", "user"]
    assert "hi\nkya kar rahi ho" in contents[0]["parts"][0]["text"]
    assert "sun na" in contents[2]["parts"][0]["text"]
    assert "<user_message>ek baat bata</user_message>" in contents[2]["parts"][0]["text"]


def test_extract_gemini_text_skips_thought_parts():
    payload = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {"text": "internal thought", "thought": True},
                        {"text": "Haan bolo kya scene hai!"},
                    ]
                }
            }
        ]
    }
    assert _extract_gemini_text(payload) == "Haan bolo kya scene hai!"


def test_extract_gemini_text_raises_cleanly_on_empty_candidates():
    with pytest.raises(ValueError, match="SAFETY"):
        _extract_gemini_text({"candidates": [], "promptFeedback": {"blockReason": "SAFETY"}})


def test_mood_decay_handles_naive_mongodb_datetimes():
    naive_past = datetime(2025, 1, 1, 12, 0, 0)
    state = {"primary_mood": "angry", "intensity": 0.8, "decay_at": naive_past}
    decayed = apply_decay(state, now=datetime(2025, 1, 2, 12, 0, 0, tzinfo=timezone.utc))
    assert decayed["primary_mood"] == "normal"


def test_prompt_builder_applies_language_and_style():
    identity = load_identity()
    prompt = build_system_prompt(
        identity=identity,
        mood={"primary_mood": "playful", "intensity": 0.6},
        chat_scope="private",
        user_name="Raj",
        language="english",
        response_style="roast",
    )
    assert "Talking to: Raj" in prompt
    assert "Gen-Z Indian English" in prompt
    assert "friendly roasting" in prompt


def test_anime_quiz_bank_integrity():
    assert len(QUESTIONS) >= 25
    assert QUIZ_REWARD_CENTS == 15000
    for q in QUESTIONS:
        assert len(q.options) == 4
        assert 0 <= q.correct <= 3
        assert get_question(q.idx) == q
    assert pick_random_question() in QUESTIONS
