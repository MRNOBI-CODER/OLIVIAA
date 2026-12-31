import re
import asyncio
import base64
import html
import io
import logging
import os
from pathlib import Path
import random
import time
from datetime import datetime, timedelta, timezone

from telegram import ChatMemberUpdated, ChatPermissions, InputMediaPhoto, ReactionTypeEmoji, Update
from telegram.constants import ChatAction, ParseMode
from telegram.error import BadRequest
from telegram.ext import ContextTypes

from adapters.telegram.dedupe import UpdateDeduplicator
from adapters.telegram.mod_handlers import detect_natural_mod_intent, is_mod_cancel, is_mod_confirm
from adapters.telegram.reply_gate import GroupReplyGate
from adapters.telegram.sender import send_human_reply
from adapters.telegram.ui.card_maker import mention_html, render_couple_card, render_leaderboard_card
from adapters.telegram.ui.effects import EFFECT_CONFETTI, EFFECT_FIRE, EFFECT_THUMBS_UP, effect_kwargs
from adapters.telegram.ui.keyboards import (
    admin_kb,
    bank_kb,
    bank_open_kb,
    confirm_kb,
    game_center_kb,
    group_welcome_kb,
    heist_join_kb,
    help_kb,
    main_menu_kb,
    memory_kb,
    owner_controls_kb,
    owner_kb,
    owner_logger_kb,
    owner_media_kb,
    owner_stickers_kb,
    profile_kb,
    quiz_kb,
    ranking_kb,
    settings_kb,
    shop_kb,
    tod_kb,
)
from adapters.telegram.ui.security import is_authorized_cb, parse_cb
from adapters.telegram.ui.typography import fmt_cents, stylize_ego, title
from config.settings import Settings
from core.ai_router import AIRouter
from core.humanizer import AntiRepetitionBuffer, strip_ai_slop
from core.memory_engine import (
    build_memory_query,
    compute_familiarity_label,
    has_followup_cue,
    has_instant_memory_cue,
    rank_relevant_memories,
)
from core.mood_engine import apply_decay, infer_mood_shift
from core.prompt_builder import build_system_prompt
from core.reality_engine import build_live_reality_context, extract_birthday_from_text
from core.web_search import needs_live_search, quick_web_search
from db.mongo import MEDIA_SLOTS, MongoManager, ensure_utc
from modules.game.anime_quiz import QUIZ_REWARD_CENTS, fetch_quiz_image_bytes, fetch_quiz_image_url, get_question, pick_random_question
from modules.game.heist import (
    HEIST_ENTRY_CENTS,
    HEIST_LOBBY_SECONDS,
    HEIST_MAX_PLAYERS,
    HeistManager,
    mention_html,
)
from modules.game.service import (
    BANK_FREE_LIMIT_CENTS,
    BANK_MONTHLY_FEE_CENTS,
    BOUNTY_MIN_CENTS,
    FUNNY_BANK_TERMS,
    MAX_VEHICLES,
    GameService,
)
from modules.stickers.service import StickerBrain
from modules.voice.service import synthesize_voice_bytes, transcribe_voice_groq
from workers.memory_worker import run_memory_extraction

logger = logging.getLogger(name)

LANG_CYCLE = ["hinglish", "hindi", "english"]
STYLE_CYCLE = ["natural", "short", "playful", "flirty", "roast"]
FREQ_CYCLE = ["low", "normal", "active"]
MAX_INLINE_VIDEO_BYTES = 19 * 1024 * 1024 + 512 * 1024  # 19.5 MB (Telegram Bot API 20 MB cap; >14MB auto-uses Gemini Files API)

REACTION_BY_MOOD = {
    "playful": "😂",
    "shy": "❤️",
    "excited": "🔥",
    "emotional": "🥺",
    "angry": "👀",
}

TRUTH_PROMPTS = [
    "Apna sabse embarrassing moment bata jo kisi ko nahi pata! 😂",
    "Is group mein sabse zyada drama kaun karta hai, sach bol?",
    "Last time kispe crush aaya tha aur baat kahan tak pahunchi? 👀",
    "Apne phone ki gallery mein sabse ajeeb photo kis cheez ki hai?",
    "Koi aisi jhooth jo tumne parents ko boli aur aaj tak pakde nahi gaye?",
    "Agar 1 din ke liye gayab ho sako toh sabse pehle kya karoge?",
]

DARE_PROMPTS = [
    "Abhi apna last sent WhatsApp/Telegram message bina edit kiye yahan paste kar! 😂",
    "Group mein kisi bhi ek bande ki 2 line mein full filmy tareef kar! 🎬",
    "Agle 5 minute tak har message ke end mein 'ji huzoor' likhna padega! 🤣",
    "Apni sabse cringe purani shayari ya status abhi group mein bhej!",
    "Is group ke kisi member ko 10 second mein ek funny nickname de!",
    "Voice note mein bina hase 'Kacha papad pakka papad' 5 baar tez bol ke bhej! 🎙",
]