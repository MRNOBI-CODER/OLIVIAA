"""Unit tests for OLIVIA V5 Ultimate upgrades (pure-Python, zero external DB needed)."""

from datetime import datetime

from adapters.telegram.reply_gate import is_interesting_group_message
from adapters.telegram.ui.effects import EFFECT_CONFETTI, EFFECT_FIRE, effect_kwargs
from adapters.telegram.ui.typography import BRAND_NORMAL, BRAND_SPECIAL
from core.memory_engine import (
    compute_familiarity_label,
    has_instant_memory_cue,
    rank_relevant_memories,
)
from core.prompt_builder import build_system_prompt, load_identity
from core.reality_engine import (
    IST,
    extract_birthday_from_text,
    get_today_occasion,
    ist_time_vibe,
)
from modules.game.anime_quiz import QUESTIONS, QUIZ_REWARD_CENTS, get_question
from modules.game.service import (
    AUTO_WANTED_MAX_CENTS,
    AUTO_WANTED_MIN_CENTS,
    BANK_FREE_LIMIT_CENTS,
    BANK_MONTHLY_FEE_CENTS,
    BOUNTY_EXPIRY_HOURS,
    BOUNTY_MIN_CENTS,
    DEFAULT_CATALOG,
    FUNNY_BANK_TERMS,
    GIVE_TAX_BPS,
    MAX_VEHICLES,
    STARTING_WALLET_CENTS,
    calc_auto_wanted_prize_cents,
)


def test_exact_ego_font_and_game_constants():
    assert BRAND_NORMAL == "𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ"
    assert BRAND_SPECIAL == "𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪"
    assert STARTING_WALLET_CENTS == 50000        # $500
    assert BANK_FREE_LIMIT_CENTS == 500000       # $5,000
    assert BANK_MONTHLY_FEE_CENTS == 19900       # $199/mo
    assert BOUNTY_MIN_CENTS == 100000            # $1,000 from Wallet
    assert BOUNTY_EXPIRY_HOURS == 24             # 24h auto-refund
    assert GIVE_TAX_BPS == 980                   # 9.8% tax on /give
    assert MAX_VEHICLES == 15
    assert AUTO_WANTED_MIN_CENTS == 100000       # $1,000
    assert AUTO_WANTED_MAX_CENTS == 500000       # $5,000
    assert "𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪" in FUNNY_BANK_TERMS
    assert "@EGOxCORE" in FUNNY_BANK_TERMS


def test_v5_separate_bikes_cars_gifts_and_visual_quiz():
    cats = {v["category"] for v in DEFAULT_CATALOG.values()}
    assert {"protection", "bikes", "cars", "gifts"} <= cats
    bikes = [k for k, v in DEFAULT_CATALOG.items() if v["category"] == "bikes"]
    cars = [k for k, v in DEFAULT_CATALOG.items() if v["category"] == "cars"]
    gifts = [k for k, v in DEFAULT_CATALOG.items() if v["category"] == "gifts"]
    assert len(bikes) >= 4
    assert len(cars) >= 4
    assert len(gifts) >= 5
    assert len(QUESTIONS) >= 15
    assert QUIZ_REWARD_CENTS == 15000
    q0 = get_question(0)
    assert q0 and len(q0.options) == 4 and q0.character_query


def test_auto_wanted_prize_bounds():
    for score in (3, 5, 10, 25, 100):
        for streak in (0, 2, 10):
            prize = calc_auto_wanted_prize_cents(score, streak)
            assert AUTO_WANTED_MIN_CENTS <= prize <= AUTO_WANTED_MAX_CENTS


def test_birthday_extraction_natural_inputs():
    ref = datetime(2026, 12, 27, 16, 0, tzinfo=IST)
    assert extract_birthday_from_text("Mera birthday 12 June ko hai", ref) == (12, 6)
    assert extract_birthday_from_text("my bday is Feb 7th", ref) == (7, 2)
    assert extract_birthday_from_text("birthday 15/03", ref) == (15, 3)
    assert extract_birthday_from_text("mera birthday 12 ko hai", ref) == (12, 1)
    assert extract_birthday_from_text("29 tarik ko mera bday hai", ref) == (29, 12)
    assert extract_birthday_from_text("kal movie dekhne chalein?", ref) is None


