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

from telegram import InlineKeyboardMarkup, ChatMemberUpdated, ChatPermissions, InputMediaPhoto, ReactionTypeEmoji, Update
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

logger = logging.getLogger(__name__)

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


def _fmt_dt(value) -> str:
    dt = ensure_utc(value)
    if dt:
        return dt.strftime("%d %b %Y, %H:%M UTC")
    return "Never"


def _fmt_uptime(seconds: int) -> str:
    hrs, rem = divmod(seconds, 3600)
    mins, secs = divmod(rem, 60)
    return f"{hrs}h {mins}m {secs}s"


async def _safe_edit(query, text: str, reply_markup=None, parse_mode=None) -> None:
    """Edit text or media caption cleanly and ignore harmless 'Message is not modified' errors."""
    try:
        if query.message and (query.message.photo or query.message.animation or query.message.video):
            await query.edit_message_caption(caption=text, reply_markup=reply_markup, parse_mode=parse_mode)
        else:
            await query.edit_message_text(
                text=text,
                reply_markup=reply_markup,
                parse_mode=parse_mode,
                disable_web_page_preview=True,
            )
    except BadRequest as exc:
        if "message is not modified" in str(exc).lower():
            return
        logger.warning("Edit message failed: %s", exc)


class OliviaHandlers:
    def __init__(
        self,
        mongo: MongoManager,
        router: AIRouter,
        identity: dict,
        reply_gate: GroupReplyGate,
        dedupe: UpdateDeduplicator,
        anti_repeat: AntiRepetitionBuffer,
        settings: Settings,
    ) -> None:
        self.mongo = mongo
        self.router = router
        self.identity = identity
        self.reply_gate = reply_gate
        self.dedupe = dedupe
        self.anti_repeat = anti_repeat
        self.settings = settings
        self.game = GameService(mongo.db)
        self.heist = HeistManager()
        self._heist_tasks: dict[int, asyncio.Task] = {}
        self.tg_logger = None
        self.arcade = None
        self.stickers = StickerBrain(mongo.db, router)
        self.maintenance = False
        self.bot_username = settings.telegram_bot_username.lstrip("@")
        self._started_at = time.monotonic()
        # Owner interactive states
        self._pending_media_slot: dict[int, str] = {}
        self._pending_pack_add: set[int] = set()
        self._pending_logger_id: set[int] = set()
        self._msg_since_mem: dict[tuple[int, int], int] = {}
        self._claimed_group_quizzes: set[tuple[int, int]] = set()
        self._quiz_attempted_users: dict[tuple[int, int], set[int]] = {}
        self._quiz_rewarded_keys: set[tuple[int, int]] = set()
        self._last_media: dict[tuple[int, int], tuple[str, str, float]] = {}
        self._pending_mod_action: dict[tuple[int, int], dict] = {}
        self._global_chat_cache: tuple[bool, float] = (True, 0.0)
        self._seen_media_groups: dict[str, float] = {}
        self._gc_spam_times: dict[tuple[int, int], list[float]] = {}
        self._gc_spam_cooldown: dict[tuple[int, int], float] = {}

    def _sync_logger_media(self, slot: str, file_id: str = "", media_type: str = "photo") -> None:
        tg_log = getattr(self, "tg_logger", None)
        if slot == "logger_media" and tg_log is not None:
            tg_log.set_media(file_id, media_type)

    def _check_gc_spam(self, chat_id: int, user_id: int, text: str) -> bool:
        """Detect rapid message flooding or repeated-char spam in a group chat (with 45s cooldown)."""
        now_m = time.monotonic()
        key = (chat_id, user_id)
        if len(self._gc_spam_times) > 400:
            self._gc_spam_times = {
                k: [t for t in v if (now_m - t) <= 12.0]
                for k, v in self._gc_spam_times.items()
                if v and (now_m - v[-1]) <= 12.0
            }
        times = [t for t in self._gc_spam_times.get(key, []) if (now_m - t) <= 10.0]
        times.append(now_m)
        self._gc_spam_times[key] = times

        stripped = (text or "").strip()
        char_flood = len(stripped) >= 80 and len(set(stripped.lower().replace(" ", ""))) <= 4
        if len(times) >= 4 or char_flood:
            last_cd = self._gc_spam_cooldown.get(key, 0.0)
            if (now_m - last_cd) >= 45.0:
                self._gc_spam_cooldown[key] = now_m
                self._gc_spam_times[key] = []
                return True
        return False

    def _is_owner(self, user_id: int) -> bool:
        return user_id in self.settings.owner_id_set

    def _parse_env_id_set(self, *env_names: str) -> set[int]:
        ids: set[int] = set()
        env_file_vals: dict[str, str] = {}
        try:
            env_path = Path(".env")
            if env_path.exists():
                for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    env_file_vals[k.strip()] = v.strip().strip('"').strip("'")
        except Exception:
            pass
        for name in env_names:
            raw = os.getenv(name, "") or env_file_vals.get(name, "")
            for tok in raw.replace(";", ",").split(","):
                tok = tok.strip()
                if tok.isdigit():
                    ids.add(int(tok))
        return ids

    def _is_aliza(self, user_id: int) -> bool:
        return user_id in self._parse_env_id_set("ALIZA_USER_ID", "ALIZA_IDS")

    def _is_raj(self, user_id: int) -> bool:
        raj_ids = self._parse_env_id_set("RAJ_USER_ID", "RAJ_IDS")
        if raj_ids:
            return user_id in raj_ids
        return self._is_owner(user_id)

    async def _generate_natural_tod(self, mode: str, user_name: str, user_id: int) -> str:
        """Generate a fresh, unscripted Truth or Dare in Olivia's natural Hinglish bestie voice."""
        if not hasattr(self, "_recent_tod"):
            self._recent_tod: dict[int, list[str]] = {}
        recent = self._recent_tod.setdefault(user_id, [])

        who = user_name or "dost"
        rel_hint = ""
        if self._is_aliza(user_id):
            who = "Aliza"
            rel_hint = "You are talking to Aliza (your close bestie & Raj's wife). Keep it fun, cheeky, respectful bestie energy."
        elif self._is_raj(user_id):
            who = "Raj"
            rel_hint = "You are talking to Raj (your close equal friend & Aliza's husband). Keep it playful, slightly savage bestie banter."

        truth_vibes = [
            "a funny embarrassing moment or secret habit",
            "a brutally honest confession about friends or group chat drama",
            "a cheeky crush/love/relationship honesty question (clean & fun)",
            "a wild late-night overthinking or phone-history secret",
            "a savage 'who in this chat / real life' question",
            "an unfiltered truth about ego, jealousy, or a lie they told recently",
        ]
        dare_vibes = [
            "a hilarious Telegram chat dare (voice note, weird sticker, or funny status/bio for 5 mins)",
            "a playful roast or overly dramatic compliment dare in chat",
            "a funny real-life quick dare they can do right now and report back",
            "a bold honesty dare (texting/tagging someone something funny in chat)",
            "a goofy roleplay or filmy Bollywood dialogue dare for the next 2 messages",
        ]
        vibe = random.choice(truth_vibes if mode == "truth" else dare_vibes)
        avoid_txt = ""
        if recent:
            avoid_txt = "\nDo NOT repeat or closely copy any of these recent prompts:\n- " + "\n- ".join(recent[-6:])

        sys_prompt = (
            "You are Olivia, a witty, natural, slightly mischievous Indian college-girl bestie (20s, LLB student). "
            "Write ONE fresh, unscripted, totally natural "
            f"{'TRUTH question' if mode == 'truth' else 'DARE challenge'} for {who} in casual everyday Hinglish "
            "(Roman Hindi + light English, exact natural texting style like a real bestie — NEVER scripted, NEVER robotic, "
            "NEVER formal English, NO 'Truth:'/'Dare:' prefix, NO numbering). "
            f"Angle/vibe for this turn: {vibe}. {rel_hint} "
            "Keep it 1–2 short punchy lines with 1–2 natural emojis max. Make it fun, spicy-playful, safe, and actually engaging!"
            f"{avoid_txt}"
        )
        try:
            resp = await self.router.generate(
                system_prompt=sys_prompt,
                history=[],
                user_message=f"Give {who} a fresh natural {mode} right now in your own style!",
            )
            txt = (resp.text or "").strip().strip('"').strip("'")
            if txt and len(txt) >= 8:
                recent.append(txt[:120])
                if len(recent) > 8:
                    del recent[:-8]
                return txt
        except Exception as exc:
            logger.warning("Natural ToD AI generation failed, using fallback: %s", exc)
        return random.choice(TRUTH_PROMPTS if mode == "truth" else DARE_PROMPTS)

    async def _is_admin(self, user_id: int) -> bool:
        if user_id in self.settings.admin_id_set:
            return True
        return user_id in await self.mongo.get_extra_admins()

    async def _send_with_slot_media(
        self,
        message,
        slot: str,
        text: str,
        reply_markup=None,
        fallback_url: str = "",
        effect_id: str | None = None,
        parse_mode: str | None = None,
    ) -> None:
        is_private = bool(message.chat and message.chat.type == "private")
        ek = effect_kwargs(effect_id, is_private) if effect_id else {}
        pm = {"parse_mode": parse_mode} if parse_mode else {}
        media = await self.mongo.get_media_slot(slot)
        target = (media or {}).get("file_id") or fallback_url.strip()
        mtype = (media or {}).get("media_type") or ("animation" if target.lower().endswith(".gif") else "photo")
        if target:
            try:
                if mtype == "animation":
                    await message.reply_animation(animation=target, caption=text, reply_markup=reply_markup, **pm, **ek)
                elif mtype == "video":
                    await message.reply_video(video=target, caption=text, reply_markup=reply_markup, **pm, **ek)
                else:
                    await message.reply_photo(photo=target, caption=text, reply_markup=reply_markup, **pm, **ek)
                return
            except Exception as exc:
                logger.warning("Slot media '%s' failed (%s), falling back to text.", slot, exc)
        await message.reply_text(text, reply_markup=reply_markup, **pm, **ek)

    async def _ensure_user(self, user) -> dict:
        now = datetime.now(timezone.utc)
        await self.mongo.db.users.update_one(
            {"user_id": user.id},
            {
                "$set": {
                    "user_id": user.id,
                    "first_name": user.first_name or "",
                    "username": user.username or "",
                    "last_seen_at": now,
                },
                "$setOnInsert": {
                    "first_seen_at": now,
                    "language": "hinglish",
                    "response_style": "natural",
                    "voice_replies": False,
                    "proactive_opt_out": False,
                    "followup_enabled": True,
                    "role": "owner" if self._is_owner(user.id) else "user",
                },
            },
            upsert=True,
        )
        return await self.mongo.db.users.find_one({"user_id": user.id})

    async def _ensure_group(self, chat) -> dict:
        now = datetime.now(timezone.utc)
        await self.mongo.db.groups.update_one(
            {"chat_id": chat.id},
            {
                "$set": {
                    "chat_id": chat.id,
                    "title": chat.title or "",
                    "last_activity_at": now,
                    "silence_nudged": False,
                },
                "$setOnInsert": {
                    "chat_enabled": True,
                    "game_enabled": True,
                    "auto_quiz_enabled": True,
                    "chat_frequency": "normal",
                },
            },
            upsert=True,
        )
        return await self.mongo.db.groups.find_one({"chat_id": chat.id})

    # ---------- Text renderers ----------

    async def _home_text(self, user) -> str:
        first_name = (user.first_name or "there") if user else "there"
        uid = user.id if user else 0
        acc = await self.game.get_or_create_account(uid, first_name) if uid else {}
        wallet = fmt_cents(acc.get("wallet_cents", 50_000))
        bank_line = f"Safe ({fmt_cents(acc.get('bank_cents', 0))})" if acc.get("bank_opened") else "Not Opened"
        return (
            f"Hey {first_name}, I'm 𝐎ʟɪᴠɪᴀ. ♡\n\n"
            "Tell me about your day, send photos or voice notes, or team up with friends for a group heist.\n\n"
            f"💰 Wallet: {wallet}  •  🏦 Bank: {bank_line}\n"
            "🎁 /daily  •  Claim your daily reward"
        )

    async def _owner_text(self, tab: str = "home") -> str:
        if tab == "logger":
            cur_id = await self.mongo.get_logger_chat_id(default=self.settings.log_group_id)
            pic_slot = await self.mongo.get_media_slot("logger_media")
            id_line = f"`{cur_id}` (✅ Active)" if cur_id else "⚪ Not Set (Disabled)"
            pic_line = f"✅ Set ({pic_slot.get('media_type', 'photo')})" if pic_slot else "⚪ Default (Text Only)"
            return (
                "📡 𝐎ᴡɴᴇʀ 𝐋ᴏɢɢᴇʀ 𝐒ᴇᴛᴜᴘ — 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪\n\n"
                f"• Logger Chat ID: {id_line}\n"
                f"• Logger Pic: {pic_line}\n\n"
                "Use the buttons below to set or update your Logger Group/Channel ID and custom Logger Pic live (no restart needed).\n"
                "Tip: Make sure the bot is added as an Admin in your Logger Group/Channel."
            )
        if tab == "media":
            slots = await self.mongo.get_all_media_slots()
            lines = [f"• {s}: {'✅ Set' if slots.get(s) else '⚪ Default (Text)'}" for s in MEDIA_SLOTS]
            return (
                "🖼 𝐎ᴡɴᴇʀ 𝐈ᴍᴀɢᴇ / 𝐌ᴇᴅɪᴀ 𝐌ᴀɴᴀɢᴇʀ\n\n"
                + "\n".join(lines)
                + "\n\nTap any slot below and send a Photo, GIF, Video, or Image URL to update it live.\n"
                "Quick command: `/setmedia start_media` (photo/GIF pe reply karke)"
            )
        if tab == "stickers":
            packs = await self.stickers.list_packs()
            total = await self.mongo.db.stickers_bank.count_documents({})
            auto_learn = await self.mongo.get_feature_flag("auto_learn_stickers", default=False)
            pack_lines = []
            for p_doc in packs:
                pname = str(p_doc.get("_id") or "custom")
                cnt = p_doc.get("count", 0)
                if pname != "custom":
                    pack_lines.append(
                        f'• <a href="https://t.me/addstickers/{html.escape(pname)}">{html.escape(pname)}</a> ({cnt}) — <code>/delpack {html.escape(pname)}</code>'
                    )
                else:
                    pack_lines.append(f"• <code>custom</code> ({cnt}) — <code>/delpack custom</code>")
            if not pack_lines:
                pack_lines = ["No sticker packs saved yet."]
            return (
                "🎭 𝐒ᴍᴀʀᴛ 𝐒ᴛɪᴄᴋᴇʀ 𝐁ʀᴀɪɴ (Gemini Vision)\n\n"
                f"Total Learned Stickers: {total}\n"
                f"Auto-Learn User Stickers: {'✅ ON' if auto_learn else '⚪ OFF'}\n\n"
                "Saved Packs (tap any name to preview all stickers!):\n"
                + "\n".join(pack_lines)
                + "\n\nTap <code>/delpack ...</code> to copy & delete any pack."
            )
        if tab == "shop":
            items = await self.game.list_catalog()
            grouped = {"bikes": [], "cars": [], "gifts": [], "protection": []}
            for it in items:
                cat = it.get("category", "gifts")
                pic = "🖼" if it.get("media_file_id") else "▫️"
                grouped.setdefault(cat, []).append(f"  {pic} `{it['item_id']}` — {it['name']} ({fmt_cents(it['price_cents'])})")
            return (
                "🛒 𝐎ᴡɴᴇʀ 𝐒ʜᴏᴘ & 𝐈ᴛᴇᴍꜱ — 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪\n\n"
                f"🏍 𝐁ɪᴋᴇꜱ ({len(grouped['bikes'])}):\n" + ("\n".join(grouped["bikes"]) or "  None") + "\n\n"
                f"🚘 𝐂ᴀʀꜱ ({len(grouped['cars'])}):\n" + ("\n".join(grouped["cars"]) or "  None") + "\n\n"
                f"🎁 𝐆ɪғᴛꜱ ({len(grouped['gifts'])}):\n" + ("\n".join(grouped["gifts"]) or "  None") + "\n\n"
                "Commands:\n"
                "• `/additem <bikes|cars|gifts|protection> <price> <Name>` (photo pe reply = auto pic!)\n"
                "• `/setitempic <item_id>` (photo/GIF pe reply ya URL)\n"
                "• `/delitem <item_id>`"
            )
        if tab == "controls":
            c_on = await self.mongo.get_feature_flag("global_chat_enabled", default=True)
            g_on = await self.mongo.get_feature_flag("global_game_enabled", default=True)
            q_on = await self.mongo.get_feature_flag("global_quiz_enabled", default=True)
            v_on = await self.mongo.get_feature_flag("global_voice_enabled", default=False)
            return (
                "🎛 𝐎ᴡɴᴇʀ 𝐆ʟᴏʙᴀʟ 𝐂ᴏɴᴛʀᴏʟs — 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪\n\n"
                "Master switches for Global Chat, Game Economy, Auto-Quiz, Voice, and Maintenance Mode (Owner Only):\n\n"
                f"• Global Chat: {'🟢 ON' if c_on else '🔴 OFF'}\n"
                f"• Global Game: {'🟢 ON' if g_on else '🔴 OFF'}\n"
                f"• Global Auto-Quiz: {'🟢 ON' if q_on else '🔴 OFF'}\n"
                f"• Global Voice: {'🎙 ON' if v_on else '🔇 OFF'}\n"
                f"• Maintenance: {'🔴 ON' if self.maintenance else '🟢 OFF'}"
            )
        if tab == "bcast":
            return (
                "📢 𝐎ᴡɴᴇʀ 𝐁ʀᴏᴀᴅᴄᴀsᴛ 𝐂ᴇɴᴛᴇʀ\n\n"
                "• `/broadcast <text>` — Broadcast to all DM users\n"
                "• `/gbroadcast <text>` — Broadcast to all active groups\n"
                "• Rich Media Broadcast: Kisi bhi Photo, Video, GIF ya Banner message pe reply karke `/broadcast` ya `/gbroadcast` likh de — exact copy sabko chali jayegi!"
            )
        if tab == "admins":
            extra = await self.mongo.get_extra_admins()
            env_admins = self.settings.admin_id_set
            all_ids = sorted(env_admins | extra)
            lines = [f"• `{aid}` ({'Owner' if self._is_owner(aid) else 'Admin'})" for aid in all_ids] or ["None"]
            return (
                "🛡 𝐀ᴅᴍɪɴ 𝐌ᴀɴᴀɢᴇᴍᴇɴᴛ\n\n"
                + "\n".join(lines)
                + "\n\nCommands: `/addadmin <user_id>` | `/deladmin <user_id>`"
            )
        if tab == "cmds":
            return (
                "📋 𝐎ᴡɴᴇʀ 𝐀ʟʟ 𝐂ᴏᴍᴍᴀɴᴅs\n\n"
                "• `/owner` — Full Owner Control Center\n"
                "• `/additem` / `/delitem` / `/setitempic` — Manage Bikes, Cars, Gifts & Pics\n"
                "• `/addpack` / `/delpack` — Add or remove Smart Sticker Packs\n"
                "• `/setmedia <slot>` / `/resetmedia <slot>` — Change start/welcome/profile/game/help image/GIF\n"
                "• `/broadcast` / `/gbroadcast` — Broadcast to all users or groups\n"
                "• `/testai` — Live Gemini / Groq / OpenRouter ping\n"
                "• `/botstatus` — DB, stickers & voice live status\n"
                "• `/grouplist` — List tracked groups\n"
                "• `/addadmin` / `/deladmin` — Manage admins\n"
                "• `/admin` — Admin overview panel"
            )
        users = await self.mongo.db.users.count_documents({})
        groups = await self.mongo.db.groups.count_documents({})
        mems = await self.mongo.db.memories.count_documents({})
        stickers = await self.mongo.db.stickers_bank.count_documents({})
        g_voice = await self.mongo.get_feature_flag("global_voice_enabled", default=False)
        uptime = _fmt_uptime(int(time.monotonic() - self._started_at))
        return (
            "👑 𝐎ᴡɴᴇʀ 𝐏ᴀɴᴇʟ — 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪\n\n"
            f"Users: {users} | Groups: {groups}\n"
            f"Memories: {mems} | Stickers: {stickers}\n"
            f"Global Voice Replies: {'🎙 ON' if g_voice else '🔇 OFF (Default)'}\n"
            f"AI Keys: Gemini({len(self.router.gemini_keys)}) | Groq({len(self.router.groq_keys)}) | OR({1 if self.router.openrouter_api_key else 0})\n"
            f"Uptime: {uptime} | Maint: {'🔴 ON' if self.maintenance else '🟢 OFF'}"
        )

    async def _profile_text(self, user) -> str:
        doc = await self._ensure_user(user)
        mem_count = await self.mongo.db.memories.count_documents({"user_id": user.id})
        msg_count = await self.mongo.db.messages_buffer.count_documents({"user_id": user.id, "role": "user"})
        bond_styled = stylize_ego(compute_familiarity_label(msg_count))
        acc = await self.game.get_or_create_account(user.id, user.first_name or "")
        prot = ensure_utc(acc.get("protected_until"))
        prot_str = _fmt_dt(prot) if prot and prot > datetime.now(timezone.utc) else stylize_ego("None")
        bank_str = (
            f"{fmt_cents(acc['bank_cents'])} ({stylize_ego('100% Safe')})"
            if acc.get("bank_opened")
            else f"{stylize_ego('Not Opened')} (/bank)"
        )
        net_worth = fmt_cents(acc["wallet_cents"] + acc["bank_cents"])
        wanted_str = (
            f"🚨 {stylize_ego('Auto Wanted')} ({fmt_cents(acc.get('auto_wanted_prize_cents', 0))})"
            if acc.get("auto_wanted")
            else f"✅ {stylize_ego('Clean')}"
        )
        vault_cnt = sum(acc.get("gift_vault", {}).values())
        bday_line = (
            f"🎂 {stylize_ego('Birthday')}: {doc['birthday_day']:02d}/{doc['birthday_month']:02d}\n"
            if doc.get("birthday_day") and doc.get("birthday_month")
            else ""
        )
        partner_str = f"💍 {doc['partner_name']}" if doc.get("partner_id") else f"💫 {stylize_ego('Single')}"
        return (
            f"✿ {title('my_profile')} — 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪\n\n"
            f"👤 {stylize_ego('Name')}: {user.first_name or '-'}\n"
            f"🔗 {stylize_ego('Username')}: @{user.username if user.username else 'none'}\n"
            f"🆔 {stylize_ego('User ID')}: {user.id}\n"
            f"💑 {stylize_ego('Partner')}: {partner_str}\n"
            f"{bday_line}"
            f"❤️ {stylize_ego('Olivia Bond')}: {bond_styled}\n"
            f"🧠 {stylize_ego('Mind Memories')}: {mem_count} | 💬 {stylize_ego('Total Msgs')}: {msg_count}\n"
            f"📅 {stylize_ego('First Met')}: {_fmt_dt(doc.get('first_seen_at'))}\n\n"
            f"💰 {stylize_ego('Wallet')} ({stylize_ego('Robbable')}): {fmt_cents(acc['wallet_cents'])}\n"
            f"🏦 {stylize_ego('Bank')}: {bank_str}\n"
            f"💎 {stylize_ego('Total Net Worth')}: {net_worth}\n\n"
            f"🔫 {stylize_ego('Kills')}: {acc['kills']} | 💸 {stylize_ego('Robs')}: {acc.get('robs', 0)} | 🔥 {stylize_ego('Kill Streak')}: {acc['kill_streak']} | ☠ {stylize_ego('Deaths')}: {acc['deaths']}\n"
            f"🚨 {stylize_ego('Status')}: {wanted_str}\n"
            f"🛡 {stylize_ego('Active Shield')}: {prot_str}\n\n"
            f"🎌 {stylize_ego('Quiz Wins')}: {acc.get('quiz_wins', 0)} | 🎁 {stylize_ego('Daily Streak')}: {acc.get('daily_streak', 0)}d\n"
            f"🚘 {stylize_ego('Vehicles')}: {len(acc.get('vehicles', []))}/{MAX_VEHICLES} | 🎀 {stylize_ego('Gift Vault')}: {vault_cnt}"
        )

    async def _memory_text(self, user_id: int, chat_id: int, is_group: bool, category: str = "all") -> str:
        query = build_memory_query(user_id, chat_id, is_group)
        if category != "all":
            query["category"] = category
        docs = await self.mongo.db.memories.find(query).sort("importance", -1).limit(10).to_list(length=10)
        label = "All" if category == "all" else category.title()
        if not docs:
            return f"🧠 {title('memory')} ({label})\n\nNo memories saved in this category yet — just chat naturally and Olivia will remember over time. ♡"
        lines = [f"• {d.get('content', '')}" for d in docs]
        return f"🧠 {title('memory')} ({label})\n\n" + "\n".join(lines)

    async def _game_prof_text(self, user) -> str:
        acc = await self.game.get_or_create_account(user.id, user.first_name or "")
        prot = ensure_utc(acc.get("protected_until"))
        prot_str = _fmt_dt(prot) if prot and prot > datetime.now(timezone.utc) else "None"
        bank_str = fmt_cents(acc["bank_cents"]) if acc.get("bank_opened") else "Closed (/bank se FREE khol)"
        wanted_str = f"🚨 {stylize_ego('Auto Wanted')} ({fmt_cents(acc.get('auto_wanted_prize_cents', 0))})" if acc.get("auto_wanted") else "Clean"
        return (
            f"🎮 {title('game_center')} — {user.first_name}\n\n"
            f"Wallet (Robbable): {fmt_cents(acc['wallet_cents'])}\n"
            f"Bank (100% Safe): {bank_str}\n"
            f"Kills: {acc['kills']} | Robs: {acc.get('robs', 0)} | Streak: {acc['kill_streak']} | Deaths: {acc['deaths']}\n"
            f"Status: {wanted_str}\n"
            f"Quiz Wins: {acc.get('quiz_wins', 0)} | Daily Streak: {acc.get('daily_streak', 0)}d\n"
            f"Garage: {len(acc.get('vehicles', []))}/{MAX_VEHICLES} | Shield: {prot_str}"
        )

    async def _bank_text(self, user) -> str:
        acc = await self.game.get_or_create_account(user.id, user.first_name or "")
        fee_note = (
            f"VIP Locker Fee: {fmt_cents(BANK_MONTHLY_FEE_CENTS)}/month (active > {fmt_cents(BANK_FREE_LIMIT_CENTS)})"
            if acc["bank_cents"] > BANK_FREE_LIMIT_CENTS
            else f"Free Locker up to {fmt_cents(BANK_FREE_LIMIT_CENTS)} ({fmt_cents(BANK_MONTHLY_FEE_CENTS)}/mo above)"
        )
        return (
            f"🏦 {title('bank')} — 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪\n\n"
            f"💰 Wallet (Robbable without Shield): {fmt_cents(acc['wallet_cents'])}\n"
            f"🔒 Bank (100% Safe Always): {fmt_cents(acc['bank_cents'])}\n"
            f"ℹ️ {fee_note}\n\n"
            "Commands: /deposit <amt>, /withdraw <amt>, /give <amt>"
        )

    async def _wanted_panel_text(self) -> str:
        current = await self.game.get_current_auto_wanted()
        top = await self.game.get_rankings("wanted", limit=5)
        board = "\n".join(
            f"{i}. {r.get('name') or r['user_id']} — {r.get('crime_score', 0)} crimes ({r.get('kills', 0)}K/{r.get('robs', 0)}R)"
            for i, r in enumerate(top, 1)
        ) or "No criminal records logged yet."
        if current:
            return (
                "🚨 𝐀ᴜᴛᴏ 𝐖ᴀɴᴛᴇᴅ — 𝐋ɪᴠᴇ 𝐓ᴀʀɢᴇᴛ 🚨\n\n"
                f"☠ Criminal: {current.get('name') or current['user_id']} (`{current['user_id']}`)\n"
                f"🔥 Crime Score: {current.get('crime_score', 0)} ({current.get('kills', 0)}K/{current.get('robs', 0)}R)\n"
                f"💰 Prize: {fmt_cents(current.get('auto_wanted_prize_cents', 0))}\n"
                "Use `/kill` or `/rob` on the target to claim the reward!\n\n"
                f"📋 Top Criminals:\n{board}"
            )
        return (
            "🚨 𝐀ᴜᴛᴏ 𝐖ᴀɴᴛᴇᴅ 𝐁ᴏᴀʀᴅ\n\n"
            "No active Auto-Wanted target right now. Auto-Wanted triggers at 3+ combined kills & robberies (Reward: $1,000–$5,000).\n\n"
            f"📋 Top Criminals:\n{board}"
        )

    async def _ranking_with_top(self, kind: str, viewer_id: int | None = None) -> tuple[str, tuple[int, str] | None]:
        rows = await self.game.get_rankings(kind=kind, limit=10)
        header = (
            f"🏆 𝐋ᴇᴀᴅᴇʀʙᴏᴀʀᴅ — 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪\n"
            f"✨ {stylize_ego(kind.title())} 𝐓ᴏᴘ 10\n"
            "━━━━━━━━━━━━━━━\n"
        )
        if not rows:
            return header + "No player data available yet.", None
        badges = {1: "🥇", 2: "🥈", 3: "🥉", 4: "4️⃣", 5: "5️⃣", 6: "6️⃣", 7: "7️⃣", 8: "8️⃣", 9: "9️⃣", 10: "🔟"}
        lines = []
        viewer_pos = None
        top_info: tuple[int, str] | None = None
        for idx, r in enumerate(rows, 1):
            uid_r = int(r["user_id"])
            raw_name = r.get("name") or f"User {uid_r}"
            if idx == 1:
                top_info = (uid_r, raw_name)
            if viewer_id and uid_r == viewer_id:
                viewer_pos = idx
            if kind == "kills":
                val = f"{r.get('kills', 0)} kills"
            elif kind == "wanted":
                tag = " 🚨" if r.get("auto_wanted") else ""
                val = f"{r.get('crime_score', 0)} crimes{tag}"
            elif kind == "vehicles":
                val = f"{len(r.get('vehicles', []))} vehicles"
            else:
                val = fmt_cents(r.get("wallet_cents", 0) + r.get("bank_cents", 0))
            lines.append(f"{badges.get(idx, f'{idx}.')} {mention_html(uid_r, raw_name)} • {val}")
        footer = f"\n━━━━━━━━━━━━━━━\n📍 {stylize_ego('Your Rank')}: #{viewer_pos}" if viewer_pos else ""
        return header + "\n".join(lines) + footer, top_info

    async def _ranking_text(self, kind: str, viewer_id: int | None = None) -> str:
        txt, _ = await self._ranking_with_top(kind=kind, viewer_id=viewer_id)
        return txt

    def _help_text(self, cat: str) -> str:
        pages = {
            "chat": (
                f"♡ {title('help')} — Chat\n\n"
                "/start — Main menu\n"
                "/pfp / /profile — View your profile card & stats\n"
                "/settings — Language, style & voice replies\n"
                "/search <query> — Live web search with Olivia\n"
                "/roast — Playful roast (reply to a friend)\n"
                "/tod — Truth or Dare\n"
                "/repo — Bot repository\n\n"
                "Tip: Send any text, photo, video, voice note, or sticker — Olivia understands them all."
            ),
            "game": (
                f"🎮 {title('help')} — Economy & Games\n\n"
                "/game — Game Center (Start Cash: $500 Wallet)\n"
                "/bank — Open FREE Safe Bank (Free up to $5,000; $199/mo above)\n"
                "/daily, /work, /quiz — Earn Wallet cash\n"
                "/heist — Group team vault heist ($100 entry, 2–5 players)\n"
                "/wanted — Live Auto-Wanted target ($1,000–$5,000 prize)\n"
                "/bounty — Place 24h bounty (min $1,000 Wallet, auto-refund)\n"
                "/rob [amt] & /give — 9.8% tax (rob fails only on Shield)\n"
                "/kill — No cooldown ($100–$200 base, streak up to $350)\n"
                "/shop, /garage, /gift, /sell, /lottery, /leaderboard"
            ),
            "social": (
                f"💍 {title('help')} — Social & Fun\n\n"
                "/marry — Reply to propose (Accept / Reject)\n"
                "/divorce — End current marriage\n"
                "/hug — Reply to send a warm hug\n"
                "/kiss — Reply to send a sweet kiss\n"
                "/roast — Playful roast (reply to a friend)\n"
                "/tod — Truth or Dare"
            ),
            "mod": (
                f"🛡 {title('help')} — Group Mod & Utilities\n\n"
                "/ban / /unban — Ban or unban a user (reply or ID)\n"
                "/mute [min] / /unmute — Mute permanently (or for [min] minutes)\n"
                "/kick — Kick a user from the group\n"
                "/warn / /unwarn — 3 warnings = automatic 1h mute\n"
                "/pin / /unpin / /del — Pin, unpin, or delete messages\n"
                "/rules / /setrules — View or set group rules\n"
                "/id / /info — User/Chat IDs & user info\n\n"
                "Tip: Group Admins can also naturally reply and ask Olivia to ban or mute someone — she will confirm before acting."
            ),
        }
        return pages.get(cat, pages["chat"])

    async def _admin_text(self, tab: str) -> str:
        if tab == "providers":
            err_lines = [f"• {k}: {v}" for k, v in self.router.last_errors.items()]
            err_block = "\n\nRecent Errors:\n" + "\n".join(err_lines) if err_lines else "\n\nRecent Errors: None"
            return (
                f"🧩 {title('admin_panel')} — AI Providers\n\n"
                f"Gemini keys: {len(self.router.gemini_keys)} ({self.settings.gemini_model})\n"
                f"Groq keys: {len(self.router.groq_keys)} ({self.settings.groq_model})\n"
                f"OpenRouter: {'Set' if self.router.openrouter_api_key else 'NOT SET'}\n"
                f"ElevenLabs Voice: {'Set' if self.settings.elevenlabs_api_key else 'Edge-TTS Fallback'}"
                f"{err_block}"
            )
        if tab == "groups":
            cnt = await self.mongo.db.groups.count_documents({})
            return f"👥 {title('admin_panel')} — Groups\n\nTracked groups: {cnt}"
        if tab == "ecologs":
            logs = await self.mongo.db.game_ledger.find().sort("created_at", -1).limit(8).to_list(length=8)
            if not logs:
                return f"💰 {title('admin_panel')} — Economy Logs\n\nNo transactions yet."
            lines = [f"• {l['user_id']} | {l['kind']} | {fmt_cents(l['amount_cents'])}" for l in logs]
            return f"💰 {title('admin_panel')} — Economy Logs\n\n" + "\n".join(lines)
        users = await self.mongo.db.users.count_documents({})
        groups = await self.mongo.db.groups.count_documents({})
        mems = await self.mongo.db.memories.count_documents({})
        return (
            f"👑 {title('admin_panel')} — Overview\n\n"
            f"Users: {users}\n"
            f"Groups: {groups}\n"
            f"Stored Memories: {mems}\n"
            f"Maintenance: {'ON' if self.maintenance else 'OFF'}"
        )

    # ---------- Commands ----------

    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user:
            return
        user = update.effective_user
        is_new = (await self.mongo.db.users.find_one({"user_id": user.id})) is None
        await self._ensure_user(user)
        if is_new and self.tg_logger:
            asyncio.create_task(self.tg_logger.log_new_user(context.bot, user.id, user.first_name or "", user.username or ""))
        if context.args and str(context.args[0]).startswith("room_"):
            parts = str(context.args[0]).split("_")
            rcode = parts[1] if len(parts) >= 2 else "OLV-SOLO"
            gkey = parts[2].lower() if len(parts) >= 3 and parts[2].lower() in {"ludo", "uno", "carrom", "snakes", "mines", "crash", "g2048", "fasttap", "chess"} else "uno"
            base_url = (getattr(self.settings, "arcade_webapp_url", "") or "https://mrnobi-coder.github.io/OLIVIAA/").rstrip("/")
            room_url = f"{base_url}/?game={gkey}&room={rcode}"
            bot_uname = (self.bot_username or getattr(self.settings, "telegram_bot_username", "") or "Iam_oliviabot").lstrip("@")
            app_name = (os.getenv("ARCADE_MINIAPP_NAME") or "arena").strip().strip("/") or "arena"
            direct_url = f"https://t.me/{bot_uname}/{app_name}?startapp={gkey}_{rcode}"
            from adapters.telegram.ui.keyboards import _btn
            from telegram import WebAppInfo as _WAI
            is_priv = bool(update.effective_chat and update.effective_chat.type == "private")
            btn = _btn(f"🚀 Join {gkey.upper()} Room ({rcode})", web_app=_WAI(url=room_url), style="success") if is_priv else _btn(f"🚀 Join {gkey.upper()} Room ({rcode})", url=direct_url, style="success")
            await update.message.reply_text(
                f"🌌 <b>OLIVIA ARENA — ROOM INVITE</b>\n━━━━━━━━━━━━━━━━━━\n• <b>Game:</b> {gkey.upper()}\n• <b>Room Code:</b> <code>{rcode}</code>\n\n<i>Tap below to jump straight into the room &amp; sync your wallet rewards!</i>",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup([[btn]]),
            )
            return
        kb = main_menu_kb(user.id, bot_username=self.bot_username)
        await self._send_with_slot_media(
            update.message,
            slot="start_media",
            text=await self._home_text(user),
            reply_markup=kb,
            fallback_url=self.settings.welcome_media_url,
            effect_id=EFFECT_CONFETTI,
        )

    async def cmd_owner(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user:
            return
        uid = update.effective_user.id
        if not self._is_owner(uid):
            return  # Owner panel is strictly hidden from non-owners
            return
        self._pending_media_slot.pop(uid, None)
        self._pending_pack_add.discard(uid)
        self._pending_logger_id.discard(uid)
        g_voice = await self.mongo.get_feature_flag("global_voice_enabled", default=False)
        await update.message.reply_text(
            await self._owner_text("home"),
            reply_markup=owner_kb(uid, maintenance=self.maintenance, global_voice=g_voice),
        )

    async def cmd_setmedia(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        if not msg or not update.effective_user or not self._is_owner(update.effective_user.id):
            return
        if not context.args or context.args[0] not in MEDIA_SLOTS:
            await msg.reply_text(
                f"Usage: `/setmedia <slot>` (reply to a photo/GIF/video or pass an image URL)\nValid slots: {', '.join(MEDIA_SLOTS)}"
            )
            return
        slot = context.args[0]
        reply = msg.reply_to_message
        if reply and reply.photo:
            await self.mongo.set_media_slot(slot, reply.photo[-1].file_id, "photo")
            self._sync_logger_media(slot, reply.photo[-1].file_id, "photo")
            await msg.reply_text(f"✅ `{slot}` banner photo updated live.")
            return
        if reply and reply.animation:
            await self.mongo.set_media_slot(slot, reply.animation.file_id, "animation")
            self._sync_logger_media(slot, reply.animation.file_id, "animation")
            await msg.reply_text(f"✅ `{slot}` banner GIF updated live.")
            return
        if reply and reply.video:
            await self.mongo.set_media_slot(slot, reply.video.file_id, "video")
            self._sync_logger_media(slot, reply.video.file_id, "video")
            await msg.reply_text(f"✅ `{slot}` banner video updated live.")
            return
        if len(context.args) >= 2 and context.args[1].startswith(("http://", "https://")):
            url = context.args[1].strip()
            mtype = "animation" if url.lower().endswith(".gif") else "photo"
            await self.mongo.set_media_slot(slot, url, mtype)
            self._sync_logger_media(slot, url, mtype)
            await msg.reply_text(f"✅ `{slot}` banner URL updated live.")
            return
        self._pending_media_slot[update.effective_user.id] = slot
        await msg.reply_text(f"Send any Photo, GIF, Video, or Image URL now to save it to `{slot}`.")

    async def cmd_resetmedia(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        if not msg or not update.effective_user or not self._is_owner(update.effective_user.id):
            return
        if not context.args or context.args[0] not in MEDIA_SLOTS:
            await msg.reply_text(f"Usage: `/resetmedia <slot>`\nValid slots: {', '.join(MEDIA_SLOTS)}")
            return
        await self.mongo.reset_media_slot(context.args[0])
        await msg.reply_text(f"🗑 `{context.args[0]}` has been reset to default.")

    async def _send_pfp_card(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        caller = update.effective_user
        if not msg or not caller:
            return
        target = (
            msg.reply_to_message.from_user
            if (msg.reply_to_message and msg.reply_to_message.from_user and not msg.reply_to_message.from_user.is_bot)
            else caller
        )
        is_private = bool(msg.chat and msg.chat.type == "private")
        try:
            await context.bot.send_chat_action(chat_id=msg.chat_id, action=ChatAction.UPLOAD_PHOTO)
        except Exception:
            pass
        acc = await self.game.get_or_create_account(target.id, target.first_name or "")
        fx = EFFECT_FIRE if acc.get("auto_wanted") else EFFECT_CONFETTI
        caption = await self._profile_text(target)
        kb = profile_kb(caller.id) if target.id == caller.id else None
        try:
            photos = await context.bot.get_user_profile_photos(target.id, limit=1)
            if photos and photos.photos and photos.photos[0]:
                await msg.reply_photo(
                    photo=photos.photos[0][-1].file_id,
                    caption=caption,
                    reply_markup=kb,
                    **effect_kwargs(fx, is_private),
                )
                return
        except Exception as exc:
            logger.debug("PFP fetch failed for %s: %s", target.id, exc)
        await self._send_with_slot_media(msg, slot="profile_media", text=caption, reply_markup=kb, effect_id=fx)

    async def cmd_profile(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self._send_pfp_card(update, context)

    async def cmd_pfp(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self._send_pfp_card(update, context)

    async def cmd_settings(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not self._is_owner(update.effective_user.id):
            return
        doc = await self._ensure_user(update.effective_user)
        await update.message.reply_text(
            f"⚙ {title('settings')}\n\nManage your preferences below:",
            reply_markup=settings_kb(update.effective_user.id, doc),
        )

    async def cmd_memory(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not self._is_owner(update.effective_user.id):
            return
        is_group = update.effective_chat.type in ("group", "supergroup")
        text = await self._memory_text(update.effective_user.id, update.effective_chat.id, is_group)
        await update.message.reply_text(text, reply_markup=memory_kb(update.effective_user.id))

    async def cmd_remember(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not update.effective_chat or not self._is_owner(update.effective_user.id):
            return
        fact = " ".join(context.args).strip()
        if len(fact) < 3:
            await update.message.reply_text("Usage: `/remember My birthday is 15 March`")
            return
        is_group = update.effective_chat.type in ("group", "supergroup")
        now = datetime.now(timezone.utc)
        await self.mongo.db.memories.insert_one({
            "user_id": update.effective_user.id,
            "scope": "group" if is_group else "private",
            "chat_id": update.effective_chat.id,
            "visibility": "group_safe" if is_group else "private_only",
            "category": "profile",
            "content": fact[:220],
            "importance": 0.9,
            "created_at": now,
            "updated_at": now,
            "expires_at": None,
        })
        bday = extract_birthday_from_text(fact)
        if bday:
            await self.mongo.db.users.update_one(
                {"user_id": update.effective_user.id},
                {"$set": {"birthday_day": bday[0], "birthday_month": bday[1]}},
            )
        await update.message.reply_text(f"🧠 Yaad rakh liya: {fact[:220]}")

    async def cmd_search(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user:
            return
        query_text = " ".join(context.args).strip()
        if not query_text:
            await update.message.reply_text("Usage: `/search Patna weather today`")
            return
        await self._respond_conversational(update, context, query_text, force_search=True)

    async def cmd_forget(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not self._is_owner(update.effective_user.id):
            return
        await update.message.reply_text(
            "Pakka saari saved memory is scope se delete kar du?",
            reply_markup=confirm_kb(update.effective_user.id, "mem_del_yes", "home"),
        )

    async def cmd_game(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user:
            return
        await self._send_with_slot_media(
            update.message,
            slot="game_media",
            text=await self._game_prof_text(update.effective_user),
            reply_markup=game_center_kb(update.effective_user.id),
        )

    async def cmd_daily(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user:
            return
        ok, msg = await self.game.claim_daily(update.effective_user.id, update.effective_user.first_name or "")
        is_private = update.effective_chat.type == "private" if update.effective_chat else False
        await update.message.reply_text(f"🎁 {msg}", **(effect_kwargs(EFFECT_THUMBS_UP, is_private) if ok else {}))

    async def cmd_work(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user:
            return
        ok, msg = await self.game.do_work(update.effective_user.id, update.effective_user.first_name or "")
        is_private = update.effective_chat.type == "private" if update.effective_chat else False
        await update.message.reply_text(f"💼 {msg}", **(effect_kwargs(EFFECT_THUMBS_UP, is_private) if ok else {}))

    async def cmd_quiz(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user:
            return
        q = pick_random_question(update.effective_chat.id if update.effective_chat else 0)
        caption = f"🎌 {stylize_ego('Anime Quiz')} — {q.anime}\n\n{q.question}\n\n💰 {stylize_ego('Reward')}: {fmt_cents(QUIZ_REWARD_CENTS)}"
        kb = quiz_kb(update.effective_user.id, q.idx, q.options)
        img_bytes = await fetch_quiz_image_bytes(q)
        if img_bytes:
            try:
                buf = io.BytesIO(img_bytes)
                buf.name = "anime_quiz.jpg"
                await update.message.reply_photo(photo=buf, caption=caption, reply_markup=kb)
                return
            except Exception as exc:
                logger.debug("Quiz BytesIO photo failed (%s), trying URL fallback.", exc)
        img_url = await fetch_quiz_image_url(q)
        if img_url:
            try:
                await update.message.reply_photo(photo=img_url, caption=caption, reply_markup=kb)
                return
            except Exception:
                pass
        await update.message.reply_text(caption, reply_markup=kb)

    async def cmd_bank(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user:
            return
        uid = update.effective_user.id
        acc = await self.game.get_or_create_account(uid, update.effective_user.first_name or "")
        if not acc.get("bank_opened"):
            await update.message.reply_text(FUNNY_BANK_TERMS, reply_markup=bank_open_kb(uid), parse_mode=ParseMode.HTML, disable_web_page_preview=True)
            return
        await update.message.reply_text(
            await self._bank_text(update.effective_user),
            reply_markup=bank_kb(uid),
        )

    async def cmd_shop(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user:
            return
        items = await self.game.list_catalog("protection")
        await update.message.reply_text(
            f"🛒 {title('shop')} — 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪\n\nSelect a category or item:",
            reply_markup=shop_kb(update.effective_user.id, "protection", items),
        )

    async def cmd_ranking(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user:
            return
        uid = update.effective_user.id
        txt, top_info = await self._ranking_with_top("wealth", viewer_id=uid)
        kb = ranking_kb(uid)
        is_private = bool(update.effective_chat and update.effective_chat.type == "private")
        if top_info:
            card_bytes = await render_leaderboard_card(context.bot, self.mongo, top_info[0], top_info[1])
            if card_bytes:
                try:
                    buf = io.BytesIO(card_bytes)
                    buf.name = "leaderboard.jpg"
                    await update.message.reply_photo(
                        photo=buf,
                        caption=txt,
                        parse_mode=ParseMode.HTML,
                        reply_markup=kb,
                        **effect_kwargs(EFFECT_CONFETTI, is_private),
                    )
                    return
                except Exception as exc:
                    logger.warning("Leaderboard composite photo failed (%s), falling back.", exc)
        await self._send_with_slot_media(
            update.message,
            slot="leaderboard_media",
            text=txt,
            reply_markup=kb,
            effect_id=EFFECT_CONFETTI,
            parse_mode=ParseMode.HTML,
        )

    async def cmd_leaderboard(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self.cmd_ranking(update, context)

    async def cmd_repo(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message:
            return
        roasts = (
            "abee main tujhe bot dikhti hoon kya jo repo mang raha hai 😭😂",
            "repo chahiye? pehle khud ka dimaag GitHub pe push kar jaake 😭😂",
            "oye hello, insaan hoon main koi open-source project nahi jo repo mang raha hai 🌚😂",
            "haan haan bas repo hi bacha tha mangne ko, aur kuch chahiye sir? 😭😂",
            "tujhe kya lagta hai main code se chalti hoon? chal hatt 🌚",
            "repo mang raha hai jaise khud bahut bada developer ho 😭😂",
        )
        await update.message.reply_text(random.choice(roasts))

    async def cmd_heist(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        chat = update.effective_chat
        user = update.effective_user
        if not msg or not chat or not user:
            return
        if chat.type not in ("group", "supergroup"):
            await msg.reply_text("🏦 Team Vault Heists can only be started inside a group chat with friends!")
            return
        if not await self.mongo.get_feature_flag("global_game_enabled", default=True):
            await msg.reply_text("⏸ Game features are currently paused by the administrator.")
            return
        uid = user.id
        name = user.first_name or "Leader"
        acc = await self.game.get_or_create_account(uid, name)
        if acc.get("wallet_cents", 0) < HEIST_ENTRY_CENTS:
            await msg.reply_text(
                f"💸 Insufficient Wallet balance! You need {fmt_cents(HEIST_ENTRY_CENTS)} in your Wallet to start a heist."
            )
            return
        ok, info, heist = self.heist.start_heist(chat.id, uid, name)
        if not ok or not heist:
            await msg.reply_text(f"🚨 {info}")
            return
        # Deduct $100 entry fee from creator's Wallet
        await self.mongo.db.game_accounts.update_one(
            {"user_id": uid},
            {"$inc": {"wallet_cents": -HEIST_ENTRY_CENTS}},
        )
        lobby_text = (
            "🏦 <b>𝐓ᴇᴀᴍ 𝐕ᴀᴜʟᴛ 𝐇ᴇɪsᴛ — 𝐑ᴇᴄʀᴜɪᴛɪɴɢ!</b>\n\n"
            f"Leader: {mention_html(uid, name)}\n"
            f"Entry Fee: <b>{fmt_cents(HEIST_ENTRY_CENTS)}</b> (Wallet)\n"
            f"Crew: <b>1/{HEIST_MAX_PLAYERS}</b> (Min 2 players required)\n"
            f"Time Left: <b>{HEIST_LOBBY_SECONDS}s</b>\n\n"
            "Tap below to join the crew and split the vault loot!"
        )
        sent = await self._send_heist_message(msg, lobby_text, reply_markup=heist_join_kb(chat.id, can_launch=False))
        if sent:
            heist.message_id = sent.message_id
        # Keep a strong reference so Python GC never drops the timer task mid-sleep!
        old_task = self._heist_tasks.pop(chat.id, None)
        if old_task and not old_task.done():
            old_task.cancel()
        task = asyncio.create_task(self._resolve_heist_later(context, chat.id, heist.message_id))
        self._heist_tasks[chat.id] = task
        task.add_done_callback(lambda t, cid=chat.id: self._heist_tasks.pop(cid, None) if self._heist_tasks.get(cid) is t else None)

    async def _send_heist_message(self, target_or_bot, html_text: str, reply_markup=None, chat_id: int | None = None):
        """Send Heist lobby or result with Owner-configured `heist_media` pic if set, else clean HTML text."""
        media = await self.mongo.get_media_slot("heist_media")
        fid = (media or {}).get("file_id") or ""
        mtype = (media or {}).get("media_type") or "photo"
        if fid:
            try:
                if chat_id is not None:
                    if mtype == "animation":
                        return await target_or_bot.send_animation(chat_id=chat_id, animation=fid, caption=html_text, parse_mode=ParseMode.HTML, reply_markup=reply_markup)
                    if mtype == "video":
                        return await target_or_bot.send_video(chat_id=chat_id, video=fid, caption=html_text, parse_mode=ParseMode.HTML, reply_markup=reply_markup)
                    return await target_or_bot.send_photo(chat_id=chat_id, photo=fid, caption=html_text, parse_mode=ParseMode.HTML, reply_markup=reply_markup)
                else:
                    if mtype == "animation":
                        return await target_or_bot.reply_animation(animation=fid, caption=html_text, parse_mode=ParseMode.HTML, reply_markup=reply_markup)
                    if mtype == "video":
                        return await target_or_bot.reply_video(video=fid, caption=html_text, parse_mode=ParseMode.HTML, reply_markup=reply_markup)
                    return await target_or_bot.reply_photo(photo=fid, caption=html_text, parse_mode=ParseMode.HTML, reply_markup=reply_markup)
            except Exception as exc:
                logger.warning("Heist media send failed (%s), falling back to text.", exc)
        if chat_id is not None:
            return await target_or_bot.send_message(chat_id=chat_id, text=html_text, parse_mode=ParseMode.HTML, reply_markup=reply_markup)
        return await target_or_bot.reply_text(html_text, parse_mode=ParseMode.HTML, reply_markup=reply_markup)

    async def _finish_heist_now(self, context: ContextTypes.DEFAULT_TYPE, chat_id: int, lobby_msg_id: int | None = None) -> None:
        res = self.heist.finalize_heist(chat_id)
        if not res:
            return
        # Remove Join buttons from the old lobby message cleanly
        if lobby_msg_id:
            try:
                await context.bot.edit_message_reply_markup(chat_id=chat_id, message_id=lobby_msg_id, reply_markup=None)
            except Exception:
                pass
        players: dict[int, str] = res["players"]
        tags = ", ".join(mention_html(pid, pname) for pid, pname in players.items())
        status = res["status"]
        if status == "cancelled":
            refund = res["refund_cents"]
            for pid in players:
                await self.mongo.db.game_accounts.update_one(
                    {"user_id": pid},
                    {"$inc": {"wallet_cents": refund}},
                )
            text = (
                "🏦 <b>𝐇ᴇɪsᴛ 𝐂ᴀɴᴄᴇʟʟᴇᴅ</b>\n\n"
                f"Not enough crew members joined ({tags}).\n"
                f"Your {fmt_cents(refund)} entry fee has been refunded to your Wallet."
            )
        elif status == "success":
            per_player = res["per_player_cents"]
            total_loot = res["total_loot_cents"]
            for pid in players:
                await self.mongo.db.game_accounts.update_one(
                    {"user_id": pid},
                    {"$inc": {"wallet_cents": per_player}},
                )
            text = (
                "🏦 <b>𝐇ᴇɪsᴛ 𝐒ᴜᴄᴄᴇssғᴜʟ!</b> 💰\n\n"
                f"Crew ({len(players)}): {tags}\n"
                f"Total Vault Loot: <b>{fmt_cents(total_loot)}</b>\n"
                f"Each Member Earned: <b>+{fmt_cents(per_player)}</b> (credited to Wallet)"
            )
        else:
            text = (
                "🚨 <b>𝐇ᴇɪsᴛ 𝐁ᴜsᴛᴇᴅ ʙʏ 𝐏ᴏʟɪᴄᴇ!</b>\n\n"
                f"Crew ({len(players)}): {tags}\n"
                f"The vault alarm triggered — everyone lost their {fmt_cents(res['lost_cents'])} entry fee. Better luck next time!"
            )
        try:
            await self._send_heist_message(context.bot, text, chat_id=chat_id)
            if self.tg_logger:
                asyncio.ensure_future(self.tg_logger.log_heist(context.bot, chat_id, status, f"Crew: {len(players)} player(s)"))
        except Exception as exc:
            logger.warning("Failed to send heist result in chat=%s: %s", chat_id, exc)

    async def _resolve_heist_later(self, context: ContextTypes.DEFAULT_TYPE, chat_id: int, lobby_msg_id: int | None = None) -> None:
        try:
            await asyncio.sleep(HEIST_LOBBY_SECONDS)
            await self._finish_heist_now(context, chat_id, lobby_msg_id=lobby_msg_id)
        except asyncio.CancelledError:
            return
        except Exception as exc:
            logger.warning("Heist timer error in chat=%s: %s", chat_id, exc)

    async def cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not update.effective_chat:
            return
        is_group = update.effective_chat.type in ("group", "supergroup")
        quiz_on = True
        if is_group:
            grp = await self._ensure_group(update.effective_chat)
            quiz_on = bool(grp.get("auto_quiz_enabled", True))
        await self._send_with_slot_media(
            update.message,
            slot="help_media",
            text=self._help_text("chat"),
            reply_markup=help_kb(update.effective_user.id, is_group=is_group, auto_quiz_on=quiz_on),
        )

    async def cmd_about(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message:
            return
        await update.message.reply_text(
            f"♡ {title('about')}\n\n"
            "Olivia — 21, from Patna, currently studying LLB (2nd Year) in Nalanda.\n"
            "Original digital personality by 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪.\n"
            '🏠 <a href="https://t.me/OLIVIAxHOME">𝐎ʟɪᴠɪᴀ 𝐇ᴏᴍᴇ</a>  •  <a href="https://t.me/EGOxCORE">👑 𝐅ᴏᴜɴᴅᴇʀ</a>',
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )

    async def cmd_privacy(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message:
            return
        await update.message.reply_text(
            f"🔒 {title('privacy')}\n\n"
            "Private DM chats and Group chats are strictly isolated. Private memories are never shared in groups.\n"
            "View with `/memory` or clear anytime with `/forget`."
        )

    async def cmd_admin(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user:
            return
        uid = update.effective_user.id
        if not await self._is_admin(uid):
            await update.message.reply_text("Access restricted to authorized Owner/Admins only.")
            return
        await update.message.reply_text(
            await self._admin_text("overview"),
            reply_markup=admin_kb(uid, is_owner=self._is_owner(uid), maintenance=self.maintenance),
        )

    async def cmd_testai(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not await self._is_admin(update.effective_user.id):
            return
        wait_msg = await update.message.reply_text("🧪 AI providers test kar rahi hoon...")
        results = await self.router.test_providers()
        lines = [f"• {k}: {v}" for k, v in results.items()]
        await wait_msg.edit_text("🧪 AI Provider Live Check\n\n" + "\n".join(lines))

    # ---------- Callbacks (strict ownership check) ----------

    async def handle_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        if not query or not query.from_user:
            return
        payload = parse_cb(query.data)
        if not payload:
            await query.answer("Expired button.", show_alert=True)
            return

        uid = query.from_user.id
        if not is_authorized_cb(payload, uid):
            await query.answer("This button is locked to the user who opened this menu.", show_alert=True)
            return

        act, arg = payload.action, payload.arg
        if act not in ("quiz_gans", "help_quiz_tog"):
            await query.answer()
        is_group = bool(query.message and query.message.chat.type in ("group", "supergroup"))
        chat_id = query.message.chat.id if query.message else uid

        if act == "grp_game":
            await query.message.reply_text("Use /game, /daily, /bank, /wanted, /bal, or /quiz to play!")
            return
        if act == "grp_help":
            await query.message.reply_text(self._help_text("chat"))
            return
        if act == "home":
            self._pending_media_slot.pop(uid, None)
            self._pending_pack_add.discard(uid)
            self._pending_logger_id.discard(uid)
            await _safe_edit(
                query,
                await self._home_text(query.from_user),
                reply_markup=main_menu_kb(uid, bot_username=self.bot_username),
            )
        elif act == "chat":
            await _safe_edit(query, "Just send a message, photo, video, sticker, or voice note to chat with Olivia. ♡")
        elif act == "about":
            await _safe_edit(
                query,
                f'♡ {title("about")}\n\nOlivia — 21, Patna/Nalanda, LLB 2nd Year.\nOriginal digital personality by 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪.\n🏠 <a href="https://t.me/OLIVIAxHOME">𝐎ʟɪᴠɪᴀ 𝐇ᴏᴍᴇ</a>  •  <a href="https://t.me/EGOxCORE">👑 𝐅ᴏᴜɴᴅᴇʀ</a>',
                reply_markup=main_menu_kb(uid, bot_username=self.bot_username),
                parse_mode=ParseMode.HTML,
            )
        elif act == "privacy":
            await _safe_edit(
                query,
                f"🔒 {title('privacy')}\n\nPrivate memories are strictly isolated and never shared across groups or other users.",
                reply_markup=settings_kb(uid, await self._ensure_user(query.from_user)),
            )
        elif act == "profile":
            await _safe_edit(query, await self._profile_text(query.from_user), reply_markup=profile_kb(uid))
        elif act == "settings":
            if not self._is_owner(uid):
                return
            doc = await self._ensure_user(query.from_user)
            await _safe_edit(query, f"⚙ {title('settings')}", reply_markup=settings_kb(uid, doc))
        elif act == "set_lang":
            if not self._is_owner(uid):
                return
            doc = await self._ensure_user(query.from_user)
            cur = doc.get("language", "hinglish")
            nxt = LANG_CYCLE[(LANG_CYCLE.index(cur) + 1) % len(LANG_CYCLE)] if cur in LANG_CYCLE else "hinglish"
            await self.mongo.db.users.update_one({"user_id": uid}, {"$set": {"language": nxt}})
            doc["language"] = nxt
            await _safe_edit(query, f"⚙ {title('settings')} — Language: {nxt.title()}", reply_markup=settings_kb(uid, doc))
        elif act == "set_style":
            if not self._is_owner(uid):
                return
            doc = await self._ensure_user(query.from_user)
            cur = doc.get("response_style", "natural")
            nxt = STYLE_CYCLE[(STYLE_CYCLE.index(cur) + 1) % len(STYLE_CYCLE)] if cur in STYLE_CYCLE else "natural"
            await self.mongo.db.users.update_one({"user_id": uid}, {"$set": {"response_style": nxt}})
            doc["response_style"] = nxt
            await _safe_edit(query, f"⚙ {title('settings')} — Style: {nxt.title()}", reply_markup=settings_kb(uid, doc))
        elif act == "tog_voice":
            if not self._is_owner(uid):
                return
            doc = await self._ensure_user(query.from_user)
            new_val = not doc.get("voice_replies", False)
            await self.mongo.db.users.update_one({"user_id": uid}, {"$set": {"voice_replies": new_val}})
            doc["voice_replies"] = new_val
            await _safe_edit(query, f"⚙ {title('settings')} — Voice Replies: {'ON' if new_val else 'OFF'}", reply_markup=settings_kb(uid, doc))
        elif act == "tog_pro":
            if not self._is_owner(uid):
                return
            doc = await self._ensure_user(query.from_user)
            new_opt_out = not doc.get("proactive_opt_out", False)
            await self.mongo.db.users.update_one({"user_id": uid}, {"$set": {"proactive_opt_out": new_opt_out}})
            doc["proactive_opt_out"] = new_opt_out
            await _safe_edit(query, f"⚙ {title('settings')}", reply_markup=settings_kb(uid, doc))
        elif act == "tog_fol":
            if not self._is_owner(uid):
                return
            doc = await self._ensure_user(query.from_user)
            new_val = not doc.get("followup_enabled", True)
            await self.mongo.db.users.update_one({"user_id": uid}, {"$set": {"followup_enabled": new_val}})
            doc["followup_enabled"] = new_val
            await _safe_edit(query, f"⚙ {title('settings')}", reply_markup=settings_kb(uid, doc))
        elif act == "mem":
            if not self._is_owner(uid):
                return
            await _safe_edit(
                query,
                await self._memory_text(uid, chat_id, is_group, arg or "all"),
                reply_markup=memory_kb(uid),
            )
        elif act == "mem_del_ask":
            if not self._is_owner(uid):
                return
            await _safe_edit(
                query,
                "Are you sure you want to delete all saved memories?",
                reply_markup=confirm_kb(uid, "mem_del_yes", "mem"),
            )
        elif act == "mem_del_yes":
            if not self._is_owner(uid):
                return
            q = build_memory_query(uid, chat_id, is_group)
            res = await self.mongo.db.memories.delete_many(q)
            await _safe_edit(
                query,
                f"Done — deleted {res.deleted_count} saved memory item(s).",
                reply_markup=memory_kb(uid),
            )
        elif act == "heist_join":
            target_chat_id = int(arg) if arg.lstrip("-").isdigit() else chat_id
            heist = self.heist.get_active(target_chat_id)
            if not heist:
                await query.answer("This heist lobby has already ended.", show_alert=True)
                return
            if uid in heist.players:
                await query.answer("You are already in the heist crew!", show_alert=True)
                return
            if len(heist.players) >= HEIST_MAX_PLAYERS:
                await query.answer("This heist crew is already full!", show_alert=True)
                return
            acc = await self.game.get_or_create_account(uid, query.from_user.first_name or "")
            if acc.get("wallet_cents", 0) < HEIST_ENTRY_CENTS:
                await query.answer(f"You need {fmt_cents(HEIST_ENTRY_CENTS)} in your Wallet to join!", show_alert=True)
                return
            ok_j, msg_j, heist = self.heist.add_player(target_chat_id, uid, query.from_user.first_name or "Player")
            if not ok_j or not heist:
                await query.answer(msg_j, show_alert=True)
                return
            await self.mongo.db.game_accounts.update_one(
                {"user_id": uid},
                {"$inc": {"wallet_cents": -HEIST_ENTRY_CENTS}},
            )
            await query.answer(f"Joined heist crew! ({fmt_cents(HEIST_ENTRY_CENTS)} deducted)", show_alert=False)
            tags = ", ".join(mention_html(pid, pname) for pid, pname in heist.players.items())
            crew_len = len(heist.players)
            await _safe_edit(
                query,
                "🏦 <b>𝐓ᴇᴀᴍ 𝐕ᴀᴜʟᴛ 𝐇ᴇɪsᴛ — 𝐑ᴇᴄʀᴜɪᴛɪɴɢ!</b>\n\n"
                f"Crew ({crew_len}/{HEIST_MAX_PLAYERS}): {tags}\n"
                f"Entry Fee: <b>{fmt_cents(HEIST_ENTRY_CENTS)}</b> (Wallet)\n\n"
                + ("🚀 Crew is FULL! Launching heist now..." if crew_len >= HEIST_MAX_PLAYERS else "Tap below to join — or Leader can tap Start Now!"),
                reply_markup=None if crew_len >= HEIST_MAX_PLAYERS else heist_join_kb(target_chat_id, can_launch=(crew_len >= 2)),
                parse_mode=ParseMode.HTML,
            )
            if crew_len >= HEIST_MAX_PLAYERS:
                t_old = self._heist_tasks.pop(target_chat_id, None)
                if t_old and not t_old.done():
                    t_old.cancel()
                await self._finish_heist_now(context, target_chat_id, lobby_msg_id=heist.message_id)
        elif act == "heist_go":
            target_chat_id = int(arg) if arg.lstrip("-").isdigit() else chat_id
            heist = self.heist.get_active(target_chat_id)
            if not heist:
                await query.answer("This heist lobby has already ended.", show_alert=True)
                return
            if uid != heist.creator_id and not self._is_owner(uid):
                await query.answer("Only the Heist Leader can launch early!", show_alert=True)
                return
            if len(heist.players) < 2:
                await query.answer("Need at least 2 players to launch the heist!", show_alert=True)
                return
            await query.answer("🚀 Launching the vault heist!", show_alert=False)
            t_old = self._heist_tasks.pop(target_chat_id, None)
            if t_old and not t_old.done():
                t_old.cancel()
            await self._finish_heist_now(context, target_chat_id, lobby_msg_id=heist.message_id)
        elif act in ("game", "game_prof"):
            await _safe_edit(query, await self._game_prof_text(query.from_user), reply_markup=game_center_kb(uid))
        elif act == "g_daily":
            _, msg = await self.game.claim_daily(uid, query.from_user.first_name or "")
            await _safe_edit(query, f"🎁 {msg}\n\n" + await self._game_prof_text(query.from_user), reply_markup=game_center_kb(uid))
        elif act == "g_work":
            _, msg = await self.game.do_work(uid, query.from_user.first_name or "")
            await _safe_edit(query, f"💼 {msg}\n\n" + await self._game_prof_text(query.from_user), reply_markup=game_center_kb(uid))
        elif act == "quiz_new":
            q = pick_random_question(chat_id)
            caption = f"🎌 {stylize_ego('Anime Quiz')} — {q.anime}\n\n{q.question}\n\n💰 {stylize_ego('Reward')}: {fmt_cents(QUIZ_REWARD_CENTS)}"
            kb = quiz_kb(uid, q.idx, q.options)
            if query.message:
                img_bytes = await fetch_quiz_image_bytes(q)
                if img_bytes:
                    try:
                        buf = io.BytesIO(img_bytes)
                        buf.name = "anime_quiz.jpg"
                        await query.message.reply_photo(photo=buf, caption=caption, reply_markup=kb)
                        return
                    except Exception:
                        pass
                img_url = await fetch_quiz_image_url(q)
                if img_url:
                    try:
                        await query.message.reply_photo(photo=img_url, caption=caption, reply_markup=kb)
                        return
                    except Exception:
                        pass
            await _safe_edit(query, caption, reply_markup=kb)
        elif act == "quiz_ans":
            parts = arg.split("_")
            if len(parts) != 2 or not (parts[0].isdigit() and parts[1].isdigit()):
                return
            q = get_question(int(parts[0]))
            choice = int(parts[1])
            if not q:
                return
            if query.message:
                att_key = (chat_id, query.message.message_id)
                tried = self._quiz_attempted_users.setdefault(att_key, set())
                if uid in tried:
                    await query.answer("You have already used your 1 chance for this quiz.", show_alert=True)
                    return
                tried.add(uid)
            reward_key = (uid, q.idx)
            if choice == q.correct:
                already_claimed = reward_key in self._quiz_rewarded_keys or bool(
                    await self.mongo.db.quiz_claims.find_one({"user_id": uid, "q_idx": q.idx})
                )
                if already_claimed:
                    res_txt = (
                        f"✅ {stylize_ego('Correct Answer')}: {q.options[q.correct]}\n"
                        f"⚠️ {stylize_ego('Reward Already Claimed')} — you cannot claim this same quiz reward again."
                    )
                else:
                    self._quiz_rewarded_keys.add(reward_key)
                    await self.mongo.db.quiz_claims.update_one(
                        {"user_id": uid, "q_idx": q.idx},
                        {"$set": {"claimed_at": datetime.now(timezone.utc), "chat_id": chat_id}},
                        upsert=True,
                    )
                    await self.game.reward_quiz(uid, QUIZ_REWARD_CENTS, query.from_user.first_name or "")
                    res_txt = (
                        f"🎉 {stylize_ego('Correct Answer')}: {q.options[q.correct]}\n"
                        f"💰 +{fmt_cents(QUIZ_REWARD_CENTS)} added to your Wallet!"
                    )
                    if query.message and not is_group:
                        try:
                            await query.message.reply_text(res_txt, **effect_kwargs(EFFECT_CONFETTI, True))
                        except Exception:
                            pass
            else:
                res_txt = f"❌ {stylize_ego('Wrong Answer')}\n✅ {stylize_ego('Correct Answer')}: {q.options[q.correct]}"
            await _safe_edit(query, res_txt, reply_markup=game_center_kb(uid))
        elif act == "quiz_gans":
            parts = arg.split("_")
            if len(parts) != 2 or not (parts[0].isdigit() and parts[1].isdigit()) or not query.message:
                await query.answer()
                return
            q_key = (chat_id, query.message.message_id)
            if q_key in self._claimed_group_quizzes:
                await query.answer("This quiz has already been claimed.", show_alert=True)
                return
            tried = self._quiz_attempted_users.setdefault(q_key, set())
            if uid in tried:
                await query.answer("You only get 1 chance per quiz!", show_alert=True)
                return
            tried.add(uid)
            if len(self._quiz_attempted_users) > 500:
                self._quiz_attempted_users.clear()
            q = get_question(int(parts[0]))
            choice = int(parts[1])
            if not q:
                await query.answer()
                return
            if choice == q.correct:
                reward_key = (uid, q.idx)
                already_claimed = reward_key in self._quiz_rewarded_keys or bool(
                    await self.mongo.db.quiz_claims.find_one({"user_id": uid, "q_idx": q.idx})
                )
                if already_claimed:
                    await query.answer(
                        "Correct, but you already claimed this exact quiz reward in another chat!",
                        show_alert=True,
                    )
                    return
                self._claimed_group_quizzes.add(q_key)
                self._quiz_rewarded_keys.add(reward_key)
                if len(self._claimed_group_quizzes) > 500:
                    self._claimed_group_quizzes.clear()
                await self.mongo.db.quiz_claims.update_one(
                    {"user_id": uid, "q_idx": q.idx},
                    {"$set": {"claimed_at": datetime.now(timezone.utc), "chat_id": chat_id}},
                    upsert=True,
                )
                winner = query.from_user.first_name or f"User {uid}"
                await self.game.reward_quiz(uid, QUIZ_REWARD_CENTS, winner)
                await query.answer(f"🎉 Correct! +{fmt_cents(QUIZ_REWARD_CENTS)} added!", show_alert=False)
                await _safe_edit(
                    query,
                    f"🎌 {stylize_ego('Auto Anime Quiz')} — {q.anime}\n\n"
                    f"🏆 {stylize_ego('Winner')}: {winner}\n"
                    f"✅ {stylize_ego('Answer')}: {q.options[q.correct]}\n"
                    f"💰 {stylize_ego('Reward')}: +{fmt_cents(QUIZ_REWARD_CENTS)} added to Wallet!",
                )
            else:
                await query.answer("❌ Wrong answer! Your 1 chance is used.", show_alert=False)
        elif act == "bank":
            acc = await self.game.get_or_create_account(uid, query.from_user.first_name or "")
            if not acc.get("bank_opened"):
                await _safe_edit(query, FUNNY_BANK_TERMS, reply_markup=bank_open_kb(uid), parse_mode=ParseMode.HTML)
            else:
                await _safe_edit(query, await self._bank_text(query.from_user), reply_markup=bank_kb(uid))
        elif act == "bank_open_yes":
            ok, msg = await self.game.open_bank_account(uid, query.from_user.first_name or "")
            if ok and query.message and not is_group:
                try:
                    await query.message.reply_text(msg, **effect_kwargs(EFFECT_CONFETTI, True))
                except Exception:
                    pass
            await _safe_edit(query, f"{msg}\n\n" + await self._bank_text(query.from_user), reply_markup=bank_kb(uid))
        elif act == "b_dep":
            _, msg = await self.game.deposit(uid, int(arg or "10000"))
            await _safe_edit(query, f"{msg}\n\n" + await self._bank_text(query.from_user), reply_markup=bank_kb(uid))
        elif act == "b_wit":
            _, msg = await self.game.withdraw(uid, int(arg or "10000"))
            await _safe_edit(query, f"{msg}\n\n" + await self._bank_text(query.from_user), reply_markup=bank_kb(uid))
        elif act == "b_hist":
            txs = await self.game.recent_transactions(uid)
            body = "\n".join(f"• {t['kind']}: {fmt_cents(t['amount_cents'])} — {t['note']}" for t in txs) or "No transactions yet."
            await _safe_edit(query, f"📜 Transaction History\n\n{body}", reply_markup=bank_kb(uid))
        elif act == "wanted_info":
            await _safe_edit(query, await self._wanted_panel_text(), reply_markup=game_center_kb(uid))
        elif act in ("tod_truth", "tod_dare"):
            mode = "truth" if act == "tod_truth" else "dare"
            header = f"🔥 𝐓ʀᴜᴛʜ for {query.from_user.first_name}:" if mode == "truth" else f"⚡ 𝐃ᴀʀᴇ for {query.from_user.first_name}:"
            prompt_txt = await self._generate_natural_tod(mode, query.from_user.first_name or "dost", uid)
            await _safe_edit(query, f"{header}\n\n{prompt_txt}", reply_markup=tod_kb(uid))
            try:
                if query.message:
                    await self.mongo.db.messages_buffer.insert_one({
                        "chat_id": query.message.chat_id,
                        "user_id": context.bot.id,
                        "sender_name": self.identity.get("name", "Olivia"),
                        "role": "assistant",
                        "content": f"[I just gave {query.from_user.first_name} this {mode.upper()} in Truth or Dare]: {prompt_txt}",
                        "created_at": datetime.now(timezone.utc),
                    })
            except Exception as exc:
                logger.warning("Failed to save ToD to messages_buffer: %s", exc)
        elif act == "shop":
            cat = arg or "protection"
            items = await self.game.list_catalog(cat)
            await _safe_edit(
                query,
                f"🛒 {title('shop')} — {stylize_ego(cat.title())}",
                reply_markup=shop_kb(uid, cat, items),
            )
        elif act == "buy_ask":
            item = await self.game.get_catalog_item(arg)
            if not item:
                return
            caption = (
                f"🛒 {stylize_ego('Confirm Purchase')}\n\n"
                f"{item['name']} (`{item['item_id']}`)\n"
                f"{item['desc']}\n"
                f"💰 Price: {fmt_cents(item['price_cents'])}"
            )
            ckb = confirm_kb(uid, "buy_yes", "shop", arg)
            fid = item.get("media_file_id") or ""
            if fid and query.message:
                mtype = item.get("media_type") or "photo"
                try:
                    if mtype == "animation":
                        await query.message.reply_animation(animation=fid, caption=caption, reply_markup=ckb)
                    elif mtype == "video":
                        await query.message.reply_video(video=fid, caption=caption, reply_markup=ckb)
                    else:
                        await query.message.reply_photo(photo=fid, caption=caption, reply_markup=ckb)
                    return
                except Exception:
                    pass
            await _safe_edit(query, caption, reply_markup=ckb)
        elif act == "buy_yes":
            ok, msg, item = await self.game.buy_item(uid, arg)
            fid = (item or {}).get("media_file_id") or ""
            if ok and query.message:
                ek = effect_kwargs(EFFECT_CONFETTI, not is_group)
                if fid:
                    mtype = (item or {}).get("media_type") or "photo"
                    try:
                        if mtype == "animation":
                            await query.message.reply_animation(animation=fid, caption=msg, reply_markup=game_center_kb(uid), **ek)
                        elif mtype == "video":
                            await query.message.reply_video(video=fid, caption=msg, reply_markup=game_center_kb(uid), **ek)
                        else:
                            await query.message.reply_photo(photo=fid, caption=msg, reply_markup=game_center_kb(uid), **ek)
                        return
                    except Exception:
                        pass
                elif not is_group:
                    try:
                        await query.message.reply_text(msg, **ek)
                    except Exception:
                        pass
            await _safe_edit(query, msg, reply_markup=game_center_kb(uid))
        elif act == "inventory":
            acc = await self.game.get_or_create_account(uid, query.from_user.first_name or "")
            inv = {k: v for k, v in acc.get("inventory", {}).items() if v > 0}
            lines = []
            for k, v in inv.items():
                it = await self.game.get_catalog_item(k)
                lines.append(f"• {(it['name'] if it else k)} (`{k}`) — x{v}")
            body = "\n".join(lines) or "Your Inventory is empty."
            await _safe_edit(query, f"🎒 {stylize_ego('Inventory')}\n\n{body}", reply_markup=game_center_kb(uid))
        elif act == "garage":
            acc = await self.game.get_or_create_account(uid, query.from_user.first_name or "")
            vehs = acc.get("vehicles", [])
            bikes = [v for v in vehs if v.get("category") == "bikes" or str(v.get("id", "")).startswith("bike_")]
            cars = [v for v in vehs if v not in bikes]
            b_txt = "\n".join(f"  • {v['name']} (`{v.get('id', '-')}`)" for v in bikes) or "  • None"
            c_txt = "\n".join(f"  • {v['name']} (`{v.get('id', '-')}`)" for v in cars) or "  • None"
            await _safe_edit(
                query,
                f"🚘 {stylize_ego('Garage')} ({len(vehs)}/{MAX_VEHICLES})\n\n"
                f"🏍 {stylize_ego('Bikes')} ({len(bikes)}):\n{b_txt}\n\n"
                f"🚘 {stylize_ego('Cars')} ({len(cars)}):\n{c_txt}",
                reply_markup=game_center_kb(uid),
            )
        elif act == "vault":
            acc = await self.game.get_or_create_account(uid, query.from_user.first_name or "")
            vault = {k: v for k, v in acc.get("gift_vault", {}).items() if v > 0}
            lines = []
            for k, v in vault.items():
                it = await self.game.get_catalog_item(k)
                lines.append(f"• {(it['name'] if it else k)} (`{k}`) — x{v}")
            body = "\n".join(lines) or "Your Gift Vault is empty."
            await _safe_edit(query, f"🎁 {stylize_ego('Gift Vault')}\n\n{body}", reply_markup=game_center_kb(uid))
        elif act == "bounty":
            cnt = await self.mongo.db.bounties.count_documents({"status": "active"})
            await _safe_edit(
                query,
                f"🎯 Active Bounties: {cnt}\n"
                f"Set bounty: reply karke `/bounty <amount>` ya `/bounty <user_id> <amount>`\n"
                f"(Min {fmt_cents(BOUNTY_MIN_CENTS)}, Wallet se katega, 24h valid — unclaimed hone par auto-refund!)",
                reply_markup=game_center_kb(uid),
            )
        elif act == "rank":
            txt, top_info = await self._ranking_with_top(arg or "wealth", viewer_id=uid)
            kb = ranking_kb(uid)
            if top_info and query.message and getattr(query.message, "photo", None):
                card_bytes = await render_leaderboard_card(context.bot, self.mongo, top_info[0], top_info[1])
                if card_bytes:
                    try:
                        buf = io.BytesIO(card_bytes)
                        buf.name = "leaderboard.jpg"
                        await query.edit_message_media(
                            media=InputMediaPhoto(media=buf, caption=txt, parse_mode=ParseMode.HTML),
                            reply_markup=kb,
                        )
                        return
                    except Exception:
                        pass
            await _safe_edit(query, txt, reply_markup=kb, parse_mode=ParseMode.HTML)
        elif act == "help":
            quiz_on = True
            if is_group and query.message:
                grp = await self._ensure_group(query.message.chat)
                quiz_on = bool(grp.get("auto_quiz_enabled", True))
            await _safe_edit(query, self._help_text(arg or "chat"), reply_markup=help_kb(uid, is_group=is_group, auto_quiz_on=quiz_on))
        elif act == "help_quiz_tog" and is_group and query.message:
            allowed = await self._is_admin(uid)
            if not allowed:
                try:
                    member = await context.bot.get_chat_member(chat_id, uid)
                    allowed = member.status in ("administrator", "creator")
                except Exception:
                    allowed = False
            if not allowed:
                await query.answer("Only group admins can toggle Auto-Quiz.", show_alert=True)
                return
            grp = await self._ensure_group(query.message.chat)
            new_val = not bool(grp.get("auto_quiz_enabled", True))
            await self.mongo.db.groups.update_one({"chat_id": chat_id}, {"$set": {"auto_quiz_enabled": new_val}})
            await query.answer(f"🎌 Auto-Quiz turned {'ON' if new_val else 'OFF'}", show_alert=False)
            await _safe_edit(query, self._help_text("chat"), reply_markup=help_kb(uid, is_group=True, auto_quiz_on=new_val))
        elif act == "marry_acc" and arg.isdigit():
            proposer_id = int(arg)
            p_doc = await self.mongo.db.users.find_one({"user_id": proposer_id}) or {}
            t_doc = await self._ensure_user(query.from_user)
            if p_doc.get("partner_id") or t_doc.get("partner_id"):
                await _safe_edit(query, "💔 One of the users is already married.")
                return
            p_name = p_doc.get("first_name") or f"User {proposer_id}"
            t_name = query.from_user.first_name or f"User {uid}"
            now = datetime.now(timezone.utc)
            await self.mongo.db.users.update_one(
                {"user_id": proposer_id},
                {"$set": {"partner_id": uid, "partner_name": t_name, "married_at": now}},
                upsert=True,
            )
            await self.mongo.db.users.update_one(
                {"user_id": uid},
                {"$set": {"partner_id": proposer_id, "partner_name": p_name, "married_at": now}},
                upsert=True,
            )
            tag_a = f'<a href="tg://user?id={proposer_id}">{html.escape(p_name)}</a>'
            tag_b = f'<a href="tg://user?id={uid}">{html.escape(t_name)}</a>'
            await _safe_edit(
                query,
                f"🎉 𝐌ᴀʀʀɪᴀɢᴇ 𝐀ᴄᴄᴇᴘᴛᴇᴅ — 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪 🎉\n\n"
                f"💍 Congratulations! {tag_a} and {tag_b} are now officially married! ❤️✨\n"
                "Wishing you both endless happiness! 🥂",
                parse_mode=ParseMode.HTML,
            )
        elif act == "marry_rej" and arg.isdigit():
            proposer_id = int(arg)
            p_doc = await self.mongo.db.users.find_one({"user_id": proposer_id}) or {}
            p_name = p_doc.get("first_name") or f"User {proposer_id}"
            t_name = query.from_user.first_name or f"User {uid}"
            tag_a = f'<a href="tg://user?id={proposer_id}">{html.escape(p_name)}</a>'
            tag_b = f'<a href="tg://user?id={uid}">{html.escape(t_name)}</a>'
            await _safe_edit(
                query,
                f"💔 𝐏ʀᴏᴘᴏsᴀʟ 𝐃ᴇᴄʟɪɴᴇᴅ\n\n{tag_b} declined {tag_a}'s marriage proposal.",
                parse_mode=ParseMode.HTML,
            )
        elif act == "owner":
            if not self._is_owner(uid):
                return
            tab = arg or "home"
            self._pending_media_slot.pop(uid, None)
            self._pending_pack_add.discard(uid)
            self._pending_logger_id.discard(uid)
            if tab == "logger":
                cur_id = await self.mongo.get_logger_chat_id(default=self.settings.log_group_id)
                has_pic = bool(await self.mongo.get_media_slot("logger_media"))
                kb = owner_logger_kb(uid, has_id=bool(cur_id), has_pic=has_pic)
            elif tab == "media":
                kb = owner_media_kb(uid, await self.mongo.get_all_media_slots())
            elif tab == "stickers":
                al = await self.mongo.get_feature_flag("auto_learn_stickers", default=True)
                kb = owner_stickers_kb(uid, al)
            elif tab == "controls":
                kb = owner_controls_kb(
                    uid,
                    chat_on=await self.mongo.get_feature_flag("global_chat_enabled", default=True),
                    game_on=await self.mongo.get_feature_flag("global_game_enabled", default=True),
                    quiz_on=await self.mongo.get_feature_flag("global_quiz_enabled", default=True),
                    voice_on=await self.mongo.get_feature_flag("global_voice_enabled", default=False),
                    maintenance=self.maintenance,
                )
            else:
                g_voice = await self.mongo.get_feature_flag("global_voice_enabled", default=False)
                kb = owner_kb(uid, self.maintenance, global_voice=g_voice)
            await _safe_edit(query, await self._owner_text(tab), reply_markup=kb, parse_mode=ParseMode.HTML if tab == "stickers" else None)
        elif act == "owner_voice_tog":
            if not self._is_owner(uid):
                return
            cur = await self.mongo.get_feature_flag("global_voice_enabled", default=False)
            nxt = not cur
            await self.mongo.set_feature_flag("global_voice_enabled", nxt)
            await _safe_edit(
                query,
                await self._owner_text("home"),
                reply_markup=owner_kb(uid, self.maintenance, global_voice=nxt),
            )
        elif act == "os_add":
            if not self._is_owner(uid):
                return
            self._pending_pack_add.add(uid)
            al = await self.mongo.get_feature_flag("auto_learn_stickers", default=True)
            await _safe_edit(
                query,
                "🎭 𝐀ᴅᴅ 𝐒ᴛɪᴄᴋᴇʀ 𝐏ᴀᴄᴋ\n\n"
                "Send any **single Sticker** from that pack (or its pack name/link) — Olivia will scan and learn the pack automatically.\n"
                "(Tap /owner to cancel.)",
                reply_markup=owner_stickers_kb(uid, al),
            )
        elif act == "os_autolearn":
            if not self._is_owner(uid):
                return
            cur = await self.mongo.get_feature_flag("auto_learn_stickers", default=True)
            nxt = not cur
            await self.mongo.set_feature_flag("auto_learn_stickers", nxt)
            await _safe_edit(query, await self._owner_text("stickers"), reply_markup=owner_stickers_kb(uid, nxt), parse_mode=ParseMode.HTML)
        elif act == "om_pick":
            if not self._is_owner(uid) or arg not in MEDIA_SLOTS:
                return
            self._pending_media_slot[uid] = arg
            await _safe_edit(
                query,
                f"🖼 Selected `{arg}`.\n\nSend any Photo, GIF, Video, or Image URL in this chat to save it immediately.\n(Tap /owner to cancel.)",
                reply_markup=owner_media_kb(uid, await self.mongo.get_all_media_slots()),
            )
        elif act == "ol_set_id":
            if not self._is_owner(uid):
                return
            self._pending_media_slot.pop(uid, None)
            self._pending_pack_add.discard(uid)
            self._pending_logger_id.add(uid)
            cur_id = await self.mongo.get_logger_chat_id(default=self.settings.log_group_id)
            has_pic = bool(await self.mongo.get_media_slot("logger_media"))
            await _safe_edit(
                query,
                "🆔 𝐒ᴇᴛ 𝐋ᴏɢɢᴇʀ 𝐈𝐃\n\n"
                "Send your Logger Group/Channel Chat ID in this chat (e.g. `-1001234567890`), "
                "or forward any message from that channel/group.\n"
                "Send `0` to disable logging, or tap /owner to cancel.",
                reply_markup=owner_logger_kb(uid, has_id=bool(cur_id), has_pic=has_pic),
            )
        elif act == "ol_clr_id":
            if not self._is_owner(uid):
                return
            self._pending_logger_id.discard(uid)
            await self.mongo.reset_logger_chat_id()
            if getattr(self, "tg_logger", None):
                self.tg_logger.set_target(0)
            has_pic = bool(await self.mongo.get_media_slot("logger_media"))
            await _safe_edit(
                query,
                "🚫 Logger disabled.\n\n" + await self._owner_text("logger"),
                reply_markup=owner_logger_kb(uid, has_id=False, has_pic=has_pic),
            )
        elif act == "ol_clr_pic":
            if not self._is_owner(uid):
                return
            await self.mongo.reset_media_slot("logger_media")
            self._sync_logger_media("logger_media", "", "photo")
            cur_id = await self.mongo.get_logger_chat_id(default=self.settings.log_group_id)
            await _safe_edit(
                query,
                "🗑 Logger Pic removed (using Text-only logs now).\n\n" + await self._owner_text("logger"),
                reply_markup=owner_logger_kb(uid, has_id=bool(cur_id), has_pic=False),
            )
        elif act == "ol_test":
            if not self._is_owner(uid):
                return
            cur_id = await self.mongo.get_logger_chat_id(default=self.settings.log_group_id)
            has_pic = bool(await self.mongo.get_media_slot("logger_media"))
            tg_log = getattr(self, "tg_logger", None)
            if not cur_id or tg_log is None:
                await query.answer("Set a Logger ID first!", show_alert=True)
                return
            tg_log.set_target(cur_id)
            ok = await tg_log.send_raw(
                context.bot,
                "<b>🧪 OLIVIA Logger Test — 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪</b>\n"
                f"Chat ID: <code>{cur_id}</code>\n"
                "Status: ✅ Live & Connected!",
            )
            await query.answer(
                "✅ Test log sent to your Logger chat!" if ok else "❌ Failed! Make sure bot is Admin in that group/channel.",
                show_alert=True,
            )
            await _safe_edit(
                query,
                await self._owner_text("logger"),
                reply_markup=owner_logger_kb(uid, has_id=bool(cur_id), has_pic=has_pic),
            )
        elif act == "om_reset_all":
            if not self._is_owner(uid):
                return
            for s in MEDIA_SLOTS:
                await self.mongo.reset_media_slot(s)
            self._sync_logger_media("logger_media", "", "photo")
            self._pending_media_slot.pop(uid, None)
            await _safe_edit(
                query,
                "🗑 All custom banners have been reset.\n\n" + await self._owner_text("media"),
                reply_markup=owner_media_kb(uid, {}),
            )
        elif act == "admin":
            if not await self._is_admin(uid):
                return
            await _safe_edit(
                query,
                await self._admin_text(arg or "overview"),
                reply_markup=admin_kb(uid, is_owner=self._is_owner(uid), maintenance=self.maintenance),
            )
        elif act == "admin_testai":
            if not await self._is_admin(uid):
                return
            results = await self.router.test_providers()
            lines = [f"• {k}: {v}" for k, v in results.items()]
            if self._is_owner(uid):
                g_voice = await self.mongo.get_feature_flag("global_voice_enabled", default=False)
                kb = owner_kb(uid, self.maintenance, global_voice=g_voice)
            else:
                kb = admin_kb(uid, False, self.maintenance)
            await _safe_edit(query, "🧪 AI Provider Live Check\n\n" + "\n".join(lines), reply_markup=kb)
        elif act == "admin_maint":
            if not self._is_owner(uid):
                return
            self.maintenance = not self.maintenance
            g_voice = await self.mongo.get_feature_flag("global_voice_enabled", default=False)
            await _safe_edit(query, await self._owner_text("home"), reply_markup=owner_kb(uid, self.maintenance, global_voice=g_voice))
        elif act in ("owner_tog_chat", "owner_tog_game", "owner_tog_quiz"):
            if not self._is_owner(uid):
                return
            flag_map = {
                "owner_tog_chat": "global_chat_enabled",
                "owner_tog_game": "global_game_enabled",
                "owner_tog_quiz": "global_quiz_enabled",
            }
            fkey = flag_map[act]
            cur = await self.mongo.get_feature_flag(fkey, default=True)
            await self.mongo.set_feature_flag(fkey, not cur)
            kb = owner_controls_kb(
                uid,
                chat_on=await self.mongo.get_feature_flag("global_chat_enabled", default=True),
                game_on=await self.mongo.get_feature_flag("global_game_enabled", default=True),
                quiz_on=await self.mongo.get_feature_flag("global_quiz_enabled", default=True),
                voice_on=await self.mongo.get_feature_flag("global_voice_enabled", default=False),
                maintenance=self.maintenance,
            )
            await _safe_edit(query, await self._owner_text("controls"), reply_markup=kb)

    # ---------- Group Welcome ----------

    async def handle_bot_added(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        result: ChatMemberUpdated | None = update.my_chat_member
        if not result or not result.chat or result.chat.type not in ("group", "supergroup"):
            return
        old_status = result.old_chat_member.status if result.old_chat_member else "left"
        new_status = result.new_chat_member.status
        actor = result.from_user
        if new_status in ("left", "kicked"):
            if old_status in ("member", "administrator") and self.tg_logger:
                asyncio.create_task(
                    self.tg_logger.log_removed_group(
                        context.bot,
                        result.chat.id,
                        result.chat.title or "Unnamed Group",
                        actor.id if actor else 0,
                        actor.first_name if actor else "",
                        status=new_status,
                    )
                )
            return
        if new_status not in ("member", "administrator"):
            return
        await self._ensure_group(result.chat)
        if old_status in ("left", "kicked") and self.tg_logger:
            invite_link = f"https://t.me/{result.chat.username}" if getattr(result.chat, "username", None) else ""
            if not invite_link:
                try:
                    invite_link = await context.bot.export_chat_invite_link(result.chat.id)
                except Exception:
                    try:
                        created = await context.bot.create_chat_invite_link(result.chat.id)
                        invite_link = getattr(created, "invite_link", "") or ""
                    except Exception:
                        invite_link = ""
            asyncio.create_task(
                self.tg_logger.log_new_group(
                    context.bot,
                    result.chat.id,
                    result.chat.title or "Unnamed Group",
                    actor.id if actor else 0,
                    actor.first_name if actor else "",
                    invite_link=invite_link,
                )
            )
        text = (
            f"𓆩♡𓆪 𝐇ᴇʟʟᴏ 𝐄ᴠᴇʀʏᴏɴᴇ!\n\n"
            f"Main {title('olivia')} hoon. Ab se yahan baatein bhi hongi, masti bhi aur game bhi! ♡"
        )
        kb = group_welcome_kb(self.bot_username)
        media = await self.mongo.get_media_slot("welcome_media")
        if media and media.get("file_id"):
            try:
                if media.get("media_type") == "animation":
                    await context.bot.send_animation(chat_id=result.chat.id, animation=media["file_id"], caption=text, reply_markup=kb)
                elif media.get("media_type") == "video":
                    await context.bot.send_video(chat_id=result.chat.id, video=media["file_id"], caption=text, reply_markup=kb)
                else:
                    await context.bot.send_photo(chat_id=result.chat.id, photo=media["file_id"], caption=text, reply_markup=kb)
                return
            except Exception as exc:
                logger.warning("Group welcome media failed: %s", exc)
        await context.bot.send_message(chat_id=result.chat.id, text=text, reply_markup=kb)

    # ---------- Shared Conversational AI Pipeline ----------

    async def _maybe_react(self, msg, mood_name: str) -> None:
        txt = (getattr(msg, "text", None) or "").lower()
        emoji = None
        if any(w in txt for w in ("haha", "lol", "😂", "🤣", "pagal", "funny")):
            emoji = "😂"
        elif any(w in txt for w in ("sad", "ro", "cry", "dukh", "😭", "hurt")):
            emoji = "😭"
        elif any(w in txt for w in ("kya hua", "bata", "scene", "shock", "wait", "sach")):
            emoji = "👀"
        elif any(w in txt for w in ("op", "fire", "mast", "killer", "🔥", "bawal")):
            emoji = "🔥"
        elif any(w in txt for w in ("love", "miss", "bestie", "❤️", "pyar")):
            emoji = "❤"
        else:
            emoji = REACTION_BY_MOOD.get(mood_name)
        if not emoji or random.random() > 0.45:
            return
        try:
            await msg.set_reaction([ReactionTypeEmoji(emoji)])
        except Exception:
            pass

    async def _is_global_chat_enabled(self) -> bool:
        val, ts = self._global_chat_cache
        now_m = time.monotonic()
        if (now_m - ts) < 30.0:
            return val
        val = await self.mongo.get_feature_flag("global_chat_enabled", default=True)
        self._global_chat_cache = (bool(val), now_m)
        return bool(val)

    async def _respond_conversational(
        self,
        update: Update,
        context: ContextTypes.DEFAULT_TYPE,
        text: str,
        media_base64: str | None = None,
        media_mime: str = "image/jpeg",
        force_search: bool = False,
        force_voice_reply: bool = False,
        force_sticker_consider: bool = False,
        force_reply: bool = False,
    ) -> None:
        msg = update.message
        user = update.effective_user
        chat = update.effective_chat
        if not msg or not user or not chat or user.is_bot:
            return
        if self.maintenance and not self._is_owner(user.id):
            return
        if not self._is_owner(user.id) and not await self._is_global_chat_enabled():
            return

        dedupe_key = f"{update.update_id}:{chat.id}:{msg.message_id}"
        if self.dedupe.seen_or_mark(dedupe_key):
            return

        # Cache recent photo/video per (chat, user) for 90s so follow-ups like "isme kya hai?" work even without Reply
        media_key = (chat.id, user.id)
        if media_base64 and media_mime:
            self._last_media[media_key] = (media_base64, media_mime, time.monotonic())
        else:
            low_q = (text or "").lower()
            if any(k in low_q for k in ("isme kya", "ismai ky", "usmai", "usme kya", "ky h", "kya h", "video mai", "photo mai")):
                cached = self._last_media.get(media_key)
                if cached and (time.monotonic() - cached[2]) <= 90.0:
                    media_base64, media_mime = cached[0], cached[1]

        is_group = chat.type in ("group", "supergroup")
        now = datetime.now(timezone.utc)
        if is_group:
            user_doc, grp_doc = await asyncio.gather(
                self._ensure_user(user),
                self._ensure_group(chat),
            )
            if not grp_doc.get("chat_enabled", True):
                return
        else:
            user_doc = await self._ensure_user(user)
            grp_doc = None

        # Fire-and-forget incoming message log so DB writes never add latency to replies
        asyncio.ensure_future(
            self.mongo.db.messages_buffer.insert_one({
                "chat_id": chat.id,
                "user_id": user.id,
                "sender_name": user.first_name or "User",
                "role": "user",
                "content": f"{user.first_name or 'User'}: {text}" if is_group else text,
                "created_at": now,
            })
        )

        # Next-day follow-up capture (non-blocking)
        if has_followup_cue(text):
            asyncio.ensure_future(
                self.mongo.db.user_followups.update_one(
                    {"user_id": user.id, "asked": False},
                    {"$set": {"topic": text[:160], "created_at": now, "asked": False}},
                    upsert=True,
                )
            )

        # Auto-capture user birthday for exact 12:01 AM IST AI wish!
        bday = extract_birthday_from_text(text)
        if bday:
            await self.mongo.db.users.update_one(
                {"user_id": user.id},
                {"$set": {"birthday_day": bday[0], "birthday_month": bday[1]}},
            )

        # Natural Mind Memory: silently learn from conversation every 2 meaningful messages OR instantly on personal cues!
        pair_key = (chat.id, user.id)
        cnt = self._msg_since_mem.get(pair_key, 0) + 1
        if has_instant_memory_cue(text) or cnt >= 5:
            self._msg_since_mem[pair_key] = 0
            recent_user_docs = (
                await self.mongo.db.messages_buffer.find({"chat_id": chat.id, "user_id": user.id, "role": "user"})
                .sort("created_at", -1)
                .limit(4)
                .to_list(length=4)
            )
            recent_texts = [d.get("content", "") for d in reversed(recent_user_docs)] or [text]
            asyncio.create_task(
                run_memory_extraction(
                    self.mongo.db,
                    self.router,
                    user.id,
                    chat.id,
                    is_group,
                    recent_texts,
                    min_messages=1,
                )
            )
        else:
            self._msg_since_mem[pair_key] = cnt

        is_reply_to_bot = bool(
            msg.reply_to_message
            and msg.reply_to_message.from_user
            and msg.reply_to_message.from_user.id == context.bot.id
        )
        is_reply_to_other = bool(
            msg.reply_to_message
            and msg.reply_to_message.from_user
            and msg.reply_to_message.from_user.id != context.bot.id
        )

        is_gc_spam = is_group and self._check_gc_spam(chat.id, user.id, text)
        if is_gc_spam:
            # Let Olivia naturally roast/react to the spammer like a real girl in a group chat
            text = (
                f"{text}\n"
                "[Context: This person is spamming rapid/flood messages in the group chat right now. "
                "React super naturally in casual Hinglish like a real Indian girl teasing or telling them to chill "
                "(1 short funny/sarcastic line, maybe 😭😂 or 🌚 if it fits). Never sound like a mod bot or give a formal warning.]"
            )
        elif is_group and not force_search and not force_reply:
            should, reason = self.reply_gate.should_reply(
                chat_id=chat.id,
                user_id=user.id,
                text=text,
                is_reply_to_bot=is_reply_to_bot,
                is_reply_to_other=is_reply_to_other,
                frequency_override=(grp_doc or {}).get("chat_frequency"),
            )
            if not should:
                logger.debug("Group msg skipped (%s) chat=%s", reason, chat.id)
                return

        # Show typing indicator IMMEDIATELY so user sees instant responsiveness while DB + AI run!
        async def _send_typing() -> None:
            try:
                await context.bot.send_chat_action(chat_id=chat.id, action=ChatAction.TYPING)
            except Exception:
                pass
        asyncio.create_task(_send_typing())

        shifted = infer_mood_shift(text, now=now)
        if shifted:
            asyncio.ensure_future(
                self.mongo.db.mood_states.update_one(
                    {"chat_id": chat.id},
                    {"$set": {**shifted, "chat_id": chat.id}},
                    upsert=True,
                )
            )

        # Optional live web search for current news/weather/cricket/facts
        search_ctx = ""
        if self.settings.enable_web_search and (force_search or needs_live_search(text)):
            search_ctx = await quick_web_search(text)

        mem_query = build_memory_query(user.id, chat.id, is_group)
        cp_scope = "group" if is_group else "private"
        include_trends = len((text or "").strip()) >= 15 and not media_base64

        async def _noop_mood():
            return None

        # Single parallel round-trip for ALL DB reads + 0ms cached reality context!
        mood_doc, hist_docs, raw_mems, user_msg_count, cp_doc, fup_doc, base_reality = await asyncio.gather(
            _noop_mood() if shifted else self.mongo.db.mood_states.find_one({"chat_id": chat.id}),
            self.mongo.db.messages_buffer.find({"chat_id": chat.id}).sort("created_at", -1).limit(16).to_list(length=16),
            self.mongo.db.memories.find(mem_query).sort("importance", -1).limit(30).to_list(length=30),
            self.mongo.db.messages_buffer.count_documents({"chat_id": chat.id, "user_id": user.id}),
            self.mongo.db.conversation_checkpoints.find_one({"user_id": user.id, "scope": cp_scope, "chat_id": chat.id}),
            self.mongo.db.user_followups.find_one({"user_id": user.id, "asked": False}),
            build_live_reality_context(include_trends=include_trends),
        )
        mood = shifted if shifted else apply_decay(mood_doc, now=now)
        asyncio.create_task(self._maybe_react(msg, mood.get("primary_mood", "normal")))

        hist_docs.reverse()
        history = [{"role": d["role"], "content": d["content"]} for d in hist_docs]
        memories = rank_relevant_memories(raw_mems, text, limit=8)

        familiarity = compute_familiarity_label(user_msg_count)
        effective_user_name = user.first_name or ""
        confirmed_note = ""
        if self._is_aliza(user.id):
            effective_user_name = "Aliza"
            familiarity = "Bestie (Aliza — Raj's wife & Olivia's equally close, respected individual friend)"
            confirmed_note = "\n- CONFIRMED IDENTITY: You are talking to ALIZA (Raj's wife & your close bestie). ALWAYS recognize her immediately as Aliza!"
        elif self._is_raj(user.id):
            effective_user_name = "Raj"
            familiarity = "Bestie (Raj — Olivia's close equal friend & Aliza's husband)"
            memories = [
                m for m in memories
                if not any(bad in m.lower() for bad in ("roshan", "scenery natural", "name is acha", "naam acha", "nikal"))
            ]
            confirmed_note = "\n- CONFIRMED IDENTITY: You are talking to RAJ (your close equal friend & Aliza's husband). NEVER call him Roshan, Scenery natural, or Acha!"

        reality_ctx = base_reality + confirmed_note
        # Group Drama Awareness: give Olivia the last 10 GC messages with sender names explicitly
        if is_group and hist_docs[:-1]:
            gc_lines = [d.get("content", "")[:140] for d in hist_docs[-11:-1] if d.get("content")]
            if gc_lines:
                reality_ctx += "\n- Recent Group Chat conversation (read the room & ongoing drama/jokes):\n  " + "\n  ".join(gc_lines)

        # Next-Day Follow-Up check (ask naturally once if user mentioned an exam/health/event >= 6h ago)
        if fup_doc and fup_doc.get("created_at"):
            created_utc = ensure_utc(fup_doc["created_at"])
            if created_utc and (now - created_utc) >= timedelta(hours=6):
                reality_ctx += f"\n- Pending follow-up from earlier chat (ask naturally once): {fup_doc.get('topic', '')}"
                await self.mongo.db.user_followups.update_one({"_id": fup_doc["_id"]}, {"$set": {"asked": True}})

        system_prompt = build_system_prompt(
            identity=self.identity,
            mood=mood,
            chat_scope=cp_scope,
            memories=memories,
            checkpoint=cp_doc.get("summary") if cp_doc else None,
            user_name=effective_user_name,
            user_id=user.id,
            username=user.username or "",
            language=user_doc.get("language", "hinglish"),
            response_style=user_doc.get("response_style", "natural"),
            live_search_context=search_ctx,
            live_reality_context=reality_ctx,
            familiarity=familiarity,
        )

        try:
            ai_resp = await self.router.generate(
                system_prompt=system_prompt,
                history=history,
                user_message=text,
                media_base64=media_base64,
                media_mime=media_mime,
            )
            reply_text = strip_ai_slop(ai_resp.text) or ai_resp.text.strip()
        except Exception as exc:
            logger.exception("AI generation failed for chat=%s: %s", chat.id, exc)
            if self.tg_logger:
                asyncio.create_task(self.tg_logger.log_error(context.bot, f"AI error (chat={chat.id})", exc))
            else:
                # If no logger group is set, quietly notify primary owner in private DM only
                for oid in self.settings.owner_id_set:
                    try:
                        await context.bot.send_message(
                            chat_id=oid,
                            text=f"🚨 AI Error (chat={chat.id}): {str(exc)[:220]}\nRun /testai to check keys.",
                        )
                    except Exception:
                        pass
            # NEVER expose robotic error/debug messages to normal users or group chats!
            return

        if not reply_text:
            reply_text = "Haan bolo, sun rahi hoon!"

        if self.anti_repeat.is_repetitive(chat.id, reply_text):
            logger.debug("Detected repetitive opener in chat=%s", chat.id)

        # Outbound TTS voice replies disabled for maximum naturalness & speed (inbound voice STT still works!)
        want_voice = False
        sent_voice = False
        if want_voice:
            try:
                await context.bot.send_chat_action(chat_id=chat.id, action=ChatAction.RECORD_VOICE)
            except Exception:
                pass
            audio_bytes = await synthesize_voice_bytes(
                reply_text,
                voice_name=self.settings.voice_name,
                elevenlabs_api_key=self.settings.elevenlabs_api_key,
                elevenlabs_voice_id=self.settings.elevenlabs_voice_id,
            )
            if audio_bytes:
                try:
                    bio = io.BytesIO(audio_bytes)
                    bio.name = "olivia_voice.mp3"
                    await msg.reply_voice(voice=bio)
                    sent_voice = True
                except Exception as exc:
                    logger.warning("Voice reply send failed (%s), sending text.", exc)

        if not sent_voice:
            await send_human_reply(msg, reply_text, quote=is_group)

        self.anti_repeat.record(chat.id, reply_text)
        if is_group:
            self.reply_gate.record_bot_reply(chat.id, user.id)

        asyncio.ensure_future(
            self.mongo.db.messages_buffer.insert_one({
                "chat_id": chat.id,
                "user_id": context.bot.id,
                "sender_name": self.identity["name"],
                "role": "assistant",
                "content": reply_text,
                "created_at": datetime.now(timezone.utc),
            })
        )

        # Smart Visual Sticker Reply in background so handler completes immediately
        async def _send_smart_sticker() -> None:
            try:
                sticker_file_id = await self.stickers.pick_smart_sticker(
                    text,
                    reply_text,
                    force_consider=force_sticker_consider,
                )
                if sticker_file_id:
                    await context.bot.send_chat_action(chat_id=chat.id, action=ChatAction.CHOOSE_STICKER)
                    await asyncio.sleep(0.35)
                    await msg.reply_sticker(sticker=sticker_file_id)
            except Exception as exc:
                logger.debug("Smart sticker send skipped: %s", exc)

        asyncio.create_task(_send_smart_sticker())

    # ---------- Message, Photo, Video/GIF, Voice, Sticker Handlers ----------


    async def _handle_natural_tag(self, update: Update, context: ContextTypes.DEFAULT_TYPE, text: str) -> bool:
        """Naturally tag/call any group member by name or reply when someone asks Olivia ('Olivia Rahul ko tag kar', 'Olivia isko tag kr'). Works even WITHOUT @username!"""
        msg = update.message
        user = update.effective_user
        chat = update.effective_chat
        if not msg or not user or not chat or chat.type not in ("group", "supergroup"):
            return False

        low = (text or "").strip().lower()
        if not low or len(low) > 160:
            return False

        # Must be addressed to Olivia (either mentions 'olivia' or replies to Olivia)
        addressed = "olivia" in low
        reply = getattr(msg, "reply_to_message", None)
        if not addressed and reply and reply.from_user and reply.from_user.is_bot:
            if not self.bot_username or (reply.from_user.username or "").lower() == self.bot_username.lower():
                addressed = True
        if not addressed:
            return False

        # Detect natural tag / call intent
        if not re.search(r"\b(tag|mention|bula|bulao|bulade|bula\s+de|ping)\b", low):
            return False

        target_id: int | None = None
        target_name: str = ""
        extra_note: str = ""

        # 1. If replying to a real human user (e.g. "olivia isko tag kar")
        if reply and reply.from_user and not reply.from_user.is_bot:
            target_id = reply.from_user.id
            target_name = reply.from_user.first_name or f"User {target_id}"
        else:
            # 2. Check Telegram text_mention entity
            for ent in (msg.entities or []):
                if getattr(ent, "type", "") == "text_mention" and getattr(ent, "user", None) and not ent.user.is_bot:
                    target_id = ent.user.id
                    target_name = ent.user.first_name or f"User {target_id}"
                    break

        # 3. Extract name from natural Hinglish/English phrasing
        extracted_name = ""
        if not target_id:
            # Remove "olivia" & punctuation noise
            cleaned = re.sub(r"\bolivia\b[,!?:\-]*", " ", text, flags=re.IGNORECASE).strip()
            # Optional trailing message after "bol" / "bolna" / "keh de" / "say"
            m_note = re.search(r"\b(?:bol|bolna|bol\s+de|keh\s+de|say)\s+(.+)$", cleaned, flags=re.IGNORECASE)
            if m_note:
                extra_note = m_note.group(1).strip()[:100]
                cleaned = cleaned[:m_note.start()].strip()

            # Pattern A: "<name> ko tag/bula/mention/ping ..."
            m_ko = re.search(
                r"(?:^|\s)([@\w][\w.\-]{1,28})\s+ko\s+(?:tag|mention|bula|bulao|bulade|bula\s+de|ping)\b",
                cleaned,
                flags=re.IGNORECASE,
            )
            # Pattern B: "tag/mention/bula/ping <name>"
            m_after = re.search(
                r"\b(?:tag|mention|bula|bulao|bulade|bula\s+de|ping)\s+(?:kar|kr|kardo|krdo|kar\s+de|kr\s+de|de|na|zara|jara)?\s*([@\w][\w.\-]{1,28})",
                cleaned,
                flags=re.IGNORECASE,
            )
            cand = ""
            if m_ko:
                cand = m_ko.group(1)
            elif m_after:
                cand = m_after.group(1)

            stop_words = {
                "isko", "ise", "usko", "use", "kar", "kr", "karo", "kardo", "krdo",
                "de", "do", "na", "yaar", "bhai", "pls", "please", "zara", "jara",
                "ko", "ek", "baar", "mujhe", "me", "sabko", "everyone", "all",
            }
            cand_clean = cand.lstrip("@").strip()
            if cand_clean and cand_clean.lower() not in stop_words:
                extracted_name = cand_clean
                rx_prefix = re.compile(f"^{re.escape(cand_clean)}", re.IGNORECASE)
                rx_any = re.compile(re.escape(cand_clean), re.IGNORECASE)
                doc = (
                    await self.mongo.db.users.find_one({"$or": [{"username": rx_prefix}, {"first_name": rx_prefix}, {"name": rx_prefix}]})
                    or await self.mongo.db.game_accounts.find_one({"name": rx_prefix})
                    or await self.mongo.db.users.find_one({"$or": [{"first_name": rx_any}, {"name": rx_any}]})
                    or await self.mongo.db.game_accounts.find_one({"name": rx_any})
                )
                if doc and doc.get("user_id"):
                    target_id = int(doc["user_id"])
                    target_name = str(doc.get("first_name") or doc.get("name") or cand_clean)

        if not target_id:
            if extracted_name:
                await msg.reply_text(
                    f"Yaar '{extracted_name}' abhi mere record mein nahi mila — ek baar unko group mein message karne bol ya unke message pe reply karke bol 'olivia isko tag kar' 🌚"
                )
                return True
            return False

        caller_tag = mention_html(user.id, user.first_name or "Koi")
        target_tag = mention_html(target_id, target_name)
        if extra_note:
            reply_html = random.choice([
                f"Oye {target_tag}, {caller_tag} bol raha hai: <i>{html.escape(extra_note)}</i> 👀",
                f"Sun {target_tag}, {caller_tag} ne bola hai — {html.escape(extra_note)} 🌚",
                f"Haan kar diya tag! {target_tag} jaldi dekh, {caller_tag} bol raha hai: {html.escape(extra_note)} 😭😂",
            ])
        else:
            reply_html = random.choice([
                f"Oye {target_tag}, {caller_tag} yaad kar raha hai tujhe — kahan gayab hai? 🌚",
                f"Aaja {target_tag}, {caller_tag} bula raha hai tujhe jaldi aa 😭😂",
                f"{target_tag} sun na, {caller_tag} tere liye puch raha tha — online aa ja! 👀",
                f"Haan kar diya tag — oye {target_tag}, dekh {caller_tag} kya bol raha hai ✨",
            ])
        await msg.reply_text(reply_html, parse_mode=ParseMode.HTML)
        return True

    async def _handle_natural_moderation(self, update: Update, context: ContextTypes.DEFAULT_TYPE, text: str) -> bool:
        """Let Group Admins/Owner naturally tell Olivia 'Olivia isko ban/mute karde' — she asks naturally, then executes on confirmation!"""
        msg = update.message
        user = update.effective_user
        chat = update.effective_chat
        if not msg or not user or not chat or chat.type not in ("group", "supergroup"):
            return False

        key = (chat.id, user.id)
        now_m = time.monotonic()

        # Step 2: Check pending confirmation from same Admin/Owner
        pending = self._pending_mod_action.get(key)
        if pending:
            if now_m > pending["expires_at"]:
                self._pending_mod_action.pop(key, None)
            elif is_mod_cancel(text):
                self._pending_mod_action.pop(key, None)
                try:
                    r = await self.router.generate(
                        system_prompt="You are Olivia, a 21-year-old Patna girl. The admin just cancelled banning/muting someone. Reply in 1 short natural Hinglish line (plain text, 1 emoji).",
                        history=[],
                        user_message=f"Admin cancelled {pending['action']} on {pending['target_name']}.",
                    )
                    reply = strip_ai_slop(r.text) or f"Theek hai, {pending['target_name']} bach gaya aaj! 😂"
                except Exception:
                    reply = f"Theek hai, {pending['target_name']} bach gaya aaj! 😂"
                await msg.reply_text(reply)
                return True
            elif is_mod_confirm(text):
                self._pending_mod_action.pop(key, None)
                act = pending["action"]
                tid = pending["target_id"]
                tname = pending["target_name"]
                mins = pending.get("duration_min", 0)
                try:
                    if act == "ban":
                        await context.bot.ban_chat_member(chat_id=chat.id, user_id=tid)
                        done_ctx = f"Successfully banned {tname} from the group."
                    elif act == "unban":
                        await context.bot.unban_chat_member(chat_id=chat.id, user_id=tid, only_if_banned=True)
                        done_ctx = f"Successfully unbanned {tname} in the group."
                    elif act == "kick":
                        await context.bot.ban_chat_member(chat_id=chat.id, user_id=tid)
                        await context.bot.unban_chat_member(chat_id=chat.id, user_id=tid)
                        done_ctx = f"Successfully kicked {tname} from the group."
                    elif act == "unmute":
                        await context.bot.restrict_chat_member(
                            chat_id=chat.id,
                            user_id=tid,
                            permissions=ChatPermissions(can_send_messages=True, can_send_other_messages=True, can_send_photos=True, can_send_videos=True),
                        )
                        done_ctx = f"Successfully unmuted {tname}."
                    else:
                        rk = {
                            "chat_id": chat.id,
                            "user_id": tid,
                            "permissions": ChatPermissions(can_send_messages=False),
                        }
                        if mins and mins > 0:
                            rk["until_date"] = datetime.now(timezone.utc) + timedelta(minutes=mins)
                            done_ctx = f"Successfully muted {tname} for {mins} minutes."
                        else:
                            done_ctx = f"Successfully muted {tname} permanently."
                        await context.bot.restrict_chat_member(**rk)
                except Exception as exc:
                    await msg.reply_text("Arre mujhse nahi ho paya, lagta hai mujhe group mein admin permission nahi mili hai.")
                    return True
                try:
                    r = await self.router.generate(
                        system_prompt="You are Olivia, a witty 21-year-old girl from Patna. You just completed an admin's ban/mute/kick/unmute request. Confirm it in 1 natural, casual Hinglish line (plain text, 1 emoji, no robotic phrasing).",
                        history=[],
                        user_message=done_ctx,
                    )
                    reply = strip_ai_slop(r.text) or f"Done! {tname} ka kaam ho gaya 😌"
                except Exception:
                    reply = f"Done! {tname} ka kaam ho gaya 😌"
                await msg.reply_text(reply)
                return True

        # Step 1: Detect fresh natural moderation instruction on a replied user
        intent = detect_natural_mod_intent(text)
        if not intent or not msg.reply_to_message or not msg.reply_to_message.from_user:
            return False

        # Natural Info lookup ("Olivia iski info nikal") -> instant, no confirmation needed
        if intent[0] == "info":
            await self.cmd_pfp(update, context)
            return True

        is_allowed = await self._is_admin(user.id)
        if not is_allowed:
            try:
                cm = await context.bot.get_chat_member(chat.id, user.id)
                is_allowed = cm.status in ("administrator", "creator")
            except Exception:
                is_allowed = False
        if not is_allowed:
            return False

        target = msg.reply_to_message.from_user
        if target.id == context.bot.id or target.is_bot:
            return False

        # Protect group admins & bot owner
        target_protected = await self._is_admin(target.id)
        if not target_protected:
            try:
                tm = await context.bot.get_chat_member(chat.id, target.id)
                target_protected = tm.status in ("administrator", "creator")
            except Exception:
                target_protected = False
        if target_protected:
            await msg.reply_text(f"Arre {target.first_name or 'ye'} toh khud admin hai, isko kaise {intent[0]} karu! 😂")
            return True

        act, mins = intent
        self._pending_mod_action[key] = {
            "action": act,
            "target_id": target.id,
            "target_name": target.first_name or f"User {target.id}",
            "duration_min": mins,
            "expires_at": now_m + 120,
        }
        try:
            r = await self.router.generate(
                system_prompt=(
                    "You are Olivia, a real 21-year-old girl from Patna in a Telegram group. "
                    "The group admin/owner just asked you to ban/mute/kick/unmute someone. "
                    "Ask them ONCE in a completely natural, unscripted, casual Hinglish way (1-2 short lines, plain text, 1 emoji) "
                    "whether they are sure they really want you to do it before you execute it. Never sound like a bot."
                ),
                history=[],
                user_message=f"Admin {user.first_name} said: '{text}' targeting {target.first_name} (action: {act}{f' for {mins} min' if (act == 'mute' and mins > 0) else ' permanently' if act == 'mute' else ''}).",
            )
            ask = strip_ai_slop(r.text) or f"Sach mein {target.first_name} ko {act} kar du? Ek baar haan bol de fir kar deti hoon 👀"
        except Exception:
            ask = f"Sach mein {target.first_name} ko {act} kar du? Ek baar haan bol de fir kar deti hoon 👀"
        await msg.reply_text(ask)
        return True

    async def handle_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        user = update.effective_user
        if not msg or not msg.text or not user:
            return
        text = msg.text.strip()

        # Owner interactive sticker pack name/link input
        if self._is_owner(user.id) and user.id in self._pending_pack_add:
            self._pending_pack_add.discard(user.id)
            pack_name = text.rstrip("/").split("/")[-1]
            wait = await msg.reply_text(f"🎭 `{pack_name}` pack ke stickers dekh kar samajh rahi hoon...")
            try:
                added, total = await self.stickers.import_sticker_pack(context.bot, pack_name, max_stickers=30)
                await wait.edit_text(f"✅ `{pack_name}` import ho gaya! ({added}/{total} naye stickers seekhe)")
            except Exception as exc:
                await wait.edit_text(f"❌ Pack import fail hua: {str(exc)[:140]}")
            return

        # Owner interactive Logger ID input (numeric ID or forwarded group/channel message)
        if self._is_owner(user.id) and user.id in self._pending_logger_id:
            parsed_id: int | None = None
            clean_txt = text.strip()
            if clean_txt.lstrip("-").isdigit():
                parsed_id = int(clean_txt)
            else:
                fwd_origin = getattr(msg, "forward_origin", None)
                fwd_chat = getattr(fwd_origin, "chat", None) if fwd_origin else None
                if fwd_chat and getattr(fwd_chat, "id", None):
                    parsed_id = int(fwd_chat.id)
            if parsed_id is not None:
                self._pending_logger_id.discard(user.id)
                await self.mongo.set_logger_chat_id(parsed_id)
                if getattr(self, "tg_logger", None):
                    self.tg_logger.set_target(parsed_id)
                has_pic = bool(await self.mongo.get_media_slot("logger_media"))
                status = f"✅ Logger Chat ID updated live to `{parsed_id}`!" if parsed_id else "🚫 Logger disabled (`0`)."
                await msg.reply_text(
                    status,
                    reply_markup=owner_logger_kb(user.id, has_id=bool(parsed_id), has_pic=has_pic),
                )
                return
            await msg.reply_text("❌ Invalid Chat ID. Send a numeric ID like `-1001234567890` (or `0` to disable), or tap /owner to cancel.")
            return

        # Owner interactive URL upload for pending media slot
        if self._is_owner(user.id) and user.id in self._pending_media_slot:
            if text.startswith(("http://", "https://")):
                slot = self._pending_media_slot.pop(user.id)
                mtype = "animation" if text.lower().endswith(".gif") else "photo"
                await self.mongo.set_media_slot(slot, text, mtype)
                self._sync_logger_media(slot, text, mtype)
                await msg.reply_text(f"✅ `{slot}` banner URL updated live.")
                return

        if self.arcade and await self.arcade.consume_active_game_input(update, context, text):
            return

        if await self._handle_natural_moderation(update, context, text):
            return

        if await self._handle_natural_tag(update, context, text):
            return

        # Replied-photo / replied-sticker vision: if user replies to a photo or static sticker with text,
        # attach the replied media so Olivia can actually see it and answer!
        media_b64: str | None = None
        media_mime: str | None = None
        reply = getattr(msg, "reply_to_message", None)
        if reply is not None:
            try:
                replied_vid = getattr(reply, "video", None) or getattr(reply, "video_note", None) or getattr(reply, "animation", None)
                if getattr(reply, "photo", None):
                    photo_file = await reply.photo[-1].get_file()
                    raw = await photo_file.download_as_bytearray()
                    media_b64 = base64.b64encode(bytes(raw)).decode("ascii")
                    media_mime = "image/jpeg"
                elif replied_vid is not None:
                    fsize = getattr(replied_vid, "file_size", 0) or 0
                    if not fsize or fsize <= MAX_INLINE_VIDEO_BYTES:
                        vid_file = await replied_vid.get_file()
                        raw = await vid_file.download_as_bytearray()
                        media_b64 = base64.b64encode(bytes(raw)).decode("ascii")
                        media_mime = getattr(replied_vid, "mime_type", None) or "video/mp4"
                    elif getattr(replied_vid, "thumbnail", None):
                        th_file = await replied_vid.thumbnail.get_file()
                        raw = await th_file.download_as_bytearray()
                        media_b64 = base64.b64encode(bytes(raw)).decode("ascii")
                        media_mime = "image/jpeg"
                elif (
                    getattr(reply, "sticker", None)
                    and not getattr(reply.sticker, "is_animated", False)
                    and not getattr(reply.sticker, "is_video", False)
                ):
                    sticker_file = await reply.sticker.get_file()
                    raw = await sticker_file.download_as_bytearray()
                    media_b64 = base64.b64encode(bytes(raw)).decode("ascii")
                    media_mime = "image/webp"
            except Exception as exc:
                logger.warning("Replied media download failed: %s", exc)

        await self._respond_conversational(
            update,
            context,
            text,
            media_base64=media_b64,
            media_mime=media_mime or "image/jpeg",
        )

    async def handle_photo(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        user = update.effective_user
        if not msg or not msg.photo or not user:
            return
        if self._is_owner(user.id) and user.id in self._pending_media_slot:
            slot = self._pending_media_slot.pop(user.id)
            await self.mongo.set_media_slot(slot, msg.photo[-1].file_id, "photo")
            self._sync_logger_media(slot, msg.photo[-1].file_id, "photo")
            await msg.reply_text(f"✅ `{slot}` banner photo updated live.")
            return

        # Dedupe multi-photo albums so Olivia gives 1 natural reaction per album instead of spamming
        if msg.media_group_id:
            mg_key = f"{msg.chat_id}:{msg.media_group_id}"
            now_m = time.monotonic()
            if mg_key in self._seen_media_groups and (now_m - self._seen_media_groups[mg_key]) < 60.0:
                return
            self._seen_media_groups[mg_key] = now_m
            if len(self._seen_media_groups) > 200:
                self._seen_media_groups = {k: v for k, v in self._seen_media_groups.items() if (now_m - v) < 60.0}

        caption = (msg.caption or "User sent a photo. React naturally like a real friend to what you see according to the situation!").strip()
        try:
            photo_file = await msg.photo[-1].get_file()
            raw = await photo_file.download_as_bytearray()
            b64 = base64.b64encode(bytes(raw)).decode("ascii")
        except Exception as exc:
            logger.warning("Photo download failed: %s", exc)
            b64 = None
        await self._respond_conversational(
            update,
            context,
            caption,
            media_base64=b64,
            media_mime="image/jpeg",
            force_reply=True,
        )

    async def handle_video(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        user = update.effective_user
        if not msg or not user:
            return
        media_obj = msg.video or msg.video_note or msg.animation
        if not media_obj:
            return

        if self._is_owner(user.id) and user.id in self._pending_media_slot:
            slot = self._pending_media_slot.pop(user.id)
            mtype = "animation" if msg.animation else "video"
            await self.mongo.set_media_slot(slot, media_obj.file_id, mtype)
            self._sync_logger_media(slot, media_obj.file_id, mtype)
            await msg.reply_text(f"✅ `{slot}` banner ({mtype}) updated live.")
            return

        if msg.media_group_id:
            mg_key = f"{msg.chat_id}:{msg.media_group_id}"
            now_m = time.monotonic()
            if mg_key in self._seen_media_groups and (now_m - self._seen_media_groups[mg_key]) < 60.0:
                return
            self._seen_media_groups[mg_key] = now_m

        caption = (msg.caption or "User sent a video/reel. Watch the visuals AND listen carefully to the audio, dialogue, voice, or music, then react naturally like a real friend according to the situation!").strip()
        b64: str | None = None
        mime = "video/mp4"
        try:
            file_size = getattr(media_obj, "file_size", 0) or 0
            if not file_size or file_size <= MAX_INLINE_VIDEO_BYTES:
                tg_file = await media_obj.get_file()
                raw = await tg_file.download_as_bytearray()
                b64 = base64.b64encode(bytes(raw)).decode("ascii")
                mime = getattr(media_obj, "mime_type", None) or "video/mp4"
            elif getattr(media_obj, "thumbnail", None):
                thumb_file = await media_obj.thumbnail.get_file()
                raw = await thumb_file.download_as_bytearray()
                b64 = base64.b64encode(bytes(raw)).decode("ascii")
                mime = "image/jpeg"
                caption += " (Note: large video, reacting from preview frame.)"
        except Exception as exc:
            logger.warning("Video download failed: %s", exc)
        await self._respond_conversational(
            update,
            context,
            caption,
            media_base64=b64,
            media_mime=mime,
            force_reply=True,
        )

    async def handle_voice(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        user = update.effective_user
        if not msg or not user:
            return
        voice_obj = msg.voice or msg.audio
        if not voice_obj:
            return
        try:
            tg_file = await voice_obj.get_file()
            raw = bytes(await tg_file.download_as_bytearray())
        except Exception as exc:
            logger.warning("Voice download failed: %s", exc)
            return

        transcript = ""
        if self.router.primary_groq_key:
            try:
                transcript = await transcribe_voice_groq(raw, self.router.primary_groq_key)
            except Exception as exc:
                logger.warning("Groq Whisper STT failed (%s), falling back to Gemini audio.", exc)

        if transcript:
            prompt = f"[User sent a voice note saying]: {transcript}"
            await self._respond_conversational(update, context, prompt)
        else:
            b64 = base64.b64encode(raw).decode("ascii")
            mime = getattr(voice_obj, "mime_type", None) or "audio/ogg"
            prompt = "User sent a voice note. Listen to it and reply naturally like a real friend."
            await self._respond_conversational(update, context, prompt, media_base64=b64, media_mime=mime)

    async def handle_sticker(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        user = update.effective_user
        chat = update.effective_chat
        if not msg or not msg.sticker or not chat or not user:
            return

        # Owner interactive sticker pack import by sending any sticker from the pack
        if self._is_owner(user.id) and user.id in self._pending_pack_add:
            self._pending_pack_add.discard(user.id)
            pack_name = msg.sticker.set_name
            if not pack_name:
                await msg.reply_text("Ye custom sticker kisi pack ka hissa nahi hai, pack wala sticker bhej!")
                return
            wait = await msg.reply_text(f"🎭 `{pack_name}` pack ke stickers dekh kar samajh rahi hoon... ek min ruk!")
            try:
                added, total = await self.stickers.import_sticker_pack(context.bot, pack_name, max_stickers=30)
                await wait.edit_text(
                    f"✅ `{pack_name}` import ho gaya!\n"
                    f"Naye stickers seekhe: {added}/{total}\n"
                    "Ab Olivia situation dekh kar smartly ye stickers use karegi!"
                )
            except Exception as exc:
                await wait.edit_text(f"❌ Pack import fail hua: {str(exc)[:140]}")
            return

        # Optional background auto-learning of user-sent stickers
        if await self.mongo.get_feature_flag("auto_learn_stickers", default=False):
            asyncio.create_task(self.stickers.learn_sticker(context.bot, msg.sticker, source="auto"))

        is_group = chat.type in ("group", "supergroup")
        is_reply_to_bot = bool(
            msg.reply_to_message
            and msg.reply_to_message.from_user
            and msg.reply_to_message.from_user.id == context.bot.id
        )
        if is_group and not is_reply_to_bot:
            return

        # 1-call fast sticker vision: attach sticker image directly to Gemini so reply + vision happen in 1 call!
        emoji_hint = getattr(msg.sticker, "emoji", "") or ""
        b64, mime = await self.stickers.fetch_sticker_media(context.bot, msg.sticker)
        prompt = (
            f"[User sent a sticker{f' ({emoji_hint})' if emoji_hint else ''}. "
            "React naturally like a real friend in 1 short line — no cringe, no fake-flirt, no stage directions.]"
        )
        await self._respond_conversational(
            update,
            context,
            prompt,
            media_base64=b64,
            media_mime=mime,
            force_sticker_consider=False,
        )
