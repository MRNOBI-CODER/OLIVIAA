"""Extra game, social (/marry, /divorce, /hug, /kiss), fun, sticker-pack, and owner/admin handlers (V6 Ultimate)."""

import asyncio
import html
import io
import logging
import random
import re
from datetime import datetime, timezone
from typing import Any

from telegram import InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from adapters.telegram.ui.card_maker import render_bounty_template_card, render_couple_card, render_showroom_card
from adapters.telegram.ui.effects import EFFECT_CONFETTI, EFFECT_FIRE, EFFECT_HEART, effect_kwargs
from adapters.telegram.ui.keyboards import _btn, make_cb, marry_kb, tod_kb
from adapters.telegram.ui.typography import fmt_cents, stylize_ego, title
from config.settings import Settings
from core.ai_router import AIRouter
from db.mongo import MongoManager
from modules.game.service import BOUNTY_MIN_CENTS, MAX_VEHICLES, GameService
from modules.stickers.service import StickerBrain

logger = logging.getLogger(__name__)

HUG_LINES = [
    "{a} gave {b} the warmest, tightest hug! 🤗❤️",
    "{a} wrapped {b} in a cozy hug! 🫂✨",
    "Aww! {a} gave {b} the sweetest hug ever! 💕🤗",
]

KISS_LINES = [
    "{a} sent {b} a sweet kiss! 😘❤️",
    "{a} kissed {b} — everyone is blushing! 💋✨",
    "{a} gave {b} an affectionate kiss! 😘💕",
]

MARRY_PROPOSAL_LINES = [
    "💍 𝐌ᴀʀʀɪᴀɢᴇ 𝐏ʀᴏᴘᴏsᴀʟ — 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪\n\n{a} has proposed marriage to {b}! ❤️✨\n\n{b}, do you accept this proposal? Choose below:",
    "💍 𝐖ᴇᴅᴅɪɴɢ 𝐏ʀᴏᴘᴏsᴀʟ — 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪\n\n{a} wants {b} to be their partner for life! 💕\n\n{b}, will you say yes or decline? 👇",
]


def mention_html(user_id: int, name: str) -> str:
    """Always creates a clickable Telegram user mention whether or not the user has a @username."""
    safe = html.escape((name or "").strip() or f"User {user_id}")
    return f'<a href="tg://user?id={user_id}">{safe}</a>'


def _parse_cents_arg(raw: str) -> int | None:
    try:
        val = float(raw.replace("$", "").strip())
        if val <= 0:
            return None
        return int(round(val * 100))
    except ValueError:
        return None


