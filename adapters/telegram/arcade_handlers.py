"""OLIVIA ARCADE Handlers — /games, /undercover, /battle, /kbc, /wordseek (/ws), /redlight."""

from __future__ import annotations

import html
import logging
import random

from telegram import InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import ContextTypes

from adapters.telegram.ui.card_maker import mention_html
from adapters.telegram.ui.keyboards import _btn
from adapters.telegram.ui.typography import fmt_cents
from config.settings import Settings
from core.ai_router import AIRouter
from db.mongo import MongoManager
from modules.game.arcade import (
    KBC_LADDER_CENTS,
    REDLIGHT_STEPS,
    KBCManager,
    RoastBattleManager,
    RedLightManager,
    UndercoverManager,
    WordSeekManager,
)
from modules.game.service import GameService

logger = logging.getLogger(__name__)

UNDERCOVER_WIN_CENTS = 25_000      # $250 per innocent when impostor is caught
UNDERCOVER_IMP_WIN_CENTS = 40_000  # $400 to impostor if they escape
WORDSEEK_WIN_CENTS = 20_000        # $200 to whoever cracks the 5-letter word


async def _edit_safe(query, text: str, reply_markup=None, parse_mode=ParseMode.HTML) -> None:
    try:
        await query.edit_message_text(text=text, reply_markup=reply_markup, parse_mode=parse_mode)
    except BadRequest as exc:
        if "message is not modified" in str(exc).lower():
            return
        logger.debug("Arcade edit_message_text skipped: %s", exc)


