from pathlib import Path

from core.ai_router import AIRouter, _merge_gemini_contents
from core.mood_engine import infer_mood_shift
from core.web_search import needs_live_search
from workers.memory_worker import _parse_json_safe


def test_multi_key_rotation_initialization():
    router = AIRouter(
        gemini_api_key="g1",
        gemini_api_keys=["g1", "g2", "g3"],
        groq_api_key="q1",
        groq_api_keys=["q2"],
        openrouter_api_key="or1",
    )
    assert router.gemini_keys == ["g1", "g2", "g3"]
    assert router.groq_keys == ["q1", "q2"]
    assert router.openrouter_api_key == "or1"


def test_merge_gemini_contents_with_video_media():
    contents = _merge_gemini_contents(
        history=[{"role": "user", "content": "hey"}],
        user_message="dekho ye reel",
        media_base64="AAAA",
        media_mime="video/mp4",
    )
    assert len(contents) == 1
    parts = contents[0]["parts"]
    assert any(p.get("inline_data", {}).get("mime_type") == "video/mp4" for p in parts)


def test_infer_mood_shift_detects_real_emotions():
    shy = infer_mood_shift("tum bohot cute lag rahi ho")
    assert shy and shy["primary_mood"] == "shy"
    playful = infer_mood_shift("haha lol mast joke tha")
    assert playful and playful["primary_mood"] == "playful"
    sad = infer_mood_shift("aaj bohot sad feel ho raha hai")
    assert sad and sad["primary_mood"] == "emotional"
    assert infer_mood_shift("normal baat kar rahe hain") is None


def test_live_web_search_detector():
    assert needs_live_search("aaj ka IPL match score kya hai?")
    assert needs_live_search("Patna weather today")
    assert not needs_live_search("hi")
    assert not needs_live_search("kya kar rahi ho")


def test_memory_worker_robust_json_parser():
    raw = 'Sure! Here is the JSON:\n```json\n{"memories": [{"category": "profile", "content": "Lives in Patna"}], "checkpoint": ""}\n```'
    parsed = _parse_json_safe(raw)
    assert parsed["memories"][0]["content"] == "Lives in Patna"


def test_owner_media_slots_defined():
    mongo_src = (Path(__file__).resolve().parent.parent / "db" / "mongo.py").read_text(encoding="utf-8")
    for expected in ("start_media", "welcome_media", "profile_media", "game_media", "help_media"):
        assert expected in mongo_src