def _target_id_from_update(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int | None:
    msg = update.message
    if msg and msg.reply_to_message and msg.reply_to_message.from_user:
        return msg.reply_to_message.from_user.id
    if context.args and context.args[0].isdigit():
        return int(context.args[0])
    return None


class ExtraHandlers:
    def __init__(self, mongo: MongoManager, settings: Settings, router: AIRouter | None = None) -> None:
        self.mongo = mongo
        self.settings = settings
        self.router = router
        self.game = GameService(mongo.db)
        self.stickers = StickerBrain(mongo.db, router) if router else None

    def _is_owner(self, uid: int) -> bool:
        return uid in self.settings.owner_id_set

    async def _is_admin(self, uid: int) -> bool:
        if uid in self.settings.admin_id_set:
            return True
        return uid in await self.mongo.get_extra_admins()

    async def _game_allowed(self, update: Update) -> bool:
        global_game = await self.mongo.get_feature_flag("global_game_enabled", default=True)
        if not global_game:
            if update.message:
                await update.message.reply_text("Game Mode is currently disabled by the Bot Owner.")
            return False
        return True

    async def _resolve_target(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> tuple[int | None, str]:
        """Resolve target user by reply, text_mention, user_id, @username, or plain name (no @username needed!)."""
        msg = update.message
        if not msg:
            return None, ""
        if msg.reply_to_message and msg.reply_to_message.from_user and not msg.reply_to_message.from_user.is_bot:
            u = msg.reply_to_message.from_user
            return u.id, (u.first_name or f"User {u.id}")
        # Check Telegram text_mention entities (works for users without @username)
        for ent in (msg.entities or []):
            if getattr(ent, "type", "") == "text_mention" and getattr(ent, "user", None):
                u = ent.user
                if not u.is_bot:
                    return u.id, (u.first_name or f"User {u.id}")
        if not context.args:
            return None, ""
        raw = context.args[0].strip()
        if raw.isdigit():
            uid = int(raw)
            doc = await self.mongo.db.game_accounts.find_one({"user_id": uid}) or await self.mongo.db.users.find_one({"user_id": uid})
            name = (doc or {}).get("name") or (doc or {}).get("first_name") or f"User {uid}"
            return uid, str(name)
        q = raw.lstrip("@").strip()
        if not q:
            return None, ""
        rx = re.compile(f"^{re.escape(q)}", re.IGNORECASE)
        # Search by username or first_name in users & game_accounts
        udoc = await self.mongo.db.users.find_one({"$or": [{"username": rx}, {"first_name": rx}, {"name": rx}]})
        if udoc and udoc.get("user_id"):
            uid = int(udoc["user_id"])
            return uid, str(udoc.get("first_name") or udoc.get("name") or q)
        gdoc = await self.mongo.db.game_accounts.find_one({"name": rx})
        if gdoc and gdoc.get("user_id"):
            uid = int(gdoc["user_id"])
            return uid, str(gdoc.get("name") or q)
        return None, ""


    async def _send_with_item_media(
        self,
        message,
        item: dict[str, Any] | None,
        caption: str,
        effect_id: str | None = None,
    ) -> None:
        is_private = bool(message.chat and message.chat.type == "private")
        ek = effect_kwargs(effect_id, is_private) if effect_id else {}
        fid = (item or {}).get("media_file_id") or ""
        mtype = (item or {}).get("media_type") or "photo"
        if fid:
            try:
                if mtype == "animation":
                    await message.reply_animation(animation=fid, caption=caption, **ek)
                elif mtype == "video":
                    await message.reply_video(video=fid, caption=caption, **ek)
                else:
                    bot = message.get_bot()
                    card_bytes = None
                    if item and bot:
                        p_cents = int(item.get("price_cents", 0))
                        p_str = fmt_cents(p_cents) if p_cents > 0 else ""
                        s_str = fmt_cents(int(round(p_cents * 0.65))) if p_cents > 0 and item.get("category") in ("bikes", "cars") else ""
                        card_bytes = await render_showroom_card(
                            bot,
                            fid,
                            item_name=str(item.get("name") or "Collection Item"),
                            category=str(item.get("category") or "COLLECTION"),
                            price_str=p_str,
                            sell_str=s_str,
                        )
                    if card_bytes:
                        await message.reply_photo(photo=io.BytesIO(card_bytes), caption=caption, **ek)
                    else:
                        await message.reply_photo(photo=fid, caption=caption, **ek)
                return
            except Exception as exc:
                logger.debug("Item media send fallback (%s): %s", fid, exc)
        await message.reply_text(caption, **ek)

    async def _send_slot_media_html(
        self,
        message,
        slot: str,
        html_caption: str,
        reply_markup=None,
        effect_id: str | None = None,
    ) -> None:
        is_private = bool(message.chat and message.chat.type == "private")
        ek = effect_kwargs(effect_id, is_private) if effect_id else {}
        media = await self.mongo.get_media_slot(slot)
        target = (media or {}).get("file_id") or ""
        mtype = (media or {}).get("media_type") or "photo"
        if target:
            try:
                if mtype == "animation":
                    await message.reply_animation(
                        animation=target, caption=html_caption, parse_mode=ParseMode.HTML, reply_markup=reply_markup, **ek
                    )
                elif mtype == "video":
                    await message.reply_video(
                        video=target, caption=html_caption, parse_mode=ParseMode.HTML, reply_markup=reply_markup, **ek
                    )
                else:
                    await message.reply_photo(
                        photo=target, caption=html_caption, parse_mode=ParseMode.HTML, reply_markup=reply_markup, **ek
                    )
                return
            except Exception as exc:
                logger.debug("Social slot media '%s' fallback: %s", slot, exc)
        await message.reply_text(html_caption, parse_mode=ParseMode.HTML, reply_markup=reply_markup, **ek)

    async def _broadcast_auto_wanted(self, context: ContextTypes.DEFAULT_TYPE, event: dict[str, Any]) -> None:
        """Broadcast 🚨 AUTO WANTED ALERT poster with criminal's DP & prize to ALL groups and ALL DM users."""
        uid = int(event["user_id"])
        name = event.get("name") or f"User {uid}"
        prize_str = fmt_cents(int(event["prize_cents"]))
        caption = (
            "🚨 <b>𝐀ᴜᴛᴏ 𝐖ᴀɴᴛᴇᴅ 𝐀ʟᴇʀᴛ — 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪</b> 🚨\n\n"
            f"☠ <b>𝐌ᴏsᴛ 𝐖ᴀɴᴛᴇᴅ:</b> {mention_html(uid, name)} (<code>{uid}</code>)\n"
            f"🔫 𝐊ɪʟʟs: {event.get('kills', 0)} | 💸 𝐑ᴏʙs: {event.get('robs', 0)} | 🔥 𝐂ʀɪᴍᴇ 𝐒ᴄᴏʀᴇ: {event.get('crime_score', 0)}\n"
            f"💰 𝐑ᴇᴡᴀʀᴅ 𝐏ʀɪᴢᴇ: <b>{prize_str}</b>\n\n"
            "Eliminate or rob this target via <code>/kill</code> or <code>/rob</code> to claim the full bounty! 🔥"
        )

        dp_file_id: str | None = None
        try:
            photos = await context.bot.get_user_profile_photos(uid, limit=1)
            if photos and photos.photos and photos.photos[0]:
                dp_file_id = photos.photos[0][-1].file_id
        except Exception as exc:
            logger.debug("Could not fetch profile photo for wanted user %s: %s", uid, exc)

        grp_docs = await self.mongo.db.groups.find().to_list(length=500)
        usr_docs = await self.mongo.db.users.find({"proactive_opt_out": {"$ne": True}}).to_list(length=1000)
        targets = list(dict.fromkeys([d["chat_id"] for d in grp_docs] + [d["user_id"] for d in usr_docs]))

        for cid in targets:
            try:
                if dp_file_id:
                    await context.bot.send_photo(chat_id=cid, photo=dp_file_id, caption=caption, parse_mode=ParseMode.HTML)
                else:
                    await context.bot.send_message(chat_id=cid, text=caption, parse_mode=ParseMode.HTML)
            except Exception:
                pass


    async def _broadcast_global_bounty(
        self,
        context: ContextTypes.DEFAULT_TYPE,
        target_id: int,
        target_name: str,
        target_username: str,
        amount_cents: int,
        creator_id: int,
        creator_name: str,
    ) -> None:
        """Broadcast a Global Bounty Contract Card (with target live PFP) to ALL groups and ALL DM users."""
        amt_str = fmt_cents(amount_cents)
        uname_line = f"@{html.escape(target_username.lstrip('@'))}" if target_username else "None"
        caption = (
            f"<b>{stylize_ego('GLOBAL BOUNTY CONTRACT')}</b> — 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"<b>Target:</b> {mention_html(target_id, target_name)}\n"
            f"<b>Username:</b> {uname_line}  •  <b>ID:</b> <code>{target_id}</code>\n"
            f"<b>Reward:</b> <b>{amt_str}</b> <i>(Wallet Payout)</i>\n"
            f"<b>Placed By:</b> {mention_html(creator_id, creator_name)}\n"
            f"<b>Validity:</b> 24 Hours\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "<i>Eliminate this target via <code>/kill</code> to claim the full bounty.</i>"
        )

        card_bytes = await render_bounty_template_card(
            context.bot,
            self.mongo,
            target_id=target_id,
            target_name=target_name,
        )

        grp_docs = await self.mongo.db.groups.find().to_list(length=500)
        usr_docs = await self.mongo.db.users.find({"proactive_opt_out": {"$ne": True}}).to_list(length=1000)
        targets = list(dict.fromkeys([d["chat_id"] for d in grp_docs] + [d["user_id"] for d in usr_docs]))

        cached_fid: str | None = None
        for cid in targets:
            try:
                if cached_fid:
                    await context.bot.send_photo(chat_id=cid, photo=cached_fid, caption=caption, parse_mode=ParseMode.HTML)
                elif card_bytes:
                    sent = await context.bot.send_photo(
                        chat_id=cid, photo=io.BytesIO(card_bytes), caption=caption, parse_mode=ParseMode.HTML
                    )
                    if sent and sent.photo:
                        cached_fid = sent.photo[-1].file_id
                else:
                    await context.bot.send_message(chat_id=cid, text=caption, parse_mode=ParseMode.HTML)
            except Exception:
                pass

    # ---------- Social Commands (/marry, /divorce, /hug, /kiss) ----------

    async def cmd_marry(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        proposer = update.effective_user
        if not msg or not proposer:
            return
        if not msg.reply_to_message or not msg.reply_to_message.from_user:
            await msg.reply_text("Reply to a user's message with `/marry` to send a marriage proposal. 💍")
            return
        target = msg.reply_to_message.from_user
        if target.id == proposer.id:
            await msg.reply_text("You cannot marry yourself.")
            return
        if target.is_bot:
            await msg.reply_text("You cannot marry a bot. Reply to a real user to propose! 😏")
            return

        p_doc = await self.mongo.db.users.find_one({"user_id": proposer.id}) or {}
        t_doc = await self.mongo.db.users.find_one({"user_id": target.id}) or {}
        if p_doc.get("partner_id"):
            await msg.reply_text(f"You are already married to {p_doc.get('partner_name', 'someone')}. Use `/divorce` first.")
            return
        if t_doc.get("partner_id"):
            await msg.reply_text(f"{target.first_name or 'This user'} is already married. 💔")
            return

        p_name = proposer.first_name or "User"
        t_name = target.first_name or "User"
        tag_a = mention_html(proposer.id, p_name)
        tag_b = mention_html(target.id, t_name)
        caption = random.choice(MARRY_PROPOSAL_LINES).format(a=tag_a, b=tag_b)
        kb = marry_kb(target.id, proposer.id)
        is_private = bool(msg.chat and msg.chat.type == "private")
        card_bytes = await render_couple_card(
            context.bot, self.mongo, "marry", proposer.id, p_name, target.id, t_name
        )
        if card_bytes:
            try:
                buf = io.BytesIO(card_bytes)
                buf.name = "marry_card.jpg"
                await msg.reply_photo(
                    photo=buf,
                    caption=caption,
                    parse_mode=ParseMode.HTML,
                    reply_markup=kb,
                    **effect_kwargs(EFFECT_HEART, is_private),
                )
                return
            except Exception as exc:
                logger.warning("Marry composite photo send failed (%s), falling back.", exc)
        await self._send_slot_media_html(
            msg,
            slot="marry_media",
            html_caption=caption,
            reply_markup=kb,
            effect_id=EFFECT_HEART,
        )

    async def cmd_divorce(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        user = update.effective_user
        if not msg or not user:
            return
        u_doc = await self.mongo.db.users.find_one({"user_id": user.id}) or {}
        partner_id = u_doc.get("partner_id")
        if not partner_id:
            await msg.reply_text("You are currently single.")
            return
        partner_name = u_doc.get("partner_name") or f"User {partner_id}"
        await self.mongo.db.users.update_one(
            {"user_id": user.id},
            {"$unset": {"partner_id": "", "partner_name": "", "married_at": ""}},
        )
        await self.mongo.db.users.update_one(
            {"user_id": int(partner_id)},
            {"$unset": {"partner_id": "", "partner_name": "", "married_at": ""}},
        )
        u_name = user.first_name or "User"
        tag_a = mention_html(user.id, u_name)
        tag_b = mention_html(int(partner_id), partner_name)
        caption = f"💔 𝐃ɪᴠᴏʀᴄᴇ 𝐂ᴏɴғɪʀᴍᴇᴅ — 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪\n\n{tag_a} and {tag_b} are now officially divorced. 🕊"
        card_bytes = await render_couple_card(
            context.bot, self.mongo, "divorce", user.id, u_name, int(partner_id), partner_name
        )
        if card_bytes:
            try:
                buf = io.BytesIO(card_bytes)
                buf.name = "divorce_card.jpg"
                await msg.reply_photo(photo=buf, caption=caption, parse_mode=ParseMode.HTML)
                return
            except Exception as exc:
                logger.warning("Divorce composite photo send failed (%s), falling back.", exc)
        await self._send_slot_media_html(msg, slot="divorce_media", html_caption=caption)

    async def cmd_hug(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        sender = update.effective_user
        if not msg or not sender:
            return
        if not msg.reply_to_message or not msg.reply_to_message.from_user:
            await msg.reply_text("Reply to a user's message with `/hug` to send a warm hug. 🤗")
            return
        target = msg.reply_to_message.from_user
        if target.id == sender.id:
            await msg.reply_text("Sending you a warm virtual hug! 🤗")
            return
        tag_a = mention_html(sender.id, sender.first_name or "User")
        tag_b = mention_html(target.id, target.first_name or "User")
        caption = random.choice(HUG_LINES).format(a=tag_a, b=tag_b)
        await self._send_slot_media_html(msg, slot="hug_media", html_caption=caption, effect_id=EFFECT_HEART)

    async def cmd_kiss(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        sender = update.effective_user
        if not msg or not sender:
            return
        if not msg.reply_to_message or not msg.reply_to_message.from_user:
            await msg.reply_text("Reply to a user's message with `/kiss` to send a kiss. 😘")
            return
        target = msg.reply_to_message.from_user
        if target.id == sender.id:
            await msg.reply_text("You cannot use `/kiss` on yourself.")
            return
        tag_a = mention_html(sender.id, sender.first_name or "User")
        tag_b = mention_html(target.id, target.first_name or "User")
        caption = random.choice(KISS_LINES).format(a=tag_a, b=tag_b)
        await self._send_slot_media_html(msg, slot="kiss_media", html_caption=caption, effect_id=EFFECT_HEART)

    # ---------- Game Commands ----------

    async def cmd_balance(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not await self._game_allowed(update):
            return
        msg = update.message
        target_user = None
        target_id = update.effective_user.id
        target_name = update.effective_user.first_name or "User"

        res_id, res_name = await self._resolve_target(update, context)
        if res_id:
            target_id, target_name = res_id, res_name

        acc = await self.game.get_or_create_account(target_id, target_name)
        display_name = acc.get("name") or target_name
        wallet_str = fmt_cents(acc.get("wallet_cents", 0))
        bank_str = fmt_cents(acc.get("bank_cents", 0)) if acc.get("bank_opened") else "Not Opened (Use /bank)"
        net_str = fmt_cents(acc.get("wallet_cents", 0) + acc.get("bank_cents", 0))
        status_str = "☠️ Dead (Use /revive)" if acc.get("is_dead") else "✅ Alive"
        uid_btn = update.effective_user.id
        kb = InlineKeyboardMarkup([
            [
                _btn("🏦 𝐁ᴀɴᴋ", callback_data=make_cb(uid_btn, "bank"), style="primary"),
                _btn("🛒 𝐒ʜᴏᴘ", callback_data=make_cb(uid_btn, "shop", "protection"), style="success"),
            ],
            [
                _btn("🚘 𝐆ᴀʀᴀɢᴇ", callback_data=make_cb(uid_btn, "garage")),
                _btn("🕹️ 𝐀ʀᴄᴀᴅᴇ", callback_data="arc:hub"),
            ],
        ])
        await msg.reply_text(
            f"💳 <b>{stylize_ego('ACCOUNT BALANCE')}</b> — {mention_html(target_id, display_name)}\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"• <b>Wallet:</b> {wallet_str}\n"
            f"• <b>Bank:</b> {bank_str}\n"
            f"• <b>Net Worth:</b> <b>{net_str}</b>\n"
            f"• <b>Record:</b> {acc.get('kills', 0)} Kills  |  {acc.get('robs', 0)} Robs\n"
            f"• <b>Status:</b> {status_str}",
            parse_mode=ParseMode.HTML,
            reply_markup=kb,
        )

    async def cmd_deposit(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not await self._game_allowed(update):
            return
        if not context.args:
            await update.message.reply_text("Usage: /deposit <amount>")
            return
        cents = _parse_cents_arg(context.args[0])
        if cents is None:
            await update.message.reply_text("Valid positive amount daal. Example: /deposit 100")
            return
        _, msg = await self.game.deposit(update.effective_user.id, cents)
        await update.message.reply_text(msg)

    async def cmd_withdraw(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not await self._game_allowed(update):
            return
        if not context.args:
            await update.message.reply_text("Usage: /withdraw <amount>")
            return
        cents = _parse_cents_arg(context.args[0])
        if cents is None:
            await update.message.reply_text("Valid positive amount daal. Example: /withdraw 100")
            return
        _, msg = await self.game.withdraw(update.effective_user.id, cents)
        await update.message.reply_text(msg)

    async def cmd_give(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not await self._game_allowed(update):
            return
        target, _ = await self._resolve_target(update, context)
        if not target or not context.args:
            await update.message.reply_text("Usage: Reply with `/give <amount>` or use `/give <user_id> <amount>` (9.8% transfer tax applies).")
            return
        amt_str = context.args[1] if (update.message.reply_to_message is None and len(context.args) >= 2) else context.args[0]
        cents = _parse_cents_arg(amt_str)
        if cents is None:
            await update.message.reply_text("Valid positive amount daal.")
            return
        _, msg = await self.game.give_money(update.effective_user.id, target, cents)
        await update.message.reply_text(msg)

    async def cmd_gift(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not await self._game_allowed(update):
            return
        target, _ = await self._resolve_target(update, context)
        if not target or not context.args:
            await update.message.reply_text(
                "Reply karke `/gift <item_id>` ya `/gift <user_id> <item_id>` use kar!\n"
                "Bikes, Cars aur Gift items sab gift kar sakte ho — apni IDs `/garage` ya `/inventory` mein dekho."
            )
            return
        item_id = context.args[1] if (update.message.reply_to_message is None and len(context.args) >= 2) else context.args[0]
        ok, msg, item = await self.game.gift_item_or_vehicle(update.effective_user.id, target, item_id.strip())
        if ok:
            await self._send_with_item_media(update.message, item, msg, effect_id=EFFECT_HEART)
        else:
            await update.message.reply_text(msg)

    async def cmd_sell(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not await self._game_allowed(update):
            return
        if not context.args:
            await update.message.reply_text("Usage: `/sell <item_id>` — Apni Bike/Car 65% price pe wapas bech! IDs `/garage` mein dekho.")
            return
        _, msg = await self.game.sell_vehicle(update.effective_user.id, context.args[0].strip())
        await update.message.reply_text(msg)

    async def cmd_rob(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not await self._game_allowed(update):
            return
        target, _ = await self._resolve_target(update, context)
        if not target:
            await update.message.reply_text(
                "💸 𝐑ᴏʙ 𝐔ꜱᴀɢᴇ\n\nReply to a user with `/rob <amount>` (or `/rob <user_id> <amount>`).\n"
                "Minimum: $150.00 | Max: No Limit | Tax: 9.8%"
            )
            return
        requested_cents: int | None = None
        if update.message.reply_to_message and context.args:
            requested_cents = _parse_cents_arg(context.args[0])
        elif not update.message.reply_to_message and len(context.args) >= 2:
            requested_cents = _parse_cents_arg(context.args[1])

        if requested_cents is None:
            await update.message.reply_text(
                "⚠️ Please enter an amount! Example: `/rob 150` (Minimum: $150.00, no max limit)."
            )
            return
        if requested_cents < 15_000:
            await update.message.reply_text("⚠️ Minimum rob amount is **$150.00** (no max limit).")
            return

        _, msg, wanted_event = await self.game.rob_user(
            update.effective_user.id,
            target,
            requested_cents=requested_cents,
            attacker_name=update.effective_user.first_name or "",
        )
        await update.message.reply_text(msg)
        if wanted_event:
            asyncio.create_task(self._broadcast_auto_wanted(context, wanted_event))

    async def cmd_kill(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not await self._game_allowed(update):
            return
        target, _ = await self._resolve_target(update, context)
        if not target:
            await update.message.reply_text("Reply to a user with `/kill` or use `/kill <user_id>` (zero cooldown!).")
            return
        ok, msg, wanted_event = await self.game.kill_user(
            update.effective_user.id,
            target,
            killer_name=update.effective_user.first_name or "",
        )
        is_private = update.effective_chat.type == "private" if update.effective_chat else False
        await update.message.reply_text(msg, **(effect_kwargs(EFFECT_FIRE, is_private) if ok else {}))
        if wanted_event:
            asyncio.create_task(self._broadcast_auto_wanted(context, wanted_event))

    async def cmd_wanted(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not await self._game_allowed(update):
            return
        current = await self.game.get_current_auto_wanted()
        top = await self.game.get_rankings("wanted", limit=5)
        board = "\n".join(
            f"{i}. {mention_html(int(r['user_id']), str(r.get('name') or r['user_id']))} — {r.get('crime_score', 0)} crimes ({r.get('kills', 0)}K/{r.get('robs', 0)}R)"
            for i, r in enumerate(top, 1)
        ) or "No criminal records logged yet."

        if current:
            uid = int(current["user_id"])
            text = (
                "🚨 <b>𝐀ᴜᴛᴏ 𝐖ᴀɴᴛᴇᴅ — 𝐋ɪᴠᴇ 𝐓ᴀʀɢᴇᴛ</b> 🚨\n\n"
                f"☠ Criminal: {mention_html(uid, str(current.get('name') or uid))} (<code>{uid}</code>)\n"
                f"🔥 Crime Score: {current.get('crime_score', 0)} ({current.get('kills', 0)} kills, {current.get('robs', 0)} robs)\n"
                f"💰 Prize: <b>{fmt_cents(current.get('auto_wanted_prize_cents', 0))}</b>\n"
                "Use <code>/kill</code> or <code>/rob</code> on the target to claim the reward!\n\n"
                f"📋 <b>Top Criminals:</b>\n{board}"
            )
            try:
                photos = await context.bot.get_user_profile_photos(uid, limit=1)
                if photos and photos.photos and photos.photos[0]:
                    await update.message.reply_photo(photo=photos.photos[0][-1].file_id, caption=text, parse_mode=ParseMode.HTML)
                    return
            except Exception:
                pass
            await update.message.reply_text(text, parse_mode=ParseMode.HTML)
            return

        await update.message.reply_text(
            "🚨 <b>𝐀ᴜᴛᴏ 𝐖ᴀɴᴛᴇᴅ 𝐁ᴏᴀʀᴅ</b>\n\n"
            "No active Auto-Wanted target right now. Auto-Wanted triggers at 3+ combined kills &amp; robberies (Reward: $1,000–$5,000).\n\n"
            f"📋 <b>Top Criminals:</b>\n{board}",
            parse_mode=ParseMode.HTML,
        )

    async def cmd_revive(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not await self._game_allowed(update):
            return
        _, msg, _ = await self.game.buy_item(update.effective_user.id, "revive")
        await update.message.reply_text(msg)

    async def cmd_protect(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not await self._game_allowed(update):
            return
        plan = context.args[0] if context.args else "24"
        item_id = "prot_48h" if "48" in plan else "prot_24h"
        _, msg, _ = await self.game.buy_item(update.effective_user.id, item_id)
        await update.message.reply_text(msg)

    async def cmd_bounty(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not await self._game_allowed(update):
            return
        msg = update.message
        uid = update.effective_user.id
        target_id, target_name = await self._resolve_target(update, context)

        # No target provided -> Show clean Global Active Bounties Board
        if not target_id:
            now = datetime.now(timezone.utc)
            active = await self.mongo.db.bounties.find(
                {"status": "active", "expires_at": {"$gt": now}}
            ).sort("amount_cents", -1).limit(8).to_list(length=8)
            rows = []
            for idx, b in enumerate(active, 1):
                tid = int(b["target_id"])
                acc = await self.mongo.db.game_accounts.find_one({"user_id": tid})
                tname = str((acc or {}).get("name") or f"User {tid}")
                exp = b.get("expires_at")
                hrs_left = max(1, int((exp.replace(tzinfo=timezone.utc) - now).total_seconds() // 3600)) if exp else 24
                rows.append(f"{idx}. {mention_html(tid, tname)} — <b>{fmt_cents(int(b['amount_cents']))}</b> <i>({hrs_left}h left)</i>")
            board_txt = "\n".join(rows) if rows else "<i>No active bounty contracts right now.</i>"
            kb = InlineKeyboardMarkup([
                [
                    _btn("🚨 𝐀ᴜᴛᴏ 𝐖ᴀɴᴛᴇᴅ", callback_data=make_cb(uid, "wanted_info"), style="danger"),
                    _btn("🏆 𝐋ᴇᴀᴅᴇʀʙᴏᴀʀᴅ", callback_data=make_cb(uid, "rank", "wealth"), style="primary"),
                ],
                [_btn("🎮 𝐆ᴀᴍᴇ 𝐂ᴇɴᴛᴇʀ", callback_data=make_cb(uid, "game"))],
            ])
            await msg.reply_text(
                f"🎯 <b>{stylize_ego('GLOBAL BOUNTY BOARD')}</b> — 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪\n"
                "━━━━━━━━━━━━━━━━━━\n"
                f"{board_txt}\n"
                "━━━━━━━━━━━━━━━━━━\n"
                "<b>How to Place a Global Contract:</b>\n"
                "• Reply with <code>/bounty</code> <i>(auto $1,000)</i> or <code>/bounty 2500</code>\n"
                "• Or <code>/bounty @username 1500</code> / <code>/bounty user_id 1500</code>\n"
                "<i>Deducted from Wallet • 24h auto-refund if unclaimed.</i>",
                parse_mode=ParseMode.HTML,
                reply_markup=kb,
            )
            return

        # Determine amount: auto $1,000 (BOUNTY_MIN_CENTS) if omitted!
        cents = BOUNTY_MIN_CENTS
        if msg.reply_to_message:
            if context.args:
                parsed = _parse_cents_arg(context.args[0])
                if parsed is None:
                    await msg.reply_text("Please enter a valid positive amount (minimum $1,000).")
                    return
                cents = parsed
        else:
            if len(context.args) >= 2:
                parsed = _parse_cents_arg(context.args[1])
                if parsed is None:
                    await msg.reply_text("Please enter a valid positive amount (minimum $1,000).")
                    return
                cents = parsed

        ok, res_msg = await self.game.create_bounty(uid, target_id, cents)
        if not ok:
            await msg.reply_text(f"⚠️ {res_msg}")
            return

        # Resolve target username for Global Bounty Card
        target_username = ""
        if msg.reply_to_message and msg.reply_to_message.from_user and msg.reply_to_message.from_user.id == target_id:
            target_username = msg.reply_to_message.from_user.username or ""
        if not target_username:
            udoc = await self.mongo.db.users.find_one({"user_id": target_id})
            target_username = str((udoc or {}).get("username") or "")

        is_private = bool(update.effective_chat and update.effective_chat.type == "private")
        await msg.reply_text(
            f"🎯 <b>{stylize_ego('GLOBAL BOUNTY PLACED')}</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"• <b>Target:</b> {mention_html(target_id, target_name)}\n"
            f"• <b>Reward:</b> <b>{fmt_cents(cents)}</b> (24h Valid)\n"
            f"• <b>Broadcast:</b> Alerting all groups &amp; players globally.",
            parse_mode=ParseMode.HTML,
            **effect_kwargs(EFFECT_FIRE, is_private),
        )
        asyncio.create_task(
            self._broadcast_global_bounty(
                context=context,
                target_id=target_id,
                target_name=target_name,
                target_username=target_username,
                amount_cents=cents,
                creator_id=uid,
                creator_name=update.effective_user.first_name or "Player",
            )
        )

    async def cmd_lottery(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not await self._game_allowed(update):
            return
        _, msg = await self.game.buy_lottery_ticket(update.effective_user.id)
        is_private = update.effective_chat.type == "private" if update.effective_chat else False
        kw = effect_kwargs(EFFECT_CONFETTI, is_private) if "JACKPOT" in msg else {}
        await update.message.reply_text(msg, **kw)

    async def cmd_stats(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not await self._game_allowed(update):
            return
        u = update.effective_user
        acc = await self.game.get_or_create_account(u.id, u.first_name or "")
        wanted_tag = (
            f"Auto Wanted ({fmt_cents(acc.get('auto_wanted_prize_cents', 0))})"
            if acc.get("auto_wanted")
            else "Clean"
        )
        bank_str = fmt_cents(acc["bank_cents"]) if acc.get("bank_opened") else "Closed (/bank)"
        kb = InlineKeyboardMarkup([
            [
                _btn("🏦 𝐁ᴀɴᴋ", callback_data=make_cb(u.id, "bank"), style="primary"),
                _btn("🚘 𝐆ᴀʀᴀɢᴇ", callback_data=make_cb(u.id, "garage"), style="success"),
            ],
            [
                _btn("🕹️ 𝐀ʀᴄᴀᴅᴇ", callback_data="arc:hub"),
                _btn("🏆 𝐋ᴇᴀᴅᴇʀʙᴏᴀʀᴅ", callback_data=make_cb(u.id, "rank", "wealth")),
            ],
        ])
        await update.message.reply_text(
            f"📊 <b>{stylize_ego('PLAYER STATS')}</b> — {mention_html(u.id, u.first_name or 'Player')}\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"• <b>Wallet:</b> {fmt_cents(acc['wallet_cents'])}\n"
            f"• <b>Bank:</b> {bank_str}\n"
            f"• <b>Combat:</b> {acc['kills']} Kills  |  {acc.get('robs', 0)} Robs  |  {acc['kill_streak']} Streak  |  {acc['deaths']} Deaths\n"
            f"• <b>Status:</b> {wanted_tag}\n"
            f"• <b>Progress:</b> {acc.get('quiz_wins', 0)} Quiz Wins  |  Garage {len(acc.get('vehicles', []))}/{MAX_VEHICLES}",
            parse_mode=ParseMode.HTML,
            reply_markup=kb,
        )

    async def cmd_inventory(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not await self._game_allowed(update):
            return
        u = update.effective_user
        acc = await self.game.get_or_create_account(u.id)
        inv = {k: v for k, v in acc.get("inventory", {}).items() if v > 0}
        lines = []
        for k, v in inv.items():
            it = await self.game.get_catalog_item(k)
            label = html.escape(str(it["name"] if it else k))
            lines.append(f"• {label} — <code>{html.escape(str(k))}</code>  (x{v})")
        body = "\n".join(lines) or "<i>Your inventory is empty. Browse Shop to purchase items.</i>"
        kb = InlineKeyboardMarkup([
            [
                _btn("🛒 𝐎ᴘᴇɴ 𝐒ʜᴏᴘ", callback_data=make_cb(u.id, "shop", "protection"), style="success"),
                _btn("🚘 𝐆ᴀʀᴀɢᴇ", callback_data=make_cb(u.id, "garage"), style="primary"),
            ],
            [
                _btn("🎁 𝐆ɪғᴛ 𝐕ᴀᴜʟᴛ", callback_data=make_cb(u.id, "vault")),
                _btn("🎮 𝐆ᴀᴍᴇ 𝐂ᴇɴᴛᴇʀ", callback_data=make_cb(u.id, "game")),
            ],
        ])
        await update.message.reply_text(
            f"🎒 <b>{stylize_ego('INVENTORY')}</b> — {mention_html(u.id, u.first_name or 'Player')}\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"{body}\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "<i>Gift an item: reply with <code>/gift &lt;item_id&gt;</code></i>",
            parse_mode=ParseMode.HTML,
            reply_markup=kb,
        )

    async def cmd_garage(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not await self._game_allowed(update):
            return
        u = update.effective_user
        acc = await self.game.get_or_create_account(u.id)
        vehs = acc.get("vehicles", [])
        bikes = [v for v in vehs if v.get("category") == "bikes" or str(v.get("id", "")).startswith("bike_")]
        cars = [v for v in vehs if v not in bikes]
        b_txt = "\n".join(
            f"  › {html.escape(str(v['name']))} — <code>{html.escape(str(v.get('id', '-')))}</code>"
            for v in bikes
        ) or "  <i>None owned</i>"
        c_txt = "\n".join(
            f"  › {html.escape(str(v['name']))} — <code>{html.escape(str(v.get('id', '-')))}</code>"
            for v in cars
        ) or "  <i>None owned</i>"
        kb = InlineKeyboardMarkup([
            [
                _btn("🏍 𝐁ᴜʏ 𝐁ɪᴋᴇs", callback_data=make_cb(u.id, "shop", "bikes"), style="primary"),
                _btn("🚘 𝐁ᴜʏ 𝐂ᴀʀs", callback_data=make_cb(u.id, "shop", "cars"), style="success"),
            ],
            [
                _btn("🎒 𝐈ɴᴠᴇɴᴛᴏʀʏ", callback_data=make_cb(u.id, "inventory")),
                _btn("🎮 𝐆ᴀᴍᴇ 𝐂ᴇɴᴛᴇʀ", callback_data=make_cb(u.id, "game")),
            ],
        ])
        await update.message.reply_text(
            f"🚘 <b>{stylize_ego('SHOWROOM GARAGE')}</b> ({len(vehs)}/{MAX_VEHICLES}) — {mention_html(u.id, u.first_name or 'Player')}\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"<b>{stylize_ego('Bikes')} ({len(bikes)}):</b>\n{b_txt}\n\n"
            f"<b>{stylize_ego('Cars')} ({len(cars)}):</b>\n{c_txt}\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "<i>Gift: reply with <code>/gift &lt;id&gt;</code>  •  Sell (65%): <code>/sell &lt;id&gt;</code></i>",
            parse_mode=ParseMode.HTML,
            reply_markup=kb,
        )

    async def cmd_vault(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not await self._game_allowed(update):
            return
        u = update.effective_user
        acc = await self.game.get_or_create_account(u.id)
        vault = {k: v for k, v in acc.get("gift_vault", {}).items() if v > 0}
        lines = []
        for k, v in vault.items():
            it = await self.game.get_catalog_item(k)
            label = html.escape(str(it["name"] if it else k))
            lines.append(f"• {label} — <code>{html.escape(str(k))}</code>  (x{v})")
        body = "\n".join(lines) or "<i>Your Gift Vault is empty.</i>"
        kb = InlineKeyboardMarkup([
            [
                _btn("🛒 𝐆ɪғᴛ 𝐒ʜᴏᴘ", callback_data=make_cb(u.id, "shop", "gifts"), style="success"),
                _btn("🎒 𝐈ɴᴠᴇɴᴛᴏʀʏ", callback_data=make_cb(u.id, "inventory"), style="primary"),
            ],
            [_btn("🎮 𝐆ᴀᴍᴇ 𝐂ᴇɴᴛᴇʀ", callback_data=make_cb(u.id, "game"))],
        ])
        await update.message.reply_text(
            f"🎁 <b>{stylize_ego('GIFT VAULT')}</b> — {mention_html(u.id, u.first_name or 'Player')}\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"{body}",
            parse_mode=ParseMode.HTML,
            reply_markup=kb,
        )

    # ---------- Owner Shop Catalog Commands (/additem, /delitem, /setitempic) ----------

    async def cmd_additem(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        if not msg or not update.effective_user or not self._is_owner(update.effective_user.id):
            return
        if not context.args or len(context.args) < 3:
            await msg.reply_text(
                "Usage: `/additem <bikes|cars|gifts|protection> <price> <Item Name>`\n"
                "Example: `/additem bikes 5500 Ducati Panigale V4`\n"
                "Tip: Kisi Photo/GIF pe reply karke likhoge toh pic bhi saath mein attach ho jayegi!"
            )
            return
        cat = context.args[0]
        price_cents = _parse_cents_arg(context.args[1])
        if price_cents is None:
            await msg.reply_text("Valid positive price daal! Example: `5500`")
            return
        name = " ".join(context.args[2:]).strip()
        fid, mtype = "", "photo"
        reply = msg.reply_to_message
        if reply:
            if reply.photo:
                fid, mtype = reply.photo[-1].file_id, "photo"
            elif reply.animation:
                fid, mtype = reply.animation.file_id, "animation"
            elif reply.video:
                fid, mtype = reply.video.file_id, "video"
        _, res_msg, _ = await self.game.add_catalog_item(cat, name, price_cents, media_file_id=fid, media_type=mtype)
        await msg.reply_text(res_msg + ("\n🖼 Custom pic attached!" if fid else "\nPic add karne ke liye `/setitempic <item_id>` pe reply kar!"))

    async def cmd_delitem(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        if not msg or not update.effective_user or not self._is_owner(update.effective_user.id):
            return
        if not context.args:
            await msg.reply_text("Usage: `/delitem <item_id>` (IDs `/owner` -> Shop & Items mein dikhengi)")
            return
        _, res_msg = await self.game.delete_catalog_item(context.args[0].strip())
        await msg.reply_text(res_msg)

    async def cmd_setitempic(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        if not msg or not update.effective_user or not self._is_owner(update.effective_user.id):
            return
        if not context.args:
            await msg.reply_text("Usage: Kisi Photo/GIF/Video pe reply karke `/setitempic <item_id>` likh, ya `/setitempic <item_id> <image_url>`!")
            return
        item_id = context.args[0].strip()
        reply = msg.reply_to_message
        fid, mtype = "", "photo"
        if reply and reply.photo:
            fid, mtype = reply.photo[-1].file_id, "photo"
        elif reply and reply.animation:
            fid, mtype = reply.animation.file_id, "animation"
        elif reply and reply.video:
            fid, mtype = reply.video.file_id, "video"
        elif len(context.args) >= 2 and context.args[1].startswith(("http://", "https://")):
            fid = context.args[1].strip()
            mtype = "animation" if fid.lower().endswith(".gif") else "photo"
        if not fid:
            await msg.reply_text("Photo/GIF/Video pe reply kar ya valid image URL de!")
            return
        _, res_msg = await self.game.set_catalog_item_media(item_id, fid, mtype)
        await msg.reply_text(res_msg)

    # ---------- Group Fun Commands (/roast, /tod) ----------

    async def cmd_roast(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        if not msg or not update.effective_user:
            return
        target_name = (
            msg.reply_to_message.from_user.first_name
            if (msg.reply_to_message and msg.reply_to_message.from_user)
            else (" ".join(context.args).strip() or update.effective_user.first_name or "yaar")
        )
        is_private = update.effective_chat.type == "private" if update.effective_chat else False
        if not self.router:
            await msg.reply_text(f"{target_name}, itna overconfidence kahan se laate ho bhai? 😂")
            return
        try:
            resp = await self.router.generate(
                system_prompt=(
                    "You are Olivia, a witty 21-year-old Indian college girl from Patna. "
                    "Write ONE short, savage-but-playful friendly Hinglish roast (1-2 lines max, normal plain text, 1 emoji). "
                    "Never use hate speech, slurs, or family insults."
                ),
                history=[],
                user_message=f"Roast {target_name} playfully!",
            )
            roast_txt = resp.text.strip()
        except Exception:
            roast_txt = f"{target_name}, tera confidence aur WiFi dono bina signal ke chalte hain 😂"
        await msg.reply_text(roast_txt, **effect_kwargs(EFFECT_FIRE, is_private))

    async def cmd_tod(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user:
            return
        await update.message.reply_text(
            "🎲 𝐓ʀᴜᴛʜ 𝐨ʀ 𝐃ᴀʀᴇ — 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪\n\nPick your challenge below:",
            reply_markup=tod_kb(update.effective_user.id),
        )

    # ---------- Owner Sticker Pack Commands (/addpack, /delpack) ----------

    async def cmd_addpack(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        if not msg or not update.effective_user or not self._is_owner(update.effective_user.id):
            return
        if not self.stickers:
            await msg.reply_text("Sticker Brain is not initialized.")
            return
        pack_name = ""
        if msg.reply_to_message and msg.reply_to_message.sticker and msg.reply_to_message.sticker.set_name:
            pack_name = msg.reply_to_message.sticker.set_name
        elif context.args:
            raw = context.args[0].strip()
            pack_name = raw.rstrip("/").split("/")[-1]
        if not pack_name:
            await msg.reply_text("Usage: Reply to any sticker with `/addpack`, or send `/addpack <pack_name_or_link>`.")
            return
        wait = await msg.reply_text(f"🎭 Analyzing stickers in `{pack_name}`... please wait.")
        try:
            added, total = await self.stickers.import_sticker_pack(context.bot, pack_name, max_stickers=30)
            await wait.edit_text(
                f"✅ Imported `{pack_name}` successfully!\n"
                f"Naye stickers seekhe: {added}/{total}\n"
                "Olivia will now use these stickers contextually based on conversation mood."
            )
        except Exception as exc:
            await wait.edit_text(f"❌ Pack import fail hua: {str(exc)[:140]}")

    async def cmd_delpack(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        if not msg or not update.effective_user or not self._is_owner(update.effective_user.id):
            return
        if not self.stickers or not context.args:
            await msg.reply_text("Usage: `/delpack <pack_name>`")
            return
        pack_name = context.args[0].strip().rstrip("/").split("/")[-1]
        deleted = await self.stickers.delete_pack(pack_name)
        await msg.reply_text(f"🗑 `{pack_name}` se {deleted} stickers hata diye!")

    # ---------- Owner & Admin Commands ----------

    async def cmd_botstatus(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not await self._is_admin(update.effective_user.id):
            return
        ok = await self.mongo.ping()
        users = await self.mongo.db.users.count_documents({})
        groups = await self.mongo.db.groups.count_documents({})
        stickers = await self.mongo.db.stickers_bank.count_documents({})
        g_voice = await self.mongo.get_feature_flag("global_voice_enabled", default=False)
        await update.message.reply_text(
            f"📡 {title('admin_panel')} — Status\n\n"
            f"MongoDB: {'Connected' if ok else 'Down'}\n"
            f"Mode: {self.settings.bot_mode} | Worker: {self.settings.worker_id}\n"
            f"Users: {users} | Groups: {groups} | Stickers: {stickers}\n"
            f"Global Voice: {'ON' if g_voice else 'OFF'}"
        )

    async def cmd_grouplist(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not await self._is_admin(update.effective_user.id):
            return
        docs = await self.mongo.db.groups.find().limit(25).to_list(length=25)
        if not docs:
            await update.message.reply_text("No active groups are currently tracked.")
            return
        body = "\n".join(f"• {d.get('title') or 'Group'} ({d['chat_id']})" for d in docs)
        await update.message.reply_text(f"👥 Groups ({len(docs)})\n\n{body}")

    async def _run_broadcast(self, update: Update, context: ContextTypes.DEFAULT_TYPE, target_kind: str) -> None:
        msg = update.message
        if not msg or not update.effective_user or not self._is_owner(update.effective_user.id):
            return
        reply_msg = msg.reply_to_message
        text = " ".join(context.args).strip()
        if not reply_msg and not text:
            await msg.reply_text(
                f"Usage: `/{'gbroadcast' if target_kind == 'groups' else 'broadcast'} <text>`\n"
                "Or reply to any photo, video, or message with the broadcast command."
            )
            return

        if target_kind == "groups":
            docs = await self.mongo.db.groups.find().to_list(length=500)
            chat_ids = [d["chat_id"] for d in docs]
        else:
            docs = await self.mongo.db.users.find({"proactive_opt_out": {"$ne": True}}).to_list(length=1000)
            chat_ids = [d["user_id"] for d in docs]

        sent, failed = 0, 0
        for cid in chat_ids:
            try:
                if reply_msg:
                    await context.bot.copy_message(
                        chat_id=cid,
                        from_chat_id=reply_msg.chat_id,
                        message_id=reply_msg.message_id,
                    )
                else:
                    await context.bot.send_message(chat_id=cid, text=text)
                sent += 1
            except Exception:
                failed += 1

        await self.mongo.db.audit_logs.insert_one({
            "actor_id": update.effective_user.id,
            "action": f"broadcast_{target_kind}",
            "sent_count": sent,
            "failed_count": failed,
            "created_at": datetime.now(timezone.utc),
        })
        await msg.reply_text(f"📢 Broadcast ({target_kind}) done!\n✅ Sent: {sent} | ❌ Failed: {failed}")

    async def cmd_broadcast(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self._run_broadcast(update, context, "users")

    async def cmd_gbroadcast(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self._run_broadcast(update, context, "groups")

    async def cmd_addadmin(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not self._is_owner(update.effective_user.id):
            return
        target, _ = await self._resolve_target(update, context)
        if not target:
            await update.message.reply_text("Usage: `/addadmin <user_id>` ya message pe reply kar.")
            return
        await self.mongo.add_extra_admin(target)
        await update.message.reply_text(f"🛡 User `{target}` ko Admin add kar diya!")

    async def cmd_deladmin(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not self._is_owner(update.effective_user.id):
            return
        target, _ = await self._resolve_target(update, context)
        if not target:
            await update.message.reply_text("Usage: `/deladmin <user_id>` ya message pe reply kar.")
            return
        await self.mongo.remove_extra_admin(target)
        await update.message.reply_text(f"🗑 User `{target}` ko Admin se hata diya!")

    # ---------- Tag Without Username (/tag, /tagall) ----------

    async def cmd_tag(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Tag any user by clickable Name even if they have NO @username."""
        msg = update.message
        if not msg or not update.effective_user:
            return
        tid, tname = await self._resolve_target(update, context)
        if not tid:
            await msg.reply_text(
                "📢 <b>Tag Without Username:</b>\n"
                "Use <code>/tag &lt;name or user_id&gt; [message]</code> or reply with <code>/tag [message]</code>.",
                parse_mode=ParseMode.HTML,
            )
            return
        note = " ".join(context.args[1:] if (not msg.reply_to_message and len(context.args) > 1) else (context.args if msg.reply_to_message else [])).strip()
        caller = mention_html(update.effective_user.id, update.effective_user.first_name or "Someone")
        target_tag = mention_html(tid, tname)
        body = f"📢 {target_tag} — {html.escape(note)}\n<i>(tagged by {caller})</i>" if note else f"📢 {target_tag}, {caller} is calling you!"
        await msg.reply_text(body, parse_mode=ParseMode.HTML)

    async def cmd_tagall(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Tag active group members by clickable Name (works even without @username)."""
        msg = update.message
        chat = update.effective_chat
        user = update.effective_user
        if not msg or not chat or not user:
            return
        if chat.type == "private":
            await msg.reply_text("📢 /tagall works in groups!")
            return
        # Allow group admins or bot owner/admins
        allowed = await self._is_admin(user.id)
        if not allowed:
            try:
                member = await context.bot.get_chat_member(chat.id, user.id)
                allowed = member.status in ("administrator", "creator")
            except Exception:
                allowed = False
        if not allowed:
            await msg.reply_text("⚠️ Only Group Admins can use /tagall.")
            return

        reason = " ".join(context.args).strip()
        header = f"📢 <b>{html.escape(reason)}</b>\n\n" if reason else "📢 <b>Attention Everyone!</b>\n\n"

        # Collect unique users (admins + known active accounts in DB)
        seen: dict[int, str] = {}
        try:
            admins = await context.bot.get_chat_administrators(chat.id)
            for adm in admins:
                if adm.user and not adm.user.is_bot:
                    seen[adm.user.id] = adm.user.first_name or f"User {adm.user.id}"
        except Exception:
            pass
        try:
            docs = await self.mongo.db.users.find().sort("updated_at", -1).limit(40).to_list(length=40)
            for d in docs:
                uid = d.get("user_id")
                if uid and int(uid) not in seen:
                    seen[int(uid)] = str(d.get("first_name") or d.get("name") or f"User {uid}")
        except Exception:
            pass
        try:
            gdocs = await self.mongo.db.game_accounts.find().sort("updated_at", -1).limit(40).to_list(length=40)
            for d in gdocs:
                uid = d.get("user_id")
                if uid and int(uid) not in seen:
                    seen[int(uid)] = str(d.get("name") or f"User {uid}")
        except Exception:
            pass

        items = list(seen.items())[:35]
        if not items:
            await msg.reply_text("⚠️ No members found to tag yet.")
            return
        for i in range(0, len(items), 5):
            chunk = items[i : i + 5]
            tags = " • ".join(mention_html(uid, name) for uid, name in chunk)
            await msg.reply_text(f"{header if i == 0 else ''}{tags}", parse_mode=ParseMode.HTML)
            if i + 5 < len(items):
                await asyncio.sleep(1.5)
