"""Group Moderation, Basic Standard Telegram Bot Commands & Natural Conversational Moderation helpers (V7 Ultimate)."""

import html
import logging
import re
import time
from datetime import datetime, timedelta, timezone

from telegram import ChatPermissions, Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from adapters.telegram.ui.typography import stylize_ego
from config.settings import Settings
from db.mongo import MongoManager

logger = logging.getLogger(__name__)

_OLIVIA_RE = re.compile(r"\b(olivia|oliva|oliviya)\b", re.IGNORECASE)
_MUTE_RE = re.compile(r"\b(mute|chup\s*kar|chup\s*kara|shant\s*kar)\b", re.IGNORECASE)
_UNMUTE_RE = re.compile(r"\b(unmute|bolne\s*de|chhod\s*de)\b", re.IGNORECASE)
_UNBAN_RE = re.compile(r"\b(unban|unblock|ban\s*hata)\b", re.IGNORECASE)
_BAN_RE = re.compile(r"\b(ban|uda\s*de|nikal\s*bahar|block\s*kar)\b", re.IGNORECASE)
_INFO_RE = re.compile(r"\b(info\s*nikal|info\s*bata|info\s*de|details?\s*nikal|details?\s*bata|kundli|iski\s*info|iska\s*info|iski\s*id|iska\s*id|profile\s*nikal)\b", re.IGNORECASE)
_KICK_RE = re.compile(r"\b(kick|bhaga\s*de)\b", re.IGNORECASE)
_DUR_MIN_RE = re.compile(r"(\d+)\s*(min|m|minute|minutes|mint)\b", re.IGNORECASE)
_DUR_HR_RE = re.compile(r"(\d+)\s*(hr|h|hour|hours|ghanta|ghante)\b", re.IGNORECASE)

_CONFIRM_RE = re.compile(
    r"^\s*(haan+|ha+|han+|yes+|yup+|yep|ok+|okay|done|pakka|bilkul|confirm|ji|sahi|karde|kar\s*de|kar\s*do|uda\s*de|ban\s*kar|mute\s*kar|kick\s*kar)\b",
    re.IGNORECASE,
)
_CANCEL_RE = re.compile(
    r"^\s*(nahi+|na+|no+|nope|cancel|mat\s*kar|rehne\s*de|chhod|chhodo|ruk|ruko|jaane\s*de)\b",
    re.IGNORECASE,
)


def detect_natural_mod_intent(text: str) -> tuple[str, int] | None:
    """Detect natural admin instructions like 'Olivia isko ban karde' or 'Olivia 10 min mute kar de'."""
    if not text or not _OLIVIA_RE.search(text):
        return None
    if _UNMUTE_RE.search(text):
        return ("unmute", 0)
    if _UNBAN_RE.search(text):
        return ("unban", 0)
    if _INFO_RE.search(text):
        return ("info", 0)
    if _BAN_RE.search(text):
        return ("ban", 0)
    if _KICK_RE.search(text):
        return ("kick", 0)
    if _MUTE_RE.search(text):
        mins = 0
        m_min = _DUR_MIN_RE.search(text)
        m_hr = _DUR_HR_RE.search(text)
        if m_hr:
            mins = max(1, min(10080, int(m_hr.group(1)) * 60))
        elif m_min:
            mins = max(1, min(10080, int(m_min.group(1))))
        return ("mute", mins)
    return None


def is_mod_confirm(text: str) -> bool:
    return bool(_CONFIRM_RE.search(text or ""))


def is_mod_cancel(text: str) -> bool:
    return bool(_CANCEL_RE.search(text or ""))


def _mention(uid: int, name: str) -> str:
    safe = html.escape((name or "").strip() or f"User {uid}")
    return f'<a href="tg://user?id={uid}">{safe}</a>'


