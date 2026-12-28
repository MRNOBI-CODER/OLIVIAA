"""Silent-fail-safe Telegram Log Group/Channel Logger (V8.2 Ultimate)."""

from __future__ import annotations

import html
import logging
from datetime import datetime, timezone

logger = logging.getLogger("olivia.tg_logger")


def _esc(val: object) -> str:
    return html.escape(str(val or ""))


def _mention(user_id: int, name: str) -> str:
    return f'<a href="tg://user?id={user_id}">{_esc(name or "User")}</a>'


class BotLogger:
    """Sends formatted live events to the configured LOG_GROUP_ID without ever crashing the bot."""

    def __init__(self, log_chat_id: int = 0, media_file_id: str = "", media_type: str = "photo") -> None:
        self.log_chat_id = int(log_chat_id or 0)
        self.media_file_id = (media_file_id or "").strip()
        self.media_type = (media_type or "photo").strip()

    @property
    def enabled(self) -> bool:
        return self.log_chat_id != 0

    def set_target(self, log_chat_id: int) -> None:
        self.log_chat_id = int(log_chat_id or 0)

    def set_media(self, file_id: str = "", media_type: str = "photo") -> None:
        self.media_file_id = (file_id or "").strip()
        self.media_type = (media_type or "photo").strip()

    async def send_raw(self, bot, text: str) -> bool:
        if not self.enabled or bot is None:
            return False
        if self.media_file_id and len(text) <= 1020:
            try:
                if self.media_type == "animation" and hasattr(bot, "send_animation"):
                    await bot.send_animation(
                        chat_id=self.log_chat_id,
                        animation=self.media_file_id,
                        caption=text,
                        parse_mode="HTML",
                    )
                    return True
                if self.media_type == "video" and hasattr(bot, "send_video"):
                    await bot.send_video(
                        chat_id=self.log_chat_id,
                        video=self.media_file_id,
                        caption=text,
                        parse_mode="HTML",
                    )
                    return True
                if hasattr(bot, "send_photo"):
                    await bot.send_photo(
                        chat_id=self.log_chat_id,
                        photo=self.media_file_id,
                        caption=text,
                        parse_mode="HTML",
                    )
                    return True
            except Exception as exc:
                logger.debug("Logger media send failed, falling back to text (%s): %s", self.log_chat_id, exc)
        try:
            await bot.send_message(
                chat_id=self.log_chat_id,
                text=text[:3900],
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
            return True
        except Exception as exc:
            logger.debug("Logger send skipped (chat_id=%s): %s", self.log_chat_id, exc)
            return False

    def _stamp(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    async def log_startup(self, bot, bot_username: str, version: str, db_ok: bool, gemini_keys: int, groq_keys: int) -> bool:
        msg = (
            f"<b>✅ OLIVIA Started — {_esc(version)}</b>\n"
            f"Bot: @{_esc(bot_username or 'unknown')}\n"
            f"MongoDB: {'Connected' if db_ok else 'Offline'}\n"
            f"AI Keys: Gemini {gemini_keys} | Groq {groq_keys}\n"
            f"Time: <code>{self._stamp()}</code>"
        )
        return await self.send_raw(bot, msg)

    async def log_new_user(self, bot, user_id: int, first_name: str, username: str = "") -> bool:
        uname = f"@{_esc(username.lstrip('@'))}" if username else "None"
        msg = (
            "<b>👤 New User Started Bot</b>\n"
            f"User: {_mention(user_id, first_name)}\n"
            f"Username: {uname}\n"
            f"ID: <code>{user_id}</code>\n"
            f"Time: <code>{self._stamp()}</code>"
        )
        return await self.send_raw(bot, msg)

    async def log_new_group(
        self,
        bot,
        chat_id: int,
        title: str,
        adder_id: int = 0,
        adder_name: str = "",
        invite_link: str = "",
    ) -> bool:
        adder = f"{_mention(adder_id, adder_name)} (<code>{adder_id}</code>)" if adder_id else "Unknown"
        link_line = (
            f'Link: <a href="{_esc(invite_link)}">Open Group</a> ({_esc(invite_link)})'
            if invite_link
            else "Link: Not available (make bot Admin with Invite permission for private group link)"
        )
        msg = (
            "<b>➕ Bot Added to Group</b>\n"
            f"Group: <b>{_esc(title or 'Unnamed')}</b>\n"
            f"Chat ID: <code>{chat_id}</code>\n"
            f"Added By: {adder}\n"
            f"{link_line}\n"
            f"Time: <code>{self._stamp()}</code>"
        )
        return await self.send_raw(bot, msg)

    async def log_removed_group(
        self,
        bot,
        chat_id: int,
        title: str,
        remover_id: int = 0,
        remover_name: str = "",
        status: str = "left",
    ) -> bool:
        remover = f"{_mention(remover_id, remover_name)} (<code>{remover_id}</code>)" if remover_id else "Unknown"
        msg = (
            f"<b>➖ Bot Removed from Group ({_esc(status.upper())})</b>\n"
            f"Group: <b>{_esc(title or 'Unnamed')}</b>\n"
            f"Chat ID: <code>{chat_id}</code>\n"
            f"By: {remover}\n"
            f"Time: <code>{self._stamp()}</code>"
        )
        return await self.send_raw(bot, msg)

    async def log_moderation(self, bot, action: str, chat_title: str, chat_id: int, actor: str, target: str, reason: str = "") -> bool:
        r_line = f"\nReason: {_esc(reason)}" if reason else ""
        msg = (
            f"<b>🛡 Moderation — {_esc(action.upper())}</b>\n"
            f"Group: <b>{_esc(chat_title)}</b> (<code>{chat_id}</code>)\n"
            f"By: {_esc(actor)}\n"
            f"Target: {_esc(target)}{r_line}\n"
            f"Time: <code>{self._stamp()}</code>"
        )
        return await self.send_raw(bot, msg)

    async def log_heist(self, bot, chat_id: int, status: str, detail: str) -> bool:
        msg = (
            f"<b>🏦 Vault Heist — {_esc(status.upper())}</b>\n"
            f"Chat ID: <code>{chat_id}</code>\n"
            f"Info: {_esc(detail)}\n"
            f"Time: <code>{self._stamp()}</code>"
        )
        return await self.send_raw(bot, msg)

    async def log_error(self, bot, context_label: str, error: Exception | str) -> bool:
        msg = (
            f"<b>🚨 Error Alert — {_esc(context_label)}</b>\n"
            f"<code>{_esc(str(error)[:1200])}</code>\n"
            f"Time: <code>{self._stamp()}</code>"
        )
        return await self.send_raw(bot, msg)