def test_occasions_and_live_reality_prompt():
    ny = datetime(2027, 1, 1, 0, 1, tzinfo=IST)
    occ_ny = get_today_occasion(ny)
    assert occ_ny and occ_ny["slug"] == "new_year" and occ_ny["trigger_hour"] == 0 and occ_ny["trigger_min"] == 1

    olivia_bday = datetime(2027, 2, 7, 10, 0, tzinfo=IST)
    assert get_today_occasion(olivia_bday)["slug"] == "olivia_birthday"

    assert "IST" in ist_time_vibe(ny)

    identity = load_identity()
    prompt = build_system_prompt(
        identity=identity,
        mood={"primary_mood": "normal", "intensity": 0.3},
        chat_scope="private",
        live_reality_context="- Live Patna/Nalanda weather right now: 14°C, foggy/misty",
    )
    assert "14°C, foggy/misty" in prompt


def test_2speed_memory_helpers():
    assert has_instant_memory_cue("Mera birthday 12 June ko hai")
    assert has_instant_memory_cue("Main Patna mein rehta hoon")
    assert not has_instant_memory_cue("ok")
    assert not has_instant_memory_cue("hmm")

    mems = [
        {"content": "User lives in Patna", "importance": 0.6},
        {"content": "User loves cricket and IPL", "importance": 0.7},
        {"content": "User has law exam next week", "importance": 0.8},
    ]
    ranked = rank_relevant_memories(mems, "Aaj IPL match dekha?", limit=2)
    assert len(ranked) == 2
    assert "cricket" in ranked[0].lower() or "ipl" in ranked[0].lower()

    assert compute_familiarity_label(2)
    assert compute_familiarity_label(50) != compute_familiarity_label(2)


def test_smart_group_observer_filters_filler():
    assert not is_interesting_group_message("ok")
    assert not is_interesting_group_message("hmm")
    assert not is_interesting_group_message("gm")
    assert is_interesting_group_message("Bhai aaj raat bgmi khelte hain kya? 😂")
    assert is_interesting_group_message("Yaar mera exam kal hai bahut tension ho rahi hai")


def test_telegram_native_effects_private_only():
    assert effect_kwargs(EFFECT_CONFETTI, is_private=True) == {"message_effect_id": EFFECT_CONFETTI}
    assert effect_kwargs(EFFECT_FIRE, is_private=False) == {}


def test_humanizer_strips_markdown_and_robotic_phrases():
    from core.humanizer import strip_ai_slop
    raw = "Certainly! **Haan yaar** main bilkul theek hoon. Feel free to ask anything else!"
    cleaned = strip_ai_slop(raw)
    assert "**" not in cleaned
    assert "certainly" not in cleaned.lower()
    assert "feel free to ask" not in cleaned.lower()
    assert "Haan yaar" in cleaned


def test_stylize_ego_exact_font_and_trends_parser():
    from adapters.telegram.ui.typography import stylize_ego
    from core.reality_engine import _parse_rss_titles

    assert stylize_ego("Ego Networks") == "𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ"
    assert stylize_ego("Olivia Bond") == "𝐎ʟɪᴠɪᴀ 𝐁ᴏɴᴅ"
    assert stylize_ego("Total Net Worth") == "𝐓ᴏᴛᴀʟ 𝐍ᴇᴛ 𝐖ᴏʀᴛʜ"

    sample_rss = """<?xml version="1.0"?><rss><channel>
        <item><title>Pushpa 3 Viral Debate - SomeNews</title></item>
        <item><title>India vs Australia Thriller</title></item>
    </channel></rss>"""
    parsed = _parse_rss_titles(sample_rss, limit=5)
    assert len(parsed) == 2
    assert "India vs Australia Thriller" in parsed