class ModHandlers:
    def __init__(self, mongo: MongoManager, settings: Settings, started_at: float) -> None:
        self.mongo = mongo
        self.settings = settings
        self._started_at = started_at

    async def _is_bot_admin(self, uid: int) -> bool:
        if uid in self.settings.admin_id_set or uid in self.settings.owner_id_set:
            return True
        return uid in await self.mongo.get_extra_admins()

    async def _can_moderate(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
        chat = update.effective_chat
        user = update.effective_user
        if not chat or not user or chat.type not in ("group", "supergroup"):
            if update.message:
                await update.message.reply_text("This command can only be used in groups.")
            return False
        if await self._is_bot_admin(user.id):
            return True
        try:
            member = await context.bot.get_chat_member(chat.id, user.id)
            if member.status in ("administrator", "creator"):
                return True
        except Exception:
            pass
        if update.message:
            await update.message.reply_text("Sirf group admins ya Owner ye command use kar sakte hain.")
        return False

    async def _target_protected(self, chat_id: int, target_id: int, context: ContextTypes.DEFAULT_TYPE) -> bool:
        if await self._is_bot_admin(target_id):
            return True
        try:
            m = await context.bot.get_chat_member(chat_id, target_id)
            if m.status in ("administrator", "creator"):
                return True
        except Exception:
            pass
        return False

    def _extract_target(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> tuple[int | None, str]:
        msg = update.message
        if msg and msg.reply_to_message and msg.reply_to_message.from_user:
            u = msg.reply_to_message.from_user
            return u.id, (u.first_name or f"User {u.id}")
        if context.args and context.args[0].isdigit():
            uid = int(context.args[0])
            return uid, f"User {uid}"
        return None, ""

    # ---------- Core Moderation Commands ----------

    async def cmd_ban(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not await self._can_moderate(update, context):
            return
        chat = update.effective_chat
        tid, tname = self._extract_target(update, context)
        if not tid or not chat:
            await update.message.reply_text("Kisi message pe reply karke `/ban [reason]` ya `/ban <user_id>` use kar.")
            return
        if await self._target_protected(chat.id, tid, context):
            await update.message.reply_text("🚫 𝐀ᴄᴛɪᴏɴ 𝐃ᴇɴɪᴇᴅ — 𝐂ᴀɴɴᴏᴛ ʙᴀɴ ᴀ 𝐆ʀᴏᴜᴘ 𝐀ᴅᴍɪɴ.")
            return
        reason = " ".join(context.args[1:] if (not update.message.reply_to_message and len(context.args) > 1) else context.args).strip()
        try:
            await context.bot.ban_chat_member(chat_id=chat.id, user_id=tid)
            note = f"\n📝 Reason: {html.escape(reason)}" if reason else ""
            actor = update.effective_user
            by_str = f" 𝐁ʏ {_mention(actor.id, actor.first_name or 'Admin')}" if actor else ""
            await update.message.reply_text(
                f"🔨 {_mention(tid, tname)} 𝐇ᴀs 𝐁ᴇᴇɴ 𝐁ᴀɴɴᴇᴅ{by_str}.{note}",
                parse_mode=ParseMode.HTML,
            )
        except Exception as exc:
            await update.message.reply_text(f"❌ Ban fail hua (bot ko Admin Ban permission do): {str(exc)[:120]}")

    async def cmd_unban(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not await self._can_moderate(update, context):
            return
        chat = update.effective_chat
        tid, tname = self._extract_target(update, context)
        if not tid or not chat:
            await update.message.reply_text("Reply karke `/unban` ya `/unban <user_id>` use kar.")
            return
        try:
            await context.bot.unban_chat_member(chat_id=chat.id, user_id=tid, only_if_banned=True)
            actor = update.effective_user
            by_str = f" 𝐁ʏ {_mention(actor.id, actor.first_name or 'Admin')}" if actor else ""
            await update.message.reply_text(
                f"✅ {_mention(tid, tname)} 𝐇ᴀs 𝐁ᴇᴇɴ 𝐔ɴʙᴀɴɴᴇᴅ{by_str}.",
                parse_mode=ParseMode.HTML,
            )
        except Exception as exc:
            await update.message.reply_text(f"❌ Unban fail hua: {str(exc)[:120]}")

    async def cmd_kick(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not await self._can_moderate(update, context):
            return
        chat = update.effective_chat
        tid, tname = self._extract_target(update, context)
        if not tid or not chat:
            await update.message.reply_text("Reply karke `/kick` ya `/kick <user_id>` use kar.")
            return
        if await self._target_protected(chat.id, tid, context):
            await update.message.reply_text("🚫 𝐀ᴄᴛɪᴏɴ 𝐃ᴇɴɪᴇᴅ — 𝐂ᴀɴɴᴏᴛ ᴋɪᴄᴋ ᴀ 𝐆ʀᴏᴜᴘ 𝐀ᴅᴍɪɴ.")
            return
        try:
            await context.bot.ban_chat_member(chat_id=chat.id, user_id=tid)
            await context.bot.unban_chat_member(chat_id=chat.id, user_id=tid)
            actor = update.effective_user
            by_str = f" 𝐁ʏ {_mention(actor.id, actor.first_name or 'Admin')}" if actor else ""
            await update.message.reply_text(
                f"👢 {_mention(tid, tname)} 𝐇ᴀs 𝐁ᴇᴇɴ 𝐊ɪᴄᴋᴇᴅ{by_str}.",
                parse_mode=ParseMode.HTML,
            )
        except Exception as exc:
            await update.message.reply_text(f"❌ Kick fail hua: {str(exc)[:120]}")

    async def cmd_mute(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not await self._can_moderate(update, context):
            return
        chat = update.effective_chat
        tid, tname = self._extract_target(update, context)
        if not tid or not chat:
            await update.message.reply_text("Reply karke `/mute` (permanent) ya `/mute <minutes>` use kar.")
            return
        if await self._target_protected(chat.id, tid, context):
            await update.message.reply_text("🚫 𝐀ᴄᴛɪᴏɴ 𝐃ᴇɴɪᴇᴅ — 𝐂ᴀɴɴᴏᴛ ᴍᴜᴛᴇ ᴀ 𝐆ʀᴏᴜᴘ 𝐀ᴅᴍɪɴ.")
            return
        mins: int | None = None
        dur_arg = context.args[1] if (not update.message.reply_to_message and len(context.args) >= 2) else (context.args[0] if (update.message.reply_to_message and context.args) else "")
        if dur_arg.isdigit():
            mins = max(1, min(10080, int(dur_arg)))
        try:
            restrict_kwargs: dict = {
                "chat_id": chat.id,
                "user_id": tid,
                "permissions": ChatPermissions(can_send_messages=False),
            }
            if mins is not None:
                restrict_kwargs["until_date"] = datetime.now(timezone.utc) + timedelta(minutes=mins)
            await context.bot.restrict_chat_member(**restrict_kwargs)
            actor = update.effective_user
            by_str = f" 𝐁ʏ {_mention(actor.id, actor.first_name or 'Admin')}" if actor else ""
            if mins is not None:
                reply_line = f"🔇 {_mention(tid, tname)} 𝐇ᴀs 𝐁ᴇᴇɴ 𝐌ᴜᴛᴇᴅ 𝐅ᴏʀ {mins} 𝐌ɪɴᴜᴛᴇs{by_str}."
            else:
                reply_line = f"🔇 {_mention(tid, tname)} 𝐇ᴀs 𝐁ᴇᴇɴ 𝐌ᴜᴛᴇᴅ{by_str}."
            await update.message.reply_text(reply_line, parse_mode=ParseMode.HTML)
        except Exception as exc:
            await update.message.reply_text(f"❌ Mute fail hua (bot ko Restrict permission do): {str(exc)[:120]}")

    async def cmd_unmute(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not await self._can_moderate(update, context):
            return
        chat = update.effective_chat
        tid, tname = self._extract_target(update, context)
        if not tid or not chat:
            await update.message.reply_text("Reply karke `/unmute` ya `/unmute <user_id>` use kar.")
            return
        try:
            await context.bot.restrict_chat_member(
                chat_id=chat.id,
                user_id=tid,
                permissions=ChatPermissions(
                    can_send_messages=True,
                    can_send_audios=True,
                    can_send_documents=True,
                    can_send_photos=True,
                    can_send_videos=True,
                    can_send_video_notes=True,
                    can_send_voice_notes=True,
                    can_send_polls=True,
                    can_send_other_messages=True,
                    can_add_web_page_previews=True,
                ),
            )
            actor = update.effective_user
            by_str = f" 𝐁ʏ {_mention(actor.id, actor.first_name or 'Admin')}" if actor else ""
            await update.message.reply_text(
                f"🔊 {_mention(tid, tname)} 𝐇ᴀs 𝐁ᴇᴇɴ 𝐔ɴᴍᴜᴛᴇᴅ{by_str}.",
                parse_mode=ParseMode.HTML,
            )
        except Exception as exc:
            await update.message.reply_text(f"❌ Unmute fail hua: {str(exc)[:120]}")

    async def cmd_warn(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not await self._can_moderate(update, context):
            return
        chat = update.effective_chat
        tid, tname = self._extract_target(update, context)
        if not tid or not chat:
            await update.message.reply_text("Reply karke `/warn [reason]` use kar (3 warns = 1h auto-mute).")
            return
        if await self._target_protected(chat.id, tid, context):
            await update.message.reply_text("🚫 𝐀ᴄᴛɪᴏɴ 𝐃ᴇɴɪᴇᴅ — 𝐂ᴀɴɴᴏᴛ ᴡᴀʀɴ ᴀ 𝐆ʀᴏᴜᴘ 𝐀ᴅᴍɪɴ.")
            return
        res = await self.mongo.db.group_warns.find_one_and_update(
            {"chat_id": chat.id, "user_id": tid},
            {"$inc": {"count": 1}, "$set": {"updated_at": datetime.now(timezone.utc)}},
            upsert=True,
            return_document=True,
        )
        cnt = int((res or {}).get("count", 1))
        if cnt >= 3:
            await self.mongo.db.group_warns.update_one({"chat_id": chat.id, "user_id": tid}, {"$set": {"count": 0}})
            try:
                await context.bot.restrict_chat_member(
                    chat_id=chat.id,
                    user_id=tid,
                    permissions=ChatPermissions(can_send_messages=False),
                    until_date=datetime.now(timezone.utc) + timedelta(hours=1),
                )
            except Exception:
                pass
            await update.message.reply_text(
                f"⚠️ 3/3 𝐖ᴀʀɴɪɴɢꜱ — {_mention(tid, tname)} has been auto-muted for 1 hour.",
                parse_mode=ParseMode.HTML,
            )
            return
        await update.message.reply_text(
            f"⚠️ 𝐖ᴀʀɴɪɴɢ ({cnt}/3) — {_mention(tid, tname)} sambhal ja, 3 warns pe auto-mute lagega!",
            parse_mode=ParseMode.HTML,
        )

    async def cmd_unwarn(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not await self._can_moderate(update, context):
            return
        chat = update.effective_chat
        tid, tname = self._extract_target(update, context)
        if not tid or not chat:
            await update.message.reply_text("Reply karke `/unwarn` use kar.")
            return
        await self.mongo.db.group_warns.update_one({"chat_id": chat.id, "user_id": tid}, {"$set": {"count": 0}}, upsert=True)
        await update.message.reply_text(f"✅ {_mention(tid, tname)} ki saari warnings clear kar di!", parse_mode=ParseMode.HTML)

    async def cmd_pin(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not await self._can_moderate(update, context):
            return
        if not update.message.reply_to_message:
            await update.message.reply_text("Reply to a message with `/pin` to pin it.")
            return
        try:
            await update.message.reply_to_message.pin(disable_notification=False)
            await update.message.reply_text("📌 Message pinned.")
        except Exception as exc:
            await update.message.reply_text(f"❌ Pin fail hua: {str(exc)[:120]}")

    async def cmd_unpin(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not await self._can_moderate(update, context):
            return
        try:
            if update.message.reply_to_message:
                await update.message.reply_to_message.unpin()
            else:
                await context.bot.unpin_chat_message(chat_id=update.effective_chat.id)
            await update.message.reply_text("📌 Message unpinned.")
        except Exception as exc:
            await update.message.reply_text(f"❌ Unpin fail hua: {str(exc)[:120]}")

    async def cmd_del(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not await self._can_moderate(update, context):
            return
        if not update.message.reply_to_message:
            await update.message.reply_text("Reply to a message with `/del` to delete it.")
            return
        try:
            await update.message.reply_to_message.delete()
            await update.message.delete()
        except Exception as exc:
            await update.message.reply_text(f"❌ Delete fail hua: {str(exc)[:120]}")

    # ---------- Standard Basic Telegram Bot Utility Commands ----------

    async def cmd_id(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        if not msg or not update.effective_user or not update.effective_chat:
            return
        lines = [
            f"🆔 {stylize_ego('Your ID')}: `{update.effective_user.id}`",
            f"💬 {stylize_ego('Chat ID')}: `{update.effective_chat.id}`",
        ]
        if msg.reply_to_message and msg.reply_to_message.from_user:
            ru = msg.reply_to_message.from_user
            lines.append(f"👤 {stylize_ego('Replied User')}: {ru.first_name or '-'} (`{ru.id}`)")
        await msg.reply_text("\n".join(lines))

    async def cmd_ping(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user:
            return
        # Strictly Owner-only /ping
        if update.effective_user.id not in self.settings.owner_id_set:
            return
        t0 = time.monotonic()
        m = await update.message.reply_text("🏓 Pinging...")
        ms = int((time.monotonic() - t0) * 1000)
        up = int(time.monotonic() - self._started_at)
        hrs, rem = divmod(up, 3600)
        mins, secs = divmod(rem, 60)
        ok = await self.mongo.ping()
        await m.edit_text(
            f"🏓 𝐏ᴏɴɢ\n\n"
            f"⚡ Latency: {ms} ms\n"
            f"⏱ Uptime: {hrs}h {mins}m {secs}s\n"
            f"🗄 MongoDB: {'🟢 Connected' if ok else '🔴 Down'}\n\n"
            f"𝐌ʏ 𝐇ᴏᴍᴇ 🏡 = @OLIVIAxHOME"
        )

    async def cmd_rules(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_chat:
            return
        if update.effective_chat.type not in ("group", "supergroup"):
            await update.message.reply_text("Group rules are only available inside groups.")
            return
        grp = await self.mongo.db.groups.find_one({"chat_id": update.effective_chat.id}) or {}
        rules = grp.get("rules") or "1. Treat everyone with respect.\n2. No spam, scams, or unauthorized promotions.\n3. Keep the chat fun and within limits."
        await update.message.reply_text(f"📜 𝐆ʀᴏᴜᴘ 𝐑ᴜʟᴇs — {update.effective_chat.title or 'Group'}\n\n{rules}")

    async def cmd_setrules(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not await self._can_moderate(update, context):
            return
        text = " ".join(context.args).strip()
        if not text:
            await update.message.reply_text("Usage: `/setrules 1. No spam\\n2. Be respectful`")
            return
        await self.mongo.db.groups.update_one(
            {"chat_id": update.effective_chat.id},
            {"$set": {"rules": text[:1500]}},
            upsert=True,
        )
        await update.message.reply_text("✅ Group rules update ho gaye! `/rules` se check kar.")