class ArcadeHandlers:
    """Self-contained handler suite for OLIVIA's original Arcade Games."""

    def __init__(self, mongo: MongoManager, settings: Settings, router: AIRouter) -> None:
        self.mongo = mongo
        self.settings = settings
        self.router = router
        self.game = GameService(mongo.db)

        self.undercover = UndercoverManager()
        self.battles = RoastBattleManager()
        self.kbc = KBCManager()
        self.wordseek = WordSeekManager()
        self.redlight = RedLightManager()

    def _is_owner(self, uid: int) -> bool:
        return uid in self.settings.owner_id_set

    async def _credit_wallet(self, uid: int, name: str, delta_cents: int) -> None:
        await self.game.get_or_create_account(uid, name)
        await self.mongo.db.game_accounts.update_one(
            {"user_id": uid},
            {"$inc": {"wallet_cents": int(delta_cents)}},
        )

    # ===================== /games ARCADE HUB =====================

    def _arcade_hub_text(self) -> str:
        return (
            "🕹 <b>𝐎ʟɪᴠɪᴀ 𝐀ʀᴄᴀᴅᴇ — 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪</b>\n\n"
            "Original multiplayer & solo games linked directly to your Olivia Wallet:\n\n"
            "🕵️ <b>Undercover Impostor</b> — <code>/undercover</code>\n"
            "   3–8 players social deduction party game (spot the fake word!)\n"
            "🎤 <b>Roast Battle Arena</b> — <code>/battle [bet]</code>\n"
            "   1v1 roast duel with live Group Vote + Olivia AI Judge\n"
            "💰 <b>Olivia Hotseat (Desi KBC)</b> — <code>/kbc</code>\n"
            "   10-level ladder ($100 → $10,000) with 3 real Lifelines\n"
            "🔴 <b>Crimson Red-Light Vault</b> — <code>/redlight [bet]</code>\n"
            "   High-tension vault dash up to <b>10x</b> — Cash Out anytime!\n"
            "🔤 <b>WordSeek (Wordle)</b> — <code>/wordseek</code> or <code>/ws</code>\n"
            "   Crack the 5-letter word in 6 tries for +$200 Wallet\n"
            "🏦 <b>Team Vault Heist</b> — <code>/heist</code>  •  🎌 <b>Anime Quiz</b> — <code>/quiz</code>\n\n"
            "Tap any game below to start instantly!"
        )

    def _arcade_hub_kb(self) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup([
            [
                _btn("🕵️ 𝐔ɴᴅᴇʀᴄᴏᴠᴇʀ", callback_data="arc:launch:undercover", style="primary"),
                _btn("🎤 𝐑ᴏᴀsᴛ 𝐁ᴀᴛᴛʟᴇ", callback_data="arc:launch:battle", style="danger"),
            ],
            [
                _btn("💰 𝐃ᴇsɪ 𝐊𝐁𝐂", callback_data="arc:launch:kbc", style="success"),
                _btn("🔴 𝐑ᴇᴅ-𝐋ɪɢʜᴛ 𝐕ᴀᴜʟᴛ", callback_data="arc:launch:redlight", style="danger"),
            ],
            [
                _btn("🔤 𝐖ᴏʀᴅ𝐒ᴇᴇᴋ", callback_data="arc:launch:wordseek", style="primary"),
            ],
        ])

    async def cmd_games(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message:
            return
        await update.message.reply_text(
            self._arcade_hub_text(),
            parse_mode=ParseMode.HTML,
            reply_markup=self._arcade_hub_kb(),
        )

    # ===================== 1. UNDERCOVER IMPOSTOR =====================

    def _uc_lobby_text(self, g) -> str:
        plist = "\n".join(f"• {mention_html(uid, nm)}" for uid, nm in g.players.items())
        return (
            "🕵️ <b>𝐔ɴᴅᴇʀᴄᴏᴠᴇʀ 𝐈ᴍᴘᴏsᴛᴏʀ — 𝐋ᴏʙʙʏ</b>\n\n"
            f"Players ({len(g.players)}/8, min 3):\n{plist}\n\n"
            "Everyone gets the same secret word — except 1 hidden <b>Impostor</b> who gets a slightly different word!\n"
            "Tap <b>Join</b> below, then Host taps <b>Start Game</b>."
        )

    def _uc_lobby_kb(self, chat_id: int, count: int) -> InlineKeyboardMarkup:
        rows = [[_btn("🤝 𝐉ᴏɪɴ 𝐆ᴀᴍᴇ", callback_data=f"arc:uc_join:{chat_id}", style="success")]]
        if count >= 3:
            rows.append([_btn("🚀 𝐒ᴛᴀʀᴛ 𝐆ᴀᴍᴇ", callback_data=f"arc:uc_start:{chat_id}", style="primary")])
        rows.append([_btn("❌ 𝐂ᴀɴᴄᴇʟ", callback_data=f"arc:uc_cancel:{chat_id}", style="danger")])
        return InlineKeyboardMarkup(rows)

    def _uc_clue_kb(self, chat_id: int) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup([
            [_btn("👁 𝐒ᴇᴇ 𝐌ʏ 𝐒ᴇᴄʀᴇᴛ 𝐖ᴏʀᴅ", callback_data=f"arc:uc_word:{chat_id}", style="primary")],
            [
                _btn("🗳 𝐎ᴘᴇɴ 𝐕ᴏᴛɪɴɢ", callback_data=f"arc:uc_vote_open:{chat_id}", style="success"),
                _btn("❌ 𝐄ɴᴅ 𝐆ᴀᴍᴇ", callback_data=f"arc:uc_cancel:{chat_id}", style="danger"),
            ],
        ])

    def _uc_vote_kb(self, g) -> InlineKeyboardMarkup:
        rows = []
        items = list(g.players.items())
        for i in range(0, len(items), 2):
            row = []
            for pid, pname in items[i : i + 2]:
                v_cnt = sum(1 for t in g.votes.values() if t == pid)
                label = f"{pname[:14]} ({v_cnt})" if v_cnt else pname[:16]
                row.append(_btn(f"🎯 {label}", callback_data=f"arc:uc_v:{g.chat_id}:{pid}"))
            rows.append(row)
        rows.append([
            _btn("⚖️ 𝐑ᴇᴠᴇᴀʟ 𝐈ᴍᴘᴏsᴛᴏʀ", callback_data=f"arc:uc_finish:{g.chat_id}", style="danger"),
            _btn("👁 𝐌ʏ 𝐖ᴏʀᴅ", callback_data=f"arc:uc_word:{g.chat_id}", style="primary"),
        ])
        return InlineKeyboardMarkup(rows)

    async def cmd_undercover(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        chat = update.effective_chat
        user = update.effective_user
        if not msg or not chat or not user:
            return
        if chat.type not in ("group", "supergroup"):
            await msg.reply_text("🕵️ Undercover Impostor is a group party game (3–8 players). Run `/undercover` inside a group!")
            return
        ok, info, g = self.undercover.create(chat.id, user.id, user.first_name or "Host")
        if not ok or not g:
            await msg.reply_text(f"⚠️ {info}")
            return
        await msg.reply_text(
            self._uc_lobby_text(g),
            parse_mode=ParseMode.HTML,
            reply_markup=self._uc_lobby_kb(chat.id, len(g.players)),
        )

    # ===================== 2. ROAST BATTLE ARENA =====================

    async def cmd_battle(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        chat = update.effective_chat
        user = update.effective_user
        if not msg or not chat or not user:
            return
        if chat.type not in ("group", "supergroup"):
            await msg.reply_text("🎤 Roast Battle Arena is for groups! Reply to a friend with `/battle 100` in a group.")
            return
        if not msg.reply_to_message or not msg.reply_to_message.from_user:
            await msg.reply_text("🎤 Reply to a friend's message with `/battle [bet]` (e.g. `/battle 100`) to challenge them!")
            return
        opp = msg.reply_to_message.from_user
        if opp.id == user.id or opp.is_bot:
            await msg.reply_text("🎤 Challenge a real human friend in the group!")
            return
        bet_dollars = 100
        if context.args and context.args[0].isdigit():
            bet_dollars = max(50, min(1000, int(context.args[0])))
        bet_cents = bet_dollars * 100

        acc = await self.game.get_or_create_account(user.id, user.first_name or "Fighter")
        if acc.get("wallet_cents", 0) < bet_cents:
            await msg.reply_text(f"💸 You need {fmt_cents(bet_cents)} in your Wallet to start this battle.")
            return

        ok, info, b = self.battles.create(
            chat.id,
            user.id,
            user.first_name or "Fighter A",
            opp.id,
            opp.first_name or "Fighter B",
            bet_cents,
        )
        if not ok or not b:
            await msg.reply_text(f"⚠️ {info}")
            return

        kb = InlineKeyboardMarkup([
            [
                _btn(f"🔥 𝐀ᴄᴄᴇᴘᴛ ({fmt_cents(bet_cents)})", callback_data=f"arc:rb_acc:{chat.id}", style="success"),
                _btn("❌ 𝐃ᴇᴄʟɪɴᴇ", callback_data=f"arc:rb_rej:{chat.id}", style="danger"),
            ]
        ])
        await msg.reply_text(
            "🎤 <b>𝐑ᴏᴀsᴛ 𝐁ᴀᴛᴛʟᴇ 𝐂ʜᴀʟʟᴇɴɢᴇ — 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪</b>\n\n"
            f"{mention_html(b.challenger_id, b.challenger_name)} challenged {mention_html(b.opponent_id, b.opponent_name)}!\n"
            f"💰 Stake: <b>{fmt_cents(bet_cents)}</b> each  •  Prize Pool: <b>{fmt_cents(bet_cents * 2)}</b>\n\n"
            "Rules: 2 roast lines each in chat → Group votes + Olivia AI judges the winner!",
            parse_mode=ParseMode.HTML,
            reply_markup=kb,
        )

    def _rb_vote_text(self, b) -> str:
        va = sum(1 for v in b.votes.values() if v == "a")
        vb = sum(1 for v in b.votes.values() if v == "b")
        la = "\n".join(f"  {i}. “{html.escape(x)}”" for i, x in enumerate(b.lines_a, 1))
        lb = "\n".join(f"  {i}. “{html.escape(x)}”" for i, x in enumerate(b.lines_b, 1))
        return (
            "🔥 <b>𝐑ᴏᴀsᴛ 𝐁ᴀᴛᴛʟᴇ — 𝐕ᴏᴛɪɴɢ 𝐎ᴘᴇɴ!</b>\n\n"
            f"🥊 {mention_html(b.challenger_id, b.challenger_name)} (<b>{va}</b> votes):\n{la}\n\n"
            f"🥊 {mention_html(b.opponent_id, b.opponent_name)} (<b>{vb}</b> votes):\n{lb}\n\n"
            f"💰 Prize Pool: <b>{fmt_cents(b.bet_cents * 2)}</b>\n"
            "Audience, tap below to vote! Tap <b>Judge & End</b> when ready."
        )

    def _rb_vote_kb(self, b) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup([
            [
                _btn(f"🔥 Vote {b.challenger_name[:12]}", callback_data=f"arc:rb_v:{b.chat_id}:a", style="primary"),
                _btn(f"🔥 Vote {b.opponent_name[:12]}", callback_data=f"arc:rb_v:{b.chat_id}:b", style="primary"),
            ],
            [_btn("⚖️ 𝐉ᴜᴅɢᴇ & 𝐄ɴᴅ 𝐁ᴀᴛᴛʟᴇ", callback_data=f"arc:rb_end:{b.chat_id}", style="success")],
        ])

    # ===================== 3. OLIVIA HOTSEAT — DESI KBC =====================

    def _kbc_text(self, g, extra_note: str = "") -> str:
        cat, qtxt, opts, _, _ = self.kbc.current_question(g)
        prize = KBC_LADDER_CENTS[g.level]
        safe_cash = self.kbc.earned_cents(g)
        letters = ("A", "B", "C", "D")
        opt_lines = []
        for idx, o in enumerate(opts):
            if idx in g.hidden_opts:
                opt_lines.append(f"<s>{letters[idx]}. {html.escape(o)}</s>")
            else:
                opt_lines.append(f"<b>{letters[idx]}.</b> {html.escape(o)}")
        note = f"\n\n{extra_note}" if extra_note else ""
        return (
            f"💰 <b>𝐎ʟɪᴠɪᴀ 𝐇ᴏᴛsᴇᴀᴛ (𝐃ᴇsɪ 𝐊𝐁𝐂) — Q{g.level + 1}/10</b>\n"
            f"🏷 {html.escape(cat)}  •  For <b>{fmt_cents(prize)}</b>  •  Locked: <b>{fmt_cents(safe_cash)}</b>\n"
            "━━━━━━━━━━━━━━━\n"
            f"❓ <b>{html.escape(qtxt)}</b>\n\n"
            + "\n".join(opt_lines)
            + note
        )

    def _kbc_kb(self, g) -> InlineKeyboardMarkup:
        letters = ("A", "B", "C", "D")
        row1, row2 = [], []
        for idx in range(4):
            if idx in g.hidden_opts:
                continue
            btn = _btn(f"🔹 {letters[idx]}", callback_data=f"arc:kbc_a:{g.user_id}:{idx}", style="primary")
            (row1 if idx < 2 else row2).append(btn)
        rows = [r for r in (row1, row2) if r]
        life_row = []
        if not g.used_5050:
            life_row.append(_btn("✂️ 50:50", callback_data=f"arc:kbc_l:{g.user_id}:5050"))
        if not g.used_poll:
            life_row.append(_btn("📊 𝐏ᴏʟʟ", callback_data=f"arc:kbc_l:{g.user_id}:poll"))
        if not g.used_olivia:
            life_row.append(_btn("💬 𝐀sᴋ 𝐎ʟɪᴠɪᴀ", callback_data=f"arc:kbc_l:{g.user_id}:olivia"))
        if life_row:
            rows.append(life_row)
        earned = self.kbc.earned_cents(g)
        quit_label = f"💵 𝐐ᴜɪᴛ & 𝐓ᴀᴋᴇ {fmt_cents(earned)}" if earned > 0 else "🚪 𝐐ᴜɪᴛ 𝐆ᴀᴍᴇ"
        rows.append([_btn(quit_label, callback_data=f"arc:kbc_q:{g.user_id}", style="success" if earned > 0 else "danger")])
        return InlineKeyboardMarkup(rows)

    async def cmd_kbc(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        chat = update.effective_chat
        user = update.effective_user
        if not msg or not chat or not user:
            return
        g = self.kbc.start(user.id, chat.id)
        await msg.reply_text(self._kbc_text(g), parse_mode=ParseMode.HTML, reply_markup=self._kbc_kb(g))

    # ===================== 4. WORDSEEK (WORDLE) =====================

    def _ws_board(self, g) -> str:
        rows = [f"{grid}  <code>{w}</code>  <i>({html.escape(who[:14])})</i>" for w, grid, who in g.guesses]
        body = "\n".join(rows) if rows else "<i>Type any 5-letter English word directly in chat to guess!</i>"
        return (
            f"🔤 <b>𝐖ᴏʀᴅ𝐒ᴇᴇᴋ — 𝐓ʀʏ {len(g.guesses)}/{g.max_tries}</b>\n\n"
            f"{body}\n\n"
            "🟩 Right spot  •  🟨 Wrong spot  •  ⬜ Not in word\n"
            f"💰 Reward: <b>+{fmt_cents(WORDSEEK_WIN_CENTS)}</b> Wallet"
        )

    async def cmd_wordseek(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        chat = update.effective_chat
        if not msg or not chat:
            return
        created, g = self.wordseek.start(chat.id)
        prefix = "" if created else "⚠️ A WordSeek puzzle is already active here!\n\n"
        kb = InlineKeyboardMarkup([[_btn("❌ 𝐄ɴᴅ 𝐏ᴜᴢᴢʟᴇ", callback_data=f"arc:ws_end:{chat.id}", style="danger")]])
        await msg.reply_text(prefix + self._ws_board(g), parse_mode=ParseMode.HTML, reply_markup=kb)

    # ===================== 5. CRIMSON RED-LIGHT VAULT =====================

    def _rl_text(self, run, banner: str = "🟢 GREEN LIGHT! Dash forward or Cash Out now.") -> str:
        track = "".join("🔴" if i == run.step else ("✅" if i < run.step else "▫️") for i in range(len(REDLIGHT_STEPS)))
        next_mult = REDLIGHT_STEPS[run.step][0] if run.step < len(REDLIGHT_STEPS) else 10.0
        return (
            "🔴 <b>𝐂ʀɪᴍsᴏɴ 𝐑ᴇᴅ-𝐋ɪɢʜᴛ 𝐕ᴀᴜʟᴛ — 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪</b>\n\n"
            f"Track: [{track}]  (Step {run.step}/{len(REDLIGHT_STEPS)})\n"
            f"💰 Bet: <b>{fmt_cents(run.bet_cents)}</b>  •  Current: <b>{run.current_multiplier:.1f}x</b> ({fmt_cents(run.payout_cents)})\n"
            f"⚡ Next Dash: <b>{next_mult:.1f}x</b>\n\n"
            f"{banner}"
        )

    def _rl_kb(self, run) -> InlineKeyboardMarkup:
        rows = [[_btn("🟢 𝐃ᴀsʜ 𝐅ᴏʀᴡᴀʀᴅ", callback_data=f"arc:rl_dash:{run.user_id}", style="success")]]
        if run.step > 0:
            rows.append([_btn(f"💵 𝐂ᴀsʜ 𝐎ᴜᴛ {fmt_cents(run.payout_cents)}", callback_data=f"arc:rl_out:{run.user_id}", style="primary")])
        return InlineKeyboardMarkup(rows)

    async def cmd_redlight(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        chat = update.effective_chat
        user = update.effective_user
        if not msg or not chat or not user:
            return
        bet_dollars = 100
        if context.args and context.args[0].isdigit():
            bet_dollars = max(25, min(1000, int(context.args[0])))
        bet_cents = bet_dollars * 100
        acc = await self.game.get_or_create_account(user.id, user.first_name or "Player")
        if acc.get("wallet_cents", 0) < bet_cents:
            await msg.reply_text(f"💸 Insufficient Wallet balance! You need {fmt_cents(bet_cents)} (try `/redlight 50` or `/daily`).")
            return
        await self._credit_wallet(user.id, user.first_name or "Player", -bet_cents)
        run = self.redlight.start(user.id, chat.id, bet_cents)
        await msg.reply_text(self._rl_text(run), parse_mode=ParseMode.HTML, reply_markup=self._rl_kb(run))

    # ===================== PASSIVE CHAT INPUT INTERCEPTOR =====================

    async def consume_active_game_input(self, update: Update, context: ContextTypes.DEFAULT_TYPE, text: str) -> bool:
        """Intercept active WordSeek guesses & Roast Battle lines cleanly before AI chat runs."""
        msg = update.message
        chat = update.effective_chat
        user = update.effective_user
        if not msg or not chat or not user:
            return False

        # 1. Active Roast Battle fighter line
        b = self.battles.get(chat.id)
        if b and b.phase == "active" and user.id in (b.challenger_id, b.opponent_id):
            accepted, ready, b = self.battles.add_roast_line(chat.id, user.id, text)
            if accepted and b:
                if ready:
                    await msg.reply_text(self._rb_vote_text(b), parse_mode=ParseMode.HTML, reply_markup=self._rb_vote_kb(b))
                else:
                    rem_a = 2 - len(b.lines_a)
                    rem_b = 2 - len(b.lines_b)
                    await msg.reply_text(
                        f"🎤 Roast locked! Remaining lines — {html.escape(b.challenger_name)}: <b>{rem_a}</b> | {html.escape(b.opponent_name)}: <b>{rem_b}</b>",
                        parse_mode=ParseMode.HTML,
                    )
                return True

        # 2. Active WordSeek 5-letter guess
        ws = self.wordseek.get(chat.id)
        clean = (text or "").strip()
        if ws and len(clean) == 5 and clean.isalpha():
            status, g = self.wordseek.submit(chat.id, clean, user.first_name or "Player")
            if status == "dup":
                await msg.reply_text("⚠️ That word was already tried — guess a different 5-letter word!")
                return True
            if status == "playing" and g:
                kb = InlineKeyboardMarkup([[_btn("❌ 𝐄ɴᴅ 𝐏ᴜᴢᴢʟᴇ", callback_data=f"arc:ws_end:{chat.id}", style="danger")]])
                await msg.reply_text(self._ws_board(g), parse_mode=ParseMode.HTML, reply_markup=kb)
                return True
            if status == "won" and g:
                await self._credit_wallet(user.id, user.first_name or "Player", WORDSEEK_WIN_CENTS)
                await msg.reply_text(
                    f"🎉 <b>𝐖ᴏʀᴅ𝐒ᴇᴇᴋ 𝐒ᴏʟᴠᴇᴅ!</b>\n\n"
                    f"{self._ws_board(g)}\n\n"
                    f"🏆 Winner: {mention_html(user.id, user.first_name or 'Player')} earned <b>+{fmt_cents(WORDSEEK_WIN_CENTS)}</b>!",
                    parse_mode=ParseMode.HTML,
                )
                return True
            if status == "lost" and g:
                await msg.reply_text(
                    f"💀 <b>𝐖ᴏʀᴅ𝐒ᴇᴇᴋ 𝐎ᴠᴇʀ!</b>\n\n"
                    f"{self._ws_board(g)}\n\n"
                    f"🔑 Secret Word was: <b><code>{g.secret}</code></b>",
                    parse_mode=ParseMode.HTML,
                )
                return True

        return False

    # ===================== CALLBACK ROUTER (arc:*) =====================

    async def handle_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        if not query or not query.data or not query.data.startswith("arc:"):
            return
        user = query.from_user
        uid = user.id
        uname = user.first_name or "Player"
        parts = query.data.split(":")
        act = parts[1] if len(parts) > 1 else ""
        chat = query.message.chat if query.message else None
        chat_id = chat.id if chat else uid

        # Quick launch buttons from /games hub
        if act == "launch":
            game_id = parts[2] if len(parts) > 2 else ""
            await query.answer()
            if not query.message:
                return
            if game_id == "undercover":
                if not chat or chat.type not in ("group", "supergroup"):
                    await query.message.reply_text("🕵️ Run `/undercover` inside a group chat (3–8 players)!")
                    return
                ok, info, g = self.undercover.create(chat.id, uid, uname)
                if not ok or not g:
                    await query.message.reply_text(f"⚠️ {info}")
                    return
                await query.message.reply_text(self._uc_lobby_text(g), parse_mode=ParseMode.HTML, reply_markup=self._uc_lobby_kb(chat.id, len(g.players)))
            elif game_id == "battle":
                await query.message.reply_text("🎤 Reply to any friend's message in a group with `/battle 100` to challenge them!")
            elif game_id == "kbc":
                g = self.kbc.start(uid, chat_id)
                await query.message.reply_text(self._kbc_text(g), parse_mode=ParseMode.HTML, reply_markup=self._kbc_kb(g))
            elif game_id == "wordseek":
                created, g = self.wordseek.start(chat_id)
                kb = InlineKeyboardMarkup([[_btn("❌ 𝐄ɴᴅ 𝐏ᴜᴢᴢʟᴇ", callback_data=f"arc:ws_end:{chat_id}", style="danger")]])
                await query.message.reply_text(self._ws_board(g), parse_mode=ParseMode.HTML, reply_markup=kb)
            elif game_id == "redlight":
                bet_cents = 10_000
                acc = await self.game.get_or_create_account(uid, uname)
                if acc.get("wallet_cents", 0) < bet_cents:
                    await query.message.reply_text("💸 Need $100 in your Wallet (or use `/redlight 50`).")
                    return
                await self._credit_wallet(uid, uname, -bet_cents)
                run = self.redlight.start(uid, chat_id, bet_cents)
                await query.message.reply_text(self._rl_text(run), parse_mode=ParseMode.HTML, reply_markup=self._rl_kb(run))
            return

        # --- Undercover callbacks ---
        if act == "uc_join":
            cid = int(parts[2])
            ok, info, g = self.undercover.join(cid, uid, uname)
            await query.answer(info, show_alert=not ok)
            if ok and g:
                await _edit_safe(query, self._uc_lobby_text(g), reply_markup=self._uc_lobby_kb(cid, len(g.players)))
            return

        if act == "uc_start":
            cid = int(parts[2])
            g_cur = self.undercover.get(cid)
            if not g_cur:
                await query.answer("Lobby expired.", show_alert=True)
                return
            if uid != g_cur.creator_id and not self._is_owner(uid):
                await query.answer("Only the Host can start the match!", show_alert=True)
                return
            ok, info, g = self.undercover.start(cid)
            await query.answer(info, show_alert=not ok)
            if ok and g:
                plist = ", ".join(mention_html(p, n) for p, n in g.players.items())
                await _edit_safe(
                    query,
                    "🕵️ <b>𝐔ɴᴅᴇʀᴄᴏᴠᴇʀ 𝐈ᴍᴘᴏsᴛᴏʀ — 𝐂ʟᴜᴇ 𝐑ᴏᴜɴᴅ!</b>\n\n"
                    f"Players ({len(g.players)}): {plist}\n\n"
                    "1. Tap <b>See My Secret Word</b> below (private popup).\n"
                    "2. Give 1 subtle clue in chat without saying your word!\n"
                    "3. When everyone gives clues, Host taps <b>Open Voting</b>.",
                    reply_markup=self._uc_clue_kb(cid),
                )
            return

        if act == "uc_word":
            cid = int(parts[2])
            w = self.undercover.word_for(cid, uid)
            if not w:
                await query.answer("You are not in this Undercover match!", show_alert=True)
            else:
                await query.answer(f"🤫 Your secret word is:\n\n{w.upper()}\n\nGive clues without saying it!", show_alert=True)
            return

        if act == "uc_vote_open":
            cid = int(parts[2])
            g_cur = self.undercover.get(cid)
            if not g_cur or (uid != g_cur.creator_id and not self._is_owner(uid)):
                await query.answer("Only the Host can open voting!", show_alert=True)
                return
            g = self.undercover.open_vote(cid)
            if g:
                await query.answer("Voting opened!")
                await _edit_safe(
                    query,
                    "🗳 <b>𝐔ɴᴅᴇʀᴄᴏᴠᴇʀ — 𝐕ᴏᴛᴇ 𝐓ʜᴇ 𝐈ᴍᴘᴏsᴛᴏʀ!</b>\n\n"
                    "Who had the fake word? Tap a player below to vote, then Host taps <b>Reveal Impostor</b>.",
                    reply_markup=self._uc_vote_kb(g),
                )
            return

        if act == "uc_v":
            cid, tid = int(parts[2]), int(parts[3])
            ok, info, g = self.undercover.cast_vote(cid, uid, tid)
            await query.answer(info, show_alert=not ok)
            if ok and g:
                await _edit_safe(
                    query,
                    f"🗳 <b>𝐔ɴᴅᴇʀᴄᴏᴠᴇʀ — 𝐕ᴏᴛɪɴɢ ({len(g.votes)}/{len(g.players)} voted)</b>\n\n"
                    "Tap a player below to vote, then Host taps <b>Reveal Impostor</b>.",
                    reply_markup=self._uc_vote_kb(g),
                )
            return

        if act == "uc_finish":
            cid = int(parts[2])
            g_cur = self.undercover.get(cid)
            if not g_cur or (uid != g_cur.creator_id and not self._is_owner(uid)):
                await query.answer("Only the Host can reveal the result!", show_alert=True)
                return
            res = self.undercover.finish(cid)
            if not res:
                return
            await query.answer()
            imp_tag = mention_html(res["impostor_id"], res["impostor_name"])
            if res["caught"]:
                for pid, pname in res["players"].items():
                    if pid != res["impostor_id"]:
                        await self._credit_wallet(pid, pname, UNDERCOVER_WIN_CENTS)
                verdict = (
                    f"🎉 <b>𝐈ᴍᴘᴏsᴛᴏʀ 𝐂ᴀᴜɢʜᴛ!</b>\n"
                    f"Every civilian earned <b>+{fmt_cents(UNDERCOVER_WIN_CENTS)}</b> Wallet!"
                )
            else:
                await self._credit_wallet(res["impostor_id"], res["impostor_name"], UNDERCOVER_IMP_WIN_CENTS)
                verdict = (
                    f"😈 <b>𝐈ᴍᴘᴏsᴛᴏʀ 𝐄sᴄᴀᴘᴇᴅ!</b>\n"
                    f"{imp_tag} fooled everyone and won <b>+{fmt_cents(UNDERCOVER_IMP_WIN_CENTS)}</b> Wallet!"
                )
            await _edit_safe(
                query,
                f"🕵️ <b>𝐔ɴᴅᴇʀᴄᴏᴠᴇʀ 𝐑ᴇsᴜʟᴛ — 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪</b>\n\n"
                f"🎭 Impostor: {imp_tag}\n"
                f"🟢 Civilian Word: <b>{html.escape(res['civilian_word'])}</b>\n"
                f"🔴 Impostor Word: <b>{html.escape(res['impostor_word'])}</b>\n\n"
                f"{verdict}",
            )
            return

        if act == "uc_cancel":
            cid = int(parts[2])
            g_cur = self.undercover.get(cid)
            if g_cur and uid != g_cur.creator_id and not self._is_owner(uid):
                await query.answer("Only the Host can cancel!", show_alert=True)
                return
            self.undercover.cancel(cid)
            await query.answer("Cancelled.")
            await _edit_safe(query, "🕵️ Undercover game cancelled.")
            return

        # --- Roast Battle callbacks ---
        if act == "rb_acc":
            cid = int(parts[2])
            b = self.battles.get(cid)
            if not b or b.phase != "invite":
                await query.answer("Challenge expired.", show_alert=True)
                return
            if uid != b.opponent_id:
                await query.answer("Only the challenged player can accept!", show_alert=True)
                return
            acc_a = await self.game.get_or_create_account(b.challenger_id, b.challenger_name)
            acc_b = await self.game.get_or_create_account(b.opponent_id, b.opponent_name)
            if acc_a.get("wallet_cents", 0) < b.bet_cents or acc_b.get("wallet_cents", 0) < b.bet_cents:
                self.battles.cancel(cid)
                await _edit_safe(query, "💸 One of the fighters does not have enough Wallet cash. Battle cancelled.")
                return
            await self._credit_wallet(b.challenger_id, b.challenger_name, -b.bet_cents)
            await self._credit_wallet(b.opponent_id, b.opponent_name, -b.bet_cents)
            self.battles.accept(cid)
            await query.answer("🔥 Battle ON!")
            await _edit_safe(
                query,
                "🔥 <b>𝐑ᴏᴀsᴛ 𝐁ᴀᴛᴛʟᴇ 𝐋ɪᴠᴇ!</b>\n\n"
                f"{mention_html(b.challenger_id, b.challenger_name)} vs {mention_html(b.opponent_id, b.opponent_name)}\n"
                f"💰 Prize Pool: <b>{fmt_cents(b.bet_cents * 2)}</b>\n\n"
                "Both fighters: drop your <b>2 best roast lines</b> right here in the chat! Group voting opens automatically once both send 2 lines.",
            )
            return

        if act == "rb_rej":
            cid = int(parts[2])
            b = self.battles.get(cid)
            if b and uid not in (b.challenger_id, b.opponent_id) and not self._is_owner(uid):
                await query.answer("Only the fighters can cancel!", show_alert=True)
                return
            self.battles.cancel(cid)
            await query.answer("Declined.")
            await _edit_safe(query, "🎤 Roast Battle declined.")
            return

        if act == "rb_v":
            cid, side = int(parts[2]), parts[3]
            ok, info, b = self.battles.vote(cid, uid, side)
            await query.answer(info, show_alert=not ok)
            if ok and b:
                await _edit_safe(query, self._rb_vote_text(b), reply_markup=self._rb_vote_kb(b))
            return

        if act == "rb_end":
            cid = int(parts[2])
            res = self.battles.finish(cid)
            if not res:
                await query.answer("Battle already ended.", show_alert=True)
                return
            await query.answer("Judging...")
            b = res["battle"]
            pot = res["pot_cents"]
            if res["winner"] == "tie":
                await self._credit_wallet(b.challenger_id, b.challenger_name, b.bet_cents)
                await self._credit_wallet(b.opponent_id, b.opponent_name, b.bet_cents)
                w_line = f"🤝 <b>IT'S A TIE!</b> ({res['votes_a']}–{res['votes_b']}) — Both stakes refunded."
            elif res["winner"] == "a":
                await self._credit_wallet(b.challenger_id, b.challenger_name, pot)
                w_line = f"🏆 <b>WINNER:</b> {mention_html(b.challenger_id, b.challenger_name)} ({res['votes_a']}–{res['votes_b']}) won <b>+{fmt_cents(pot)}</b>!"
            else:
                await self._credit_wallet(b.opponent_id, b.opponent_name, pot)
                w_line = f"🏆 <b>WINNER:</b> {mention_html(b.opponent_id, b.opponent_name)} ({res['votes_b']}–{res['votes_a']}) won <b>+{fmt_cents(pot)}</b>!"

            olivia_comment = ""
            try:
                resp = await self.router.generate(
                    system_prompt="You are Olivia, a witty 21-year-old Indian girl judging a friendly group roast battle. Give ONE super short, funny Hinglish judge remark (max 15 words, 1 emoji like 😭😂 or 🌚).",
                    history=[],
                    user_message=f"{b.challenger_name} said: {b.lines_a}\n{b.opponent_name} said: {b.lines_b}\nWinner: {res['winner']}",
                )
                if resp and resp.text:
                    olivia_comment = f"\n\n💬 <b>Judge Olivia:</b> {html.escape(resp.text.strip()[:160])}"
            except Exception:
                pass
            await _edit_safe(query, f"🎤 <b>𝐑ᴏᴀsᴛ 𝐁ᴀᴛᴛʟᴇ 𝐕ᴇʀᴅɪᴄᴛ</b>\n\n{w_line}{olivia_comment}")
            return

        # --- KBC callbacks ---
        if act in ("kbc_a", "kbc_l", "kbc_q"):
            owner_uid = int(parts[2])
            if uid != owner_uid:
                await query.answer("This is someone else's Hotseat! Use /kbc to start yours.", show_alert=True)
                return
            g = self.kbc.get(uid)
            if not g:
                await query.answer("KBC session expired. Use /kbc to play again!", show_alert=True)
                return

            if act == "kbc_q":
                earned = self.kbc.earned_cents(g)
                self.kbc.end(uid)
                if earned > 0:
                    await self._credit_wallet(uid, uname, earned)
                await query.answer("Cashed out!")
                await _edit_safe(
                    query,
                    f"💵 <b>𝐇ᴏᴛsᴇᴀᴛ 𝐐ᴜɪᴛ!</b>\n\n{mention_html(uid, uname)} walked away safely with <b>{fmt_cents(earned)}</b> credited to Wallet!",
                )
                return

            if act == "kbc_l":
                ltype = parts[3]
                _, _, opts, correct, hint = self.kbc.current_question(g)
                letters = ("A", "B", "C", "D")
                if ltype == "5050" and not g.used_5050:
                    g.used_5050 = True
                    wrongs = [i for i in range(4) if i != correct]
                    g.hidden_opts.update(random.sample(wrongs, 2))
                    await query.answer("✂️ 50:50 used!")
                    await _edit_safe(query, self._kbc_text(g, "✂️ <b>50:50:</b> Two wrong options eliminated!"), reply_markup=self._kbc_kb(g))
                elif ltype == "poll" and not g.used_poll:
                    g.used_poll = True
                    p_correct = random.randint(54, 76)
                    rem = 100 - p_correct
                    other_idxs = [i for i in range(4) if i != correct]
                    p1 = random.randint(5, rem - 10)
                    p2 = random.randint(3, rem - p1 - 2)
                    p3 = rem - p1 - p2
                    pcts = {correct: p_correct, other_idxs[0]: p1, other_idxs[1]: p2, other_idxs[2]: p3}
                    poll_str = "  ".join(f"<b>{letters[i]}</b>: {pcts[i]}%" for i in range(4))
                    await query.answer("📊 Audience Poll ready!")
                    await _edit_safe(query, self._kbc_text(g, f"📊 <b>Audience Poll:</b> {poll_str}"), reply_markup=self._kbc_kb(g))
                elif ltype == "olivia" and not g.used_olivia:
                    g.used_olivia = True
                    await query.answer("💬 Olivia gave a hint!")
                    await _edit_safe(query, self._kbc_text(g, f"💬 <b>Olivia's Hint:</b> {html.escape(hint)}"), reply_markup=self._kbc_kb(g))
                return

            if act == "kbc_a":
                choice = int(parts[3])
                _, _, opts, correct, _ = self.kbc.current_question(g)
                if choice == correct:
                    g.level += 1
                    g.hidden_opts.clear()
                    if g.level >= len(g.question_indices):
                        jackpot = KBC_LADDER_CENTS[-1]
                        self.kbc.end(uid)
                        await self._credit_wallet(uid, uname, jackpot)
                        await query.answer("🎉 JACKPOT!", show_alert=True)
                        await _edit_safe(
                            query,
                            f"👑 <b>𝐂ʀᴏʀᴇᴘᴀᴛɪ 𝐉ᴀᴄᴋᴘᴏᴛ — 10/10!</b>\n\n"
                            f"{mention_html(uid, uname)} conquered Olivia's Hotseat and won <b>+{fmt_cents(jackpot)}</b> Wallet! 🔥",
                        )
                        return
                    await query.answer("✅ Correct! Next level!")
                    await _edit_safe(query, self._kbc_text(g, "✅ <b>Correct!</b> Moving to the next question..."), reply_markup=self._kbc_kb(g))
                else:
                    self.kbc.end(uid)
                    await query.answer("❌ Wrong answer!", show_alert=True)
                    await _edit_safe(
                        query,
                        f"💔 <b>𝐖ʀᴏɴɢ 𝐀ɴsᴡᴇʀ!</b>\n\n"
                        f"Correct Answer: <b>{html.escape(opts[correct])}</b>\n"
                        f"{mention_html(uid, uname)} dropped out of the Hotseat. Try `/kbc` again!",
                    )
                return

        # --- WordSeek End ---
        if act == "ws_end":
            cid = int(parts[2])
            g = self.wordseek.get(cid)
            secret = g.secret if g else ""
            self.wordseek.cancel(cid)
            await query.answer("WordSeek ended.")
            await _edit_safe(query, f"🔤 WordSeek ended. Secret word was: <b><code>{secret}</code></b>" if secret else "🔤 WordSeek ended.")
            return

        # --- Crimson Red-Light Vault callbacks ---
        if act in ("rl_dash", "rl_out"):
            owner_uid = int(parts[2])
            if uid != owner_uid:
                await query.answer("Not your vault run! Use /redlight to start yours.", show_alert=True)
                return
            if act == "rl_out":
                run = self.redlight.cashout(uid)
                if not run or run.step == 0:
                    await query.answer("Nothing to cash out!", show_alert=True)
                    return
                await self._credit_wallet(uid, uname, run.payout_cents)
                await query.answer(f"💵 Cashed out {fmt_cents(run.payout_cents)}!")
                await _edit_safe(
                    query,
                    f"💵 <b>𝐕ᴀᴜʟᴛ 𝐂ᴀsʜᴇᴅ 𝐎ᴜᴛ!</b>\n\n"
                    f"{mention_html(uid, uname)} escaped at <b>{run.current_multiplier:.1f}x</b> and banked <b>+{fmt_cents(run.payout_cents)}</b> Wallet! 🔥",
                )
                return

            status, run = self.redlight.dash(uid)
            if status == "none" or not run:
                await query.answer("Run expired. Start a new one with /redlight!", show_alert=True)
                return
            if status == "safe":
                await query.answer(f"🟢 Safe! Now at {run.current_multiplier:.1f}x")
                await _edit_safe(
                    query,
                    self._rl_text(run, f"🟢 <b>SAFE!</b> You froze just in time — now at <b>{run.current_multiplier:.1f}x</b>!"),
                    reply_markup=self._rl_kb(run),
                )
            elif status == "jackpot":
                await self._credit_wallet(uid, uname, run.payout_cents)
                await query.answer("👑 10x VAULT JACKPOT!", show_alert=True)
                await _edit_safe(
                    query,
                    f"👑 <b>𝐂ʀɪᴍsᴏɴ 𝐕ᴀᴜʟᴛ 𝐉ᴀᴄᴋᴘᴏᴛ (10.0x)!</b>\n\n"
                    f"{mention_html(uid, uname)} cleared all 6 steps and won <b>+{fmt_cents(run.payout_cents)}</b> Wallet! 🔥",
                )
            else:
                await query.answer("🔴 RED LIGHT — CAUGHT!", show_alert=True)
                await _edit_safe(
                    query,
                    f"🔴 <b>𝐑ᴇᴅ 𝐋ɪɢʜᴛ — 𝐂ᴀᴜɢʜᴛ!</b>\n\n"
                    f"{mention_html(uid, uname)} moved on Red Light and lost <b>{fmt_cents(run.bet_cents)}</b>. Try `/redlight` again!",
                )
            return
