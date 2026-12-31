"""OLIVIA ARCADE — Telegram Handlers & Inline UI (Ego Networks).

Zero-load, pure-Python interactive games with Bot API 9.4 colored buttons:
- /games                        — Unified OLIVIA Arcade Hub (bridged with /game)
- /undercover                   — Undercover Impostor (60s lobby, multi-round, open controls)
- /battle [bet]                 — 1v1 Roast Battle Arena (guaranteed Draw/Cancel refunds)
- /kbc                          — Olivia Hotseat — Desi KBC (10-level ladder + 3 lifelines)
- /wordseek | /workseek | /ws   — WordSeek 5-letter Wordle (Free Mode + Paid Challenge Mode)
- /redlight [bet]               — Crimson Red-Light Vault (step-multiplier + Cash Out)
- /uno                          — OLIVIA UNO (2-6 players, 60s lobby, private hand peek & quick-play)
- /ludo                         — OLIVIA Ludo (2-4 players, 60s lobby, 28-tile race, capture & bonus roll)
"""

from __future__ import annotations

import asyncio
import html
import json
import io
import logging
import random

from telegram import InlineKeyboardMarkup, InputMediaPhoto, Update, WebAppInfo
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import ContextTypes

from adapters.telegram.ui.card_maker import mention_html, render_ttt_board
from adapters.telegram.ui.keyboards import _btn, game_center_kb
from adapters.telegram.ui.typography import stylize_ego
from config.settings import Settings
from core.ai_router import AIRouter
from db.mongo import MongoManager
from modules.game.arcade import (
    KBC_LADDER_CENTS,
    LUDO_TRACK_LEN,
    REDLIGHT_STEPS,
    UNO_COLOR_EMOJI,
    UNO_COLOR_NAME,
    KBCManager,
    LudoGame,
    LudoManager,
    RedLightManager,
    RoastBattleManager,
    UndercoverGame,
    UndercoverManager,
    UnoGame,
    UnoManager,
    WordSeekGame,
    WordSeekManager,
    fmt_uno_card,
    uno_card_code,
)
from modules.game.service import GameService
from modules.game.ttt import TTTGame, TTTManager, choose_bot_move
from adapters.telegram.ui.typography import fmt_cents

logger = logging.getLogger("olivia.arcade")

UNDERCOVER_CIVILIAN_REWARD = 25_000   # $250 each
UNDERCOVER_IMPOSTOR_REWARD = 40_000   # $400
UNO_WIN_REWARD = 35_000               # $350
LUDO_WIN_REWARD = 30_000              # $300
TTT_WIN_REWARD = 15_000               # $150
LOBBY_TIMEOUT_SECONDS = 60


class ArcadeHandlers:
    def __init__(self, mongo: MongoManager, settings: Settings, router: AIRouter) -> None:
        self.mongo = mongo
        self.settings = settings
        self.router = router
        self.game = GameService(mongo.db)

        self.undercover = UndercoverManager()
        self.battle = RoastBattleManager()
        self.kbc = KBCManager()
        self.wordseek = WordSeekManager()
        self.redlight = RedLightManager()
        self.uno = UnoManager()
        self.ludo = LudoManager()
        self.ttt = TTTManager()

        # Strong references to active lobby timer tasks so asyncio never drops them
        self._tasks: set[asyncio.Task] = set()

    def _spawn(self, coro) -> asyncio.Task:
        t = asyncio.create_task(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)
        return t

    async def _credit(self, uid: int, name: str, cents: int) -> None:
        if cents <= 0:
            return
        await self.game.get_or_create_account(uid, name or "Player")
        await self.mongo.db.game_accounts.update_one(
            {"user_id": uid},
            {"$inc": {"wallet_cents": cents}},
        )

    async def _debit(self, uid: int, name: str, cents: int) -> tuple[bool, int]:
        acc = await self.game.get_or_create_account(uid, name or "Player")
        bal = int(acc.get("wallet_cents", 0))
        if bal < cents:
            return False, bal
        await self.mongo.db.game_accounts.update_one(
            {"user_id": uid},
            {"$inc": {"wallet_cents": -cents}},
        )
        return True, bal - cents

    # ===================== UNIFIED /GAMES HUB =====================

    def _hub_text(self) -> str:
        return (
            f"🕹️ <b>{stylize_ego('OLIVIA ARCADE HUB')}</b>\n\n"
            "<b>Original &amp; Classic Group Games — Zero Lag, Real Wallet Rewards:</b>\n\n"
            "🕵️ <b>/undercover</b> — 3–8P Social Deduction (60s lobby, multi-round)\n"
            "🎤 <b>/battle [bet]</b> — 1v1 Roast Battle + Olivia Judge (Draw/Cancel refund)\n"
            "🎲 <b>/ludo</b> — Fast 2–4P Ludo Race (+$300 Winner Reward)\n"
            "🧠 <b>/kbc</b> — Desi KBC Hotseat ($100 → $10,000 + 3 Lifelines)\n"
            "🔤 <b>/wordseek</b> <i>(/workseek, /ws)</i> — Free &amp; Paid 2.5x Challenge\n"
            "🚦 <b>/redlight [bet]</b> — High-Stakes Vault Dash (Up to 10x)\n"
            "❌ <b>/ttt</b> — Live-Board Tic-Tac-Toe (vs Olivia AI / 1v1 PvP)\n\n"
            "🏦 <i>Also live:</i> <b>/heist</b> (Team Vault) • <b>/quiz</b> (Anime Quiz) • <b>/game</b> (Economy)"
        )

    def _hub_kb(self, is_private: bool = False) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup([
            [
                _btn("❌ 𝐓ɪᴄ-𝐓ᴀᴄ-𝐓ᴏᴇ", callback_data="arc:launch:ttt", style="danger"),
                _btn("🕵️ 𝐔ɴᴅᴇʀᴄᴏᴠᴇʀ", callback_data="arc:launch:undercover", style="primary"),
            ],
            [
                _btn("🎲 𝐋ᴜᴅᴏ", callback_data="arc:launch:ludo", style="success"),
                _btn("🧠 𝐊𝐁𝐂 𝐇ᴏᴛsᴇᴀᴛ", callback_data="arc:launch:kbc", style="primary"),
            ],
            [
                _btn("🔤 𝐖ᴏʀᴅ𝐒ᴇᴇᴋ", callback_data="arc:launch:wordseek", style="success"),
                _btn("🚦 𝐑ᴇᴅ-𝐋ɪɢʜᴛ ($100)", callback_data="arc:launch:redlight", style="danger"),
            ],
            [
                _btn(
                    "🌌 🌌 Olivia Web Arena (9 Games)",
                    web_app=WebAppInfo(url=(getattr(self.settings, "arcade_webapp_url", "") or "https://mrnobi-coder.github.io/OLIVIAA/")),
                    style="primary",
                ) if is_private else _btn(
                    "🌌 🌌 Olivia Web Arena (9 Games)",
                    url=(getattr(self.settings, "arcade_webapp_url", "") or "https://mrnobi-coder.github.io/OLIVIAA/"),
                    style="primary",
                ),
            ],
            [
                _btn("💰 𝐄ᴄᴏɴᴏᴍʏ (/game)", callback_data="arc:econ"),
            ],
        ])


    async def cmd_arcade(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Launch OLIVIA Web Arena (5-Game Obsidian Arcade: Ludo, UNO, Carrom, Snakes, Mines)."""
        if not update.message:
            return
        base_url = (getattr(self.settings, "arcade_webapp_url", "") or "https://mrnobi-coder.github.io/OLIVIAA/").rstrip("/")
        is_private = bool(update.effective_chat and update.effective_chat.type == "private")
        rcode = f"OLV-{random.randint(1000, 9999)}"
        text = (
            f"🌌 <b>{stylize_ego('OLIVIA WEB ARENA — 9 LUXURY GAMES')}</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "🎲 <b>Ludo Imperial</b> — 2–4P Obsidian Board\n"
            "🃏 <b>UNO Royale</b> — Curved Fan Cards &amp; +2/+4 Stack\n"
            "🎯 <b>Carrom Pro</b> — Teak Physics &amp; Red Queen\n"
            "🐍 <b>Snakes &amp; Ladders</b> — Neon 10×10 Race\n"
            "💎 <b>Mines VIP</b> — 5×5 Multiplier Cashout\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"🔑 <b>Room Code:</b> <code>{rcode}</code>\n"
            "<i>Open in DM to auto-sync your winnings straight to your Olivia Wallet!</i>"
        )
        def _open_btn(label: str, game_key: str, style: str = "primary"):
            target = f"{base_url}/?game={game_key}&room={rcode}"
            if is_private:
                return _btn(label, web_app=WebAppInfo(url=target), style=style)
            return _btn(label, url=target, style=style)

        kb = InlineKeyboardMarkup([
            [_open_btn("🚀 𝐋ᴀᴜɴᴄʜ 𝐅ᴜʟʟ 𝐀ʀᴇɴᴀ", "ludo", "primary")],
            [_open_btn("🃏 𝐔𝐍𝐎 𝐑ᴏʏᴀʟᴇ", "uno", "primary"), _open_btn("🎲 𝐋ᴜᴅᴏ", "ludo", "success")],
            [_open_btn("🎯 𝐂ᴀʀʀᴏᴍ", "carrom", "success"), _open_btn("💎 𝐌ɪɴᴇs 𝐕𝐈𝐏", "mines", "danger")],
        ])
        await update.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)

    async def handle_web_app_data(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        """Receive Telegram.WebApp.sendData() from OLIVIA Web Arena and credit real $ wallet."""
        msg = update.message
        if not msg or not msg.web_app_data or not update.effective_user:
            return
        u = update.effective_user
        try:
            payload = json.loads(msg.web_app_data.data or "{}")
        except Exception:
            return
        if payload.get("type") != "arcade_sync":
            return
        won_dollars = int(payload.get("won") or 0)
        won_dollars = max(0, min(won_dollars, 5000))  # Safe anti-abuse cap per sync
        room = html.escape(str(payload.get("room") or "OLV-SOLO")[:12])
        if won_dollars <= 0:
            await msg.reply_text(
                f"🌌 <b>{stylize_ego('OLIVIA ARENA SYNC')}</b>\n"
                f"• Room: <code>{room}</code>\n"
                "• No new winnings to claim yet — win a match or cash out in Mines VIP first!",
                parse_mode=ParseMode.HTML,
            )
            return
        cents = won_dollars * 100
        await self._credit(u.id, u.first_name or "Player", cents)
        acc = await self.game.get_or_create_account(u.id, u.first_name or "Player")
        bal = fmt_cents(int(acc.get("wallet_cents", 0)))
        await msg.reply_text(
            f"🏆 <b>{stylize_ego('OLIVIA ARENA — WALLET SYNCED!')}</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"• <b>Player:</b> {mention_html(u.id, u.first_name or 'Player')}\n"
            f"• <b>Room:</b> <code>{room}</code>\n"
            f"• <b>Credited:</b> <b>+${won_dollars:,}</b>\n"
            f"• <b>New Balance:</b> <b>{bal}</b>",
            parse_mode=ParseMode.HTML,
        )

    async def cmd_games(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message:
            return
        await update.message.reply_text(
            self._hub_text(),
            parse_mode=ParseMode.HTML,
            reply_markup=self._hub_kb(is_private=bool(update.effective_chat and update.effective_chat.type == 'private')),
        )

    # ===================== 1. UNDERCOVER IMPOSTOR =====================

    def _uc_lobby_text(self, g: UndercoverGame) -> str:
        plist = "\n".join(
            f"  {i + 1}. {mention_html(uid, name)}"
            for i, (uid, name) in enumerate(g.players.items())
        )
        return (
            f"🕵️ <b>{stylize_ego('UNDERCOVER IMPOSTOR')} — LOBBY</b>\n\n"
            f"👥 <b>Players ({len(g.players)}/8):</b>\n{plist}\n\n"
            f"⏱️ <b>Join Window:</b> 60 seconds (auto-starts at 3+ players)\n"
            f"🔓 <b>Controls:</b> Open to all joined players!\n"
            f"💰 <b>Rewards:</b> +$250 each (Civilians) | +$400 (Impostor)\n\n"
            "<i>Tap Join below! Any joined player can start once 3+ join.</i>"
        )

    def _uc_lobby_kb(self, g: UndercoverGame) -> InlineKeyboardMarkup:
        rows = [
            [
                _btn(f"🤝 𝐉ᴏɪɴ ({len(g.players)}/8)", callback_data="arc:uc:join", style="success"),
                _btn("🚪 𝐋ᴇᴀᴠᴇ", callback_data="arc:uc:leave"),
            ]
        ]
        if len(g.players) >= 3:
            rows.append([_btn("🚀 𝐒ᴛᴀʀᴛ 𝐍ᴏᴡ", callback_data="arc:uc:start", style="primary")])
        rows.append([_btn("🛑 𝐂ᴀɴᴄᴇʟ 𝐋ᴏʙʙʏ", callback_data="arc:uc:cancel", style="danger")])
        return InlineKeyboardMarkup(rows)

    def _uc_clue_text(self, g: UndercoverGame, note: str = "") -> str:
        alive_str = ", ".join(mention_html(uid, g.players[uid]) for uid in g.players if uid in g.alive)
        elim_str = (
            "\n💀 <b>Eliminated:</b> " + ", ".join(html.escape(g.players[uid]) for uid in g.eliminated)
            if g.eliminated
            else ""
        )
        prefix = f"{note}\n\n" if note else ""
        return (
            f"{prefix}"
            f"🕵️ <b>{stylize_ego('UNDERCOVER')} — ROUND {g.round_num} (CLUE PHASE)</b>\n\n"
            f"🟢 <b>Alive ({len(g.alive)}):</b> {alive_str}{elim_str}\n\n"
            "1️⃣ Tap <b>🔐 Reveal My Word</b> (private popup only YOU can see).\n"
            "2️⃣ Everyone gives a <b>1-line clue</b> in chat — don't say your word!\n"
            "3️⃣ When ready, <b>any alive player</b> can tap <b>🗳️ Start Voting</b>."
        )

    def _uc_clue_kb(self) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup([
            [_btn("🔐 𝐑ᴇᴠᴇᴀʟ 𝐌ʏ 𝐖ᴏʀᴅ", callback_data="arc:uc:word", style="primary")],
            [
                _btn("🗳️ 𝐒ᴛᴀʀᴛ 𝐕ᴏᴛɪɴɢ", callback_data="arc:uc:openvote", style="success"),
                _btn("🛑 𝐄ɴᴅ 𝐆ᴀᴍᴇ", callback_data="arc:uc:cancel", style="danger"),
            ],
        ])

    def _uc_vote_text(self, g: UndercoverGame) -> str:
        voted = len(g.votes)
        total = len(g.alive)
        tally = "\n".join(
            f"• {mention_html(uid, g.players[uid])} — <b>{sum(1 for v in g.votes.values() if v == uid)}</b> vote(s)"
            for uid in g.players
            if uid in g.alive
        )
        return (
            f"🗳️ <b>{stylize_ego('UNDERCOVER')} — ROUND {g.round_num} VOTING</b>\n\n"
            f"Votes cast: <b>{voted}/{total}</b>\n\n{tally}\n\n"
            "<i>Tap the player you suspect! Any alive player can tally once ready.</i>"
        )

    def _uc_vote_kb(self, g: UndercoverGame) -> InlineKeyboardMarkup:
        rows = []
        items = [(uid, g.players[uid]) for uid in g.players if uid in g.alive]
        for i in range(0, len(items), 2):
            row = [
                _btn(f"🎯 {name[:14]}", callback_data=f"arc:uc:vote:{uid}", style="primary")
                for uid, name in items[i : i + 2]
            ]
            rows.append(row)
        rows.append([
            _btn("🔐 𝐌ʏ 𝐖ᴏʀᴅ", callback_data="arc:uc:word"),
            _btn("🏁 𝐓ᴀʟʟʏ 𝐕ᴏᴛᴇs", callback_data="arc:uc:tally", style="danger"),
        ])
        return InlineKeyboardMarkup(rows)

    async def _uc_lobby_timer(self, chat_id: int, msg_id: int, bot) -> None:
        try:
            await asyncio.sleep(LOBBY_TIMEOUT_SECONDS)
            g = self.undercover.get(chat_id)
            if not g or g.phase != "lobby" or g.lobby_msg_id != msg_id:
                return
            if len(g.players) >= 3:
                ok, _, started = self.undercover.start(chat_id)
                if ok and started:
                    try:
                        await bot.edit_message_text(
                            chat_id=chat_id,
                            message_id=msg_id,
                            text=self._uc_clue_text(started, note="⏱️ <b>60s Lobby Timer Up — Auto-Starting Match!</b>"),
                            parse_mode=ParseMode.HTML,
                            reply_markup=self._uc_clue_kb(),
                        )
                    except BadRequest:
                        await bot.send_message(
                            chat_id=chat_id,
                            text=self._uc_clue_text(started, note="⏱️ <b>60s Lobby Timer Up — Auto-Starting Match!</b>"),
                            parse_mode=ParseMode.HTML,
                            reply_markup=self._uc_clue_kb(),
                        )
            else:
                self.undercover.cancel(chat_id)
                try:
                    await bot.edit_message_text(
                        chat_id=chat_id,
                        message_id=msg_id,
                        text="⏱️ <b>Undercover Lobby Expired</b> (needed at least 3 players in 60s). Use /undercover to start again!",
                        parse_mode=ParseMode.HTML,
                    )
                except BadRequest:
                    pass
        except Exception as e:
            logger.debug("Undercover timer error: %s", e)

    async def cmd_undercover(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not update.effective_chat:
            return
        if update.effective_chat.type == "private":
            await update.message.reply_text("🕵️ Undercover is a multiplayer party game — add me to a group and run /undercover!")
            return
        u = update.effective_user
        ok, msg, g = self.undercover.create(update.effective_chat.id, u.id, u.first_name or "Player")
        if not ok or not g:
            await update.message.reply_text(f"⚠️ {msg}")
            return
        sent = await update.message.reply_text(
            self._uc_lobby_text(g),
            parse_mode=ParseMode.HTML,
            reply_markup=self._uc_lobby_kb(g),
        )
        g.lobby_msg_id = sent.message_id
        self._spawn(self._uc_lobby_timer(update.effective_chat.id, sent.message_id, context.bot))

    # ===================== 2. ROAST BATTLE ARENA =====================

    async def _refund_battle(self, b) -> str:
        refunded: list[str] = []
        if b.staked_a:
            await self._credit(b.challenger_id, b.challenger_name, b.bet_cents)
            b.staked_a = False
            refunded.append(mention_html(b.challenger_id, b.challenger_name))
        if b.staked_b:
            await self._credit(b.opponent_id, b.opponent_name, b.bet_cents)
            b.staked_b = False
            refunded.append(mention_html(b.opponent_id, b.opponent_name))
        if not refunded:
            return ""
        return f"\n💰 <b>Full Refund:</b> {fmt_cents(b.bet_cents)} returned to {' &amp; '.join(refunded)}!"

    async def cmd_battle(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not update.effective_chat:
            return
        if update.effective_chat.type == "private":
            await update.message.reply_text("🎤 Roast Battle works in groups! Reply to someone's message with `/battle 100`.")
            return
        reply = update.message.reply_to_message
        if not reply or not reply.from_user or reply.from_user.is_bot:
            await update.message.reply_text(
                "🎤 <b>How to start a Roast Battle:</b>\nReply to your rival's message with <code>/battle 100</code> (bet $50–$1,000).",
                parse_mode=ParseMode.HTML,
            )
            return
        challenger = update.effective_user
        opponent = reply.from_user
        if challenger.id == opponent.id:
            await update.message.reply_text("😂 Khud se roast battle ladoge kya? Kisi aur ko reply karo!")
            return

        bet_dollars = 100
        if context.args:
            try:
                bet_dollars = int(context.args[0].replace("$", "").strip())
            except ValueError:
                bet_dollars = 100
        bet_dollars = max(50, min(1000, bet_dollars))
        bet_cents = bet_dollars * 100

        acc = await self.game.get_or_create_account(challenger.id, challenger.first_name or "Fighter A")
        if int(acc.get("wallet_cents", 0)) < bet_cents:
            await update.message.reply_text(
                f"💸 Not enough Wallet cash! You need {fmt_cents(bet_cents)} (you have {fmt_cents(int(acc.get('wallet_cents', 0)))})."
            )
            return

        ok, msg, b = self.battle.create(
            update.effective_chat.id,
            challenger.id,
            challenger.first_name or "Fighter A",
            opponent.id,
            opponent.first_name or "Fighter B",
            bet_cents,
        )
        if not ok or not b:
            await update.message.reply_text(f"⚠️ {msg}")
            return

        kb = InlineKeyboardMarkup([
            [
                _btn(f"🔥 𝐀ᴄᴄᴇᴘᴛ ({fmt_cents(bet_cents)})", callback_data="arc:bt:accept", style="success"),
                _btn("🏃 𝐃ᴇᴄʟɪɴᴇ", callback_data="arc:bt:decline", style="danger"),
            ]
        ])
        await update.message.reply_text(
            f"🎤 <b>{stylize_ego('ROAST BATTLE ARENA')}</b>\n\n"
            f"⚔️ {mention_html(challenger.id, challenger.first_name or 'Fighter A')} challenged "
            f"{mention_html(opponent.id, opponent.first_name or 'Fighter B')}!\n\n"
            f"💰 <b>Stake:</b> {fmt_cents(bet_cents)} each (Pot: <b>{fmt_cents(bet_cents * 2)}</b>)\n"
            f"🛡️ <i>Draw ya Cancel hone par dono ke paise 100% refund honge.</i>\n"
            f"🔥 <b>Rules:</b> 2 roast lines each in chat → Group Vote + Olivia Judge!",
            parse_mode=ParseMode.HTML,
            reply_markup=kb,
        )

    def _battle_vote_text(self, b) -> str:
        va = sum(1 for v in b.votes.values() if v == "a")
        vb = sum(1 for v in b.votes.values() if v == "b")
        la = "\n".join(f"  › {html.escape(x)}" for x in b.lines_a)
        lb = "\n".join(f"  › {html.escape(x)}" for x in b.lines_b)
        return (
            f"🎤 <b>{stylize_ego('ROAST BATTLE')} — CROWD VOTING!</b>\n\n"
            f"🔴 <b>{mention_html(b.challenger_id, b.challenger_name)}</b> ({va} votes):\n{la}\n\n"
            f"🔵 <b>{mention_html(b.opponent_id, b.opponent_name)}</b> ({vb} votes):\n{lb}\n\n"
            f"💰 <b>Pot:</b> {fmt_cents(b.bet_cents * 2)} (Draw = Full Refund)\n"
            "<i>Group members, vote below! Tap Verdict when ready.</i>"
        )

    def _battle_vote_kb(self, b) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup([
            [
                _btn(f"🔴 {b.challenger_name[:12]}", callback_data="arc:bt:vote:a", style="primary"),
                _btn(f"🔵 {b.opponent_name[:12]}", callback_data="arc:bt:vote:b", style="success"),
            ],
            [
                _btn("⚖️ 𝐎ʟɪᴠɪᴀ 𝐕ᴇʀᴅɪᴄᴛ", callback_data="arc:bt:finish", style="danger"),
                _btn("🛑 𝐂ᴀɴᴄᴇʟ & 𝐑ᴇғᴜɴᴅ", callback_data="arc:bt:cancel"),
            ],
        ])

    # ===================== 3. OLIVIA HOTSEAT — DESI KBC =====================

    def _kbc_text(self, g, user_name: str, extra_note: str = "") -> str:
        cat, qtext, opts, _, _ = self.kbc.current_question(g)
        prize = KBC_LADDER_CENTS[g.level]
        safe = self.kbc.earned_cents(g)
        letters = ("A", "B", "C", "D")
        opt_lines = "\n".join(
            f"  <b>{letters[i]}.</b> {'— <i>eliminated</i>' if i in g.hidden_opts else html.escape(opts[i])}"
            for i in range(4)
        )
        note_block = f"\n\n{extra_note}" if extra_note else ""
        return (
            f"🧠 <b>{stylize_ego('OLIVIA HOTSEAT')} — Q{g.level + 1}/10</b>\n"
            f"👤 Player: <b>{html.escape(user_name)}</b> | 📚 {cat}\n"
            f"💎 For: <b>{fmt_cents(prize)}</b> | 💼 Earned: <b>{fmt_cents(safe)}</b>\n\n"
            f"<b>{html.escape(qtext)}</b>\n\n{opt_lines}{note_block}"
        )

    def _kbc_kb(self, g) -> InlineKeyboardMarkup:
        uid = g.user_id
        letters = ("A", "B", "C", "D")
        row1, row2 = [], []
        for i in range(4):
            if i in g.hidden_opts:
                continue
            b = _btn(f"🔹 {letters[i]}", callback_data=f"arc:kbc:ans:{uid}:{i}", style="primary")
            (row1 if i < 2 else row2).append(b)
        rows = [r for r in (row1, row2) if r]
        life_row = []
        if not g.used_5050:
            life_row.append(_btn("✂️ 50:50", callback_data=f"arc:kbc:5050:{uid}"))
        if not g.used_poll:
            life_row.append(_btn("📊 𝐏ᴏʟʟ", callback_data=f"arc:kbc:poll:{uid}"))
        if not g.used_olivia:
            life_row.append(_btn("💬 𝐀sᴋ 𝐎ʟɪᴠɪᴀ", callback_data=f"arc:kbc:ask:{uid}"))
        if life_row:
            rows.append(life_row)
        earned = self.kbc.earned_cents(g)
        quit_label = f"💰 𝐐ᴜɪᴛ & 𝐓ᴀᴋᴇ {fmt_cents(earned)}" if earned > 0 else "🛑 𝐐ᴜɪᴛ"
        rows.append([_btn(quit_label, callback_data=f"arc:kbc:quit:{uid}", style="success" if earned > 0 else "danger")])
        return InlineKeyboardMarkup(rows)

    async def cmd_kbc(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not update.effective_chat:
            return
        u = update.effective_user
        g = self.kbc.start(u.id, update.effective_chat.id)
        await update.message.reply_text(
            self._kbc_text(g, u.first_name or "Player"),
            parse_mode=ParseMode.HTML,
            reply_markup=self._kbc_kb(g),
        )

    # ===================== 4. WORDSEEK (FREE + PAID CHALLENGE) =====================

    def _ws_mode_text(self) -> str:
        return (
            f"🔤 <b>{stylize_ego('WORDSEEK')} — SELECT MODE</b>\n\n"
            "Guess the secret <b>5-letter English word</b> in 6 tries!\n"
            "🟩 Correct spot • 🟨 Wrong spot • ⬜ Not in word\n\n"
            "🆓 <b>Normal Mode (Free):</b> Whole group plays — solver wins <b>+$150</b>\n"
            "💎 <b>Paid Challenge (Solo):</b> Stake cash from Wallet — solve in 6 tries for <b>2.5x Payout!</b>\n"
            "<i>Tip: You can also run <code>/ws 200</code> for a custom bet ($50–$2,000).</i>"
        )

    def _ws_mode_kb(self) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup([
            [_btn("🆓 𝐍ᴏʀᴍᴀʟ 𝐅ʀᴇᴇ (+$150)", callback_data="arc:ws:start:free:0", style="success")],
            [
                _btn("💎 $100 → $250", callback_data="arc:ws:start:paid:100", style="primary"),
                _btn("🔥 $250 → $625", callback_data="arc:ws:start:paid:250", style="danger"),
            ],
            [_btn("👑 𝐇ɪɢʜ-𝐑ᴏʟʟᴇʀ $500 → $1,250", callback_data="arc:ws:start:paid:500", style="danger")],
        ])

    def _ws_text(self, g: WordSeekGame) -> str:
        rows = [
            f"{i + 1}. <code>{w}</code>  {grid}  <i>({html.escape(name)})</i>"
            for i, (w, grid, name) in enumerate(g.guesses)
        ]
        board = "\n".join(rows) if rows else "<i>No guesses yet — send any 5-letter English word in chat!</i>"
        mode_tag = (
            f"💎 <b>Paid Challenge</b> ({mention_html(g.owner_id, g.owner_name)}) | Stake: <b>{fmt_cents(g.bet_cents)}</b> → Win <b>{fmt_cents(g.reward_cents)}</b>"
            if g.mode == "paid"
            else f"🆓 <b>Normal Mode</b> | Reward: <b>{fmt_cents(g.reward_cents)}</b>"
        )
        return (
            f"🔤 <b>{stylize_ego('WORDSEEK')}</b> ({len(g.guesses)}/{g.max_tries})\n"
            f"{mode_tag}\n\n"
            f"{board}\n\n"
            "🟩 Exact • 🟨 Present • ⬜ Absent"
        )

    def _ws_kb(self, g: WordSeekGame) -> InlineKeyboardMarkup:
        cancel_lbl = "🛑 𝐂ᴀɴᴄᴇʟ (𝐑ᴇғᴜɴᴅ)" if (g.mode == "paid" and len(g.guesses) == 0) else "🛑 𝐆ɪᴠᴇ 𝐔ᴘ"
        return InlineKeyboardMarkup([[_btn(cancel_lbl, callback_data="arc:ws:cancel", style="danger")]])

    async def cmd_wordseek(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_chat or not update.effective_user:
            return
        chat_id = update.effective_chat.id
        u = update.effective_user

        existing = self.wordseek.get(chat_id)
        if existing:
            await update.message.reply_text(
                self._ws_text(existing),
                parse_mode=ParseMode.HTML,
                reply_markup=self._ws_kb(existing),
            )
            return

        # Direct custom paid bet: /ws 200 or /wordseek 200 or /workseek 200
        if context.args:
            arg = context.args[0].replace("$", "").strip().lower()
            if arg in ("free", "normal"):
                _, g = self.wordseek.start(chat_id, mode="free")
                await update.message.reply_text(self._ws_text(g), parse_mode=ParseMode.HTML, reply_markup=self._ws_kb(g))
                return
            try:
                bet_dollars = int(arg)
                bet_dollars = max(50, min(2000, bet_dollars))
                bet_cents = bet_dollars * 100
                ok_pay, bal = await self._debit(u.id, u.first_name or "Player", bet_cents)
                if not ok_pay:
                    await update.message.reply_text(
                        f"💸 Not enough Wallet cash! Need {fmt_cents(bet_cents)}, you have {fmt_cents(bal)}."
                    )
                    return
                _, g = self.wordseek.start(
                    chat_id,
                    mode="paid",
                    owner_id=u.id,
                    owner_name=u.first_name or "Player",
                    bet_cents=bet_cents,
                )
                await update.message.reply_text(self._ws_text(g), parse_mode=ParseMode.HTML, reply_markup=self._ws_kb(g))
                return
            except ValueError:
                pass

        await update.message.reply_text(
            self._ws_mode_text(),
            parse_mode=ParseMode.HTML,
            reply_markup=self._ws_mode_kb(),
        )

    # ===================== 5. CRIMSON RED-LIGHT VAULT =====================

    def _rl_text(self, run, user_name: str, status_line: str = "") -> str:
        bar = "".join("🟢" if i < run.step else "⬜" for i in range(len(REDLIGHT_STEPS)))
        nxt = REDLIGHT_STEPS[run.step][0] if run.step < len(REDLIGHT_STEPS) else 10.0
        extra = f"\n\n{status_line}" if status_line else ""
        return (
            f"🚦 <b>{stylize_ego('CRIMSON RED-LIGHT VAULT')}</b>\n"
            f"👤 Runner: <b>{html.escape(user_name)}</b>\n\n"
            f"Track: {bar} ({run.step}/{len(REDLIGHT_STEPS)})\n"
            f"💰 Bet: <b>{fmt_cents(run.bet_cents)}</b> | Current: <b>{run.current_multiplier:.1f}x ({fmt_cents(run.payout_cents)})</b>\n"
            f"🎯 Next Step: <b>{nxt:.1f}x</b>{extra}"
        )

    def _rl_kb(self, run) -> InlineKeyboardMarkup:
        uid = run.user_id
        btns = [_btn("🏃 𝐃ᴀsʜ 𝐅ᴏʀᴡᴀʀᴅ", callback_data=f"arc:rl:dash:{uid}", style="danger")]
        if run.step > 0:
            btns.append(_btn(f"💰 𝐂ᴀsʜ 𝐎ᴜᴛ ({fmt_cents(run.payout_cents)})", callback_data=f"arc:rl:cash:{uid}", style="success"))
        return InlineKeyboardMarkup([btns])

    async def cmd_redlight(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not update.effective_chat:
            return
        u = update.effective_user
        bet_dollars = 100
        if context.args:
            try:
                bet_dollars = int(context.args[0].replace("$", "").strip())
            except ValueError:
                bet_dollars = 100
        bet_dollars = max(50, min(2000, bet_dollars))
        bet_cents = bet_dollars * 100

        ok_pay, bal = await self._debit(u.id, u.first_name or "Player", bet_cents)
        if not ok_pay:
            await update.message.reply_text(
                f"💸 Not enough Wallet cash! Need {fmt_cents(bet_cents)}, you have {fmt_cents(bal)}."
            )
            return

        run = self.redlight.start(u.id, update.effective_chat.id, bet_cents)
        await update.message.reply_text(
            self._rl_text(run, u.first_name or "Player", "🟢 Green Light! Dash forward or Cash Out anytime after Step 1."),
            parse_mode=ParseMode.HTML,
            reply_markup=self._rl_kb(run),
        )

    # ===================== 6. OLIVIA UNO =====================

    def _uno_lobby_text(self, g: UnoGame) -> str:
        plist = "\n".join(
            f"  {i + 1}. {mention_html(uid, name)}"
            for i, (uid, name) in enumerate(g.players.items())
        )
        return (
            f"🃏 <b>{stylize_ego('OLIVIA UNO')} — LOBBY</b>\n\n"
            f"👥 <b>Players ({len(g.players)}/6):</b>\n{plist}\n\n"
            f"⏱️ <b>Join Window:</b> 60 seconds (auto-starts at 2+ players)\n"
            f"💰 <b>Winner Reward:</b> +{fmt_cents(UNO_WIN_REWARD)} Wallet\n\n"
            "<i>Tap Join below! Any joined player can start once 2+ join.</i>"
        )

    def _uno_lobby_kb(self, g: UnoGame) -> InlineKeyboardMarkup:
        rows = [[_btn(f"🤝 𝐉ᴏɪɴ 𝐔𝐍𝐎 ({len(g.players)}/6)", callback_data="arc:uno:join", style="success")]]
        if len(g.players) >= 2:
            rows.append([_btn("🚀 𝐒ᴛᴀʀᴛ 𝐔𝐍𝐎", callback_data="arc:uno:start", style="primary")])
        rows.append([_btn("🛑 𝐂ᴀɴᴄᴇʟ", callback_data="arc:uno:cancel", style="danger")])
        return InlineKeyboardMarkup(rows)

    def _uno_board_text(self, g: UnoGame) -> str:
        dir_arrow = "➡️ Clockwise" if g.direction == 1 else "⬅️ Reverse"
        cur_uid = g.current_uid
        players_lines = []
        for uid in g.order:
            cnt = len(g.hands.get(uid, []))
            marker = "👉 " if uid == cur_uid else "   "
            uno_badge = " 🔥<b>UNO!</b>" if cnt == 1 else ""
            players_lines.append(f"{marker}{mention_html(uid, g.players[uid])} — <b>{cnt}</b> 🃏{uno_badge}")
        return (
            f"🃏 <b>{stylize_ego('OLIVIA UNO')}</b> ({dir_arrow})\n\n"
            f"🎴 <b>Top Card:</b> {fmt_uno_card(g.top_card)}  |  <b>Active Color:</b> {UNO_COLOR_EMOJI[g.active_color]} {UNO_COLOR_NAME[g.active_color]}\n"
            f"📢 <i>{html.escape(g.last_action)}</i>\n\n"
            + "\n".join(players_lines)
            + f"\n\n🎯 <b>Turn:</b> {mention_html(cur_uid, g.players[cur_uid])}\n"
            "<i>Tap <b>My Cards</b> to peek privately, tap <b>Auto-Play</b> / <b>Draw</b>, or type a card code (e.g. <code>R7</code>, <code>B+2</code>, <code>W Red</code>).</i>"
        )

    def _uno_board_kb(self) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup([
            [
                _btn("👀 𝐌ʏ 𝐂ᴀʀᴅs", callback_data="arc:uno:hand", style="primary"),
                _btn("⚡ 𝐀ᴜᴛᴏ-𝐏ʟᴀʏ", callback_data="arc:uno:auto", style="success"),
            ],
            [
                _btn("📥 𝐃ʀᴀᴡ 𝐂ᴀʀᴅ", callback_data="arc:uno:draw"),
                _btn("🛑 𝐄ɴᴅ 𝐌ᴀᴛᴄʜ", callback_data="arc:uno:cancel", style="danger"),
            ],
        ])

    async def _uno_lobby_timer(self, chat_id: int, msg_id: int, bot) -> None:
        try:
            await asyncio.sleep(LOBBY_TIMEOUT_SECONDS)
            g = self.uno.get(chat_id)
            if not g or g.phase != "lobby" or g.lobby_msg_id != msg_id:
                return
            if len(g.players) >= 2:
                ok, _, started = self.uno.start(chat_id)
                if ok and started:
                    try:
                        await bot.edit_message_text(
                            chat_id=chat_id,
                            message_id=msg_id,
                            text=self._uno_board_text(started),
                            parse_mode=ParseMode.HTML,
                            reply_markup=self._uno_board_kb(),
                        )
                    except BadRequest:
                        await bot.send_message(
                            chat_id=chat_id,
                            text=self._uno_board_text(started),
                            parse_mode=ParseMode.HTML,
                            reply_markup=self._uno_board_kb(),
                        )
            else:
                self.uno.cancel(chat_id)
                try:
                    await bot.edit_message_text(
                        chat_id=chat_id,
                        message_id=msg_id,
                        text="⏱️ <b>UNO Lobby Expired</b> (need at least 2 players in 60s). Use /uno to start again!",
                        parse_mode=ParseMode.HTML,
                    )
                except BadRequest:
                    pass
        except Exception as e:
            logger.debug("UNO timer error: %s", e)

    async def _launch_web_game(
        self,
        update: Update,
        game_key: str,
        title: str,
        emoji: str,
        tagline: str,
        btn_style: str = "primary",
    ) -> None:
        if not update.message:
            return
        base_url = (getattr(self.settings, "arcade_webapp_url", "") or "https://mrnobi-coder.github.io/OLIVIAA/").rstrip("/")
        is_private = bool(update.effective_chat and update.effective_chat.type == "private")
        rcode = f"OLV-{random.randint(1000, 9999)}"
        target = f"{base_url}/?game={game_key}&room={rcode}"
        text = (
            f"{emoji} <b>{title}</b>\n"
            f"{tagline}\n"
            f"🔑 Room: <code>{rcode}</code>"
        )
        if is_private:
            kb = InlineKeyboardMarkup([[_btn(f"▶ Play {title}", web_app=WebAppInfo(url=target), style=btn_style)]])
        else:
            kb = InlineKeyboardMarkup([
                [_btn(f"▶ Play {title}", url=target, style=btn_style)],
            ])
        await update.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=kb)

    async def cmd_uno(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self._launch_web_game(update, "uno", "UNO Royale", "🃏", "Play UNO with friends & EGO Squad AI — curved fan cards, +2/+4 stacking & live emotes.", "primary")

    async def cmd_chess(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self._launch_web_game(update, "chess", "Chess Grandmaster", "♟️", "Obsidian & gold board with legal-move hints, Undo, 2P Pass & Play, and Hard Minimax KAI AI.", "primary")

    async def cmd_carrom(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self._launch_web_game(update, "carrom", "Carrom Pro", "🎯", "Teak & brass board, official Red Queen cover rule, striker fouls & sniper AZAI AI.", "success")

    async def cmd_mines(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self._launch_web_game(update, "mines", "Mines VIP", "💎", "5×5 obsidian vault — uncover emerald gems, dodge bombs & cash out up to 18x.", "danger")

    async def cmd_crash(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self._launch_web_game(update, "crash", "Crash Rocket", "🚀", "Live telemetry rocket multiplier — lock your cashout before mid-air detonation.", "danger")

    async def cmd_snakes(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self._launch_web_game(update, "snakes", "Snakes & Ladders", "🐍", "Neon 10×10 obsidian race with glowing ladders, serpents & EGO Squad bots.", "success")

    async def cmd_2048(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self._launch_web_game(update, "g2048", "2048 Neon", "⚡", "Obsidian-glass 4×4 tile merger with touch-swipe controls & coin milestones.", "primary")

    async def cmd_tap(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self._launch_web_game(update, "fasttap", "Fast Tap Duel", "🔥", "10-second pure reflex battle against Easy / Medium / Hard KAI AI.", "danger")

    # ===================== 7. OLIVIA LUDO =====================

    def _ludo_lobby_text(self, g: LudoGame) -> str:
        plist = "\n".join(
            f"  {i + 1}. {mention_html(uid, name)}"
            for i, (uid, name) in enumerate(g.players.items())
        )
        return (
            f"🎲 <b>{stylize_ego('OLIVIA LUDO')} — LOBBY</b>\n\n"
            f"👥 <b>Players ({len(g.players)}/4):</b>\n{plist}\n\n"
            f"⏱️ <b>Join Window:</b> 60 seconds (auto-starts at 2+ players)\n"
            f"💰 <b>Winner Reward:</b> +{fmt_cents(LUDO_WIN_REWARD)} Wallet\n\n"
            "<i>Tap Join below! Roll 6 or Capture a rival for a Bonus Roll!</i>"
        )

    def _ludo_lobby_kb(self, g: LudoGame) -> InlineKeyboardMarkup:
        rows = [[_btn(f"🤝 𝐉ᴏɪɴ 𝐋ᴜᴅᴏ ({len(g.players)}/4)", callback_data="arc:ludo:join", style="success")]]
        if len(g.players) >= 2:
            rows.append([_btn("🚀 𝐒ᴛᴀʀᴛ 𝐋ᴜᴅᴏ", callback_data="arc:ludo:start", style="primary")])
        rows.append([_btn("🛑 𝐂ᴀɴᴄᴇʟ", callback_data="arc:ludo:cancel", style="danger")])
        return InlineKeyboardMarkup(rows)

    def _ludo_board_text(self, g: LudoGame) -> str:
        cur_uid = g.current_uid
        rows = []
        for uid in g.order:
            pos = g.positions.get(uid, 0)
            col = g.colors.get(uid, "🔴")
            filled = int(round((pos / LUDO_TRACK_LEN) * 10))
            bar = "▰" * filled + "▱" * (10 - filled)
            marker = "👉 " if uid == cur_uid else "   "
            rows.append(f"{marker}{col} {mention_html(uid, g.players[uid])}: <code>[{bar}]</code> <b>{pos}/{LUDO_TRACK_LEN}</b>")
        return (
            f"🎲 <b>{stylize_ego('OLIVIA LUDO')} — LIVE RACE</b>\n"
            f"⭐ Safe Tiles: 7, 14, 21 | 🏠 Finish: {LUDO_TRACK_LEN}\n\n"
            + "\n".join(rows)
            + f"\n\n📢 <i>{html.escape(g.last_action)}</i>\n"
            f"🎯 <b>Turn:</b> {g.colors.get(cur_uid, '🎲')} {mention_html(cur_uid, g.players[cur_uid])}"
        )

    def _ludo_board_kb(self) -> InlineKeyboardMarkup:
        return InlineKeyboardMarkup([
            [
                _btn("🎲 𝐑ᴏʟʟ 𝐃ɪᴄᴇ", callback_data="arc:ludo:roll", style="success"),
                _btn("🛑 𝐄ɴᴅ 𝐌ᴀᴛᴄʜ", callback_data="arc:ludo:cancel", style="danger"),
            ]
        ])

    async def _ludo_lobby_timer(self, chat_id: int, msg_id: int, bot) -> None:
        try:
            await asyncio.sleep(LOBBY_TIMEOUT_SECONDS)
            g = self.ludo.get(chat_id)
            if not g or g.phase != "lobby" or g.lobby_msg_id != msg_id:
                return
            if len(g.players) >= 2:
                ok, _, started = self.ludo.start(chat_id)
                if ok and started:
                    try:
                        await bot.edit_message_text(
                            chat_id=chat_id,
                            message_id=msg_id,
                            text=self._ludo_board_text(started),
                            parse_mode=ParseMode.HTML,
                            reply_markup=self._ludo_board_kb(),
                        )
                    except BadRequest:
                        await bot.send_message(
                            chat_id=chat_id,
                            text=self._ludo_board_text(started),
                            parse_mode=ParseMode.HTML,
                            reply_markup=self._ludo_board_kb(),
                        )
            else:
                self.ludo.cancel(chat_id)
                try:
                    await bot.edit_message_text(
                        chat_id=chat_id,
                        message_id=msg_id,
                        text="⏱️ <b>Ludo Lobby Expired</b> (need at least 2 players in 60s). Use /ludo to start again!",
                        parse_mode=ParseMode.HTML,
                    )
                except BadRequest:
                    pass
        except Exception as e:
            logger.debug("Ludo timer error: %s", e)

    async def cmd_ludo(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        await self._launch_web_game(update, "ludo", "Ludo Imperial", "🎲", "Jewel-toned obsidian board, animated pawns, star safe zones & 2–4P EGO Squad AI.", "success")

    async def cmd_chatludo(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not update.message or not update.effective_user or not update.effective_chat:
            return
        if update.effective_chat.type == "private":
            await update.message.reply_text("🎲 Chat Ludo is a multiplayer group game — add me to a group and run /chatludo!")
            return
        u = update.effective_user
        ok, msg, g = self.ludo.create(update.effective_chat.id, u.id, u.first_name or "Player")
        if not ok or not g:
            await update.message.reply_text(f"⚠️ {msg}")
            return
        sent = await update.message.reply_text(
            self._ludo_lobby_text(g),
            parse_mode=ParseMode.HTML,
            reply_markup=self._ludo_lobby_kb(g),
        )
        g.lobby_msg_id = sent.message_id
        self._spawn(self._ludo_lobby_timer(update.effective_chat.id, sent.message_id, context.bot))

    # ===================== PASSIVE CHAT INPUT INTERCEPTOR =====================

    async def consume_active_game_input(
        self, update: Update, context: ContextTypes.DEFAULT_TYPE, text: str | None = None
    ) -> bool:
        """Intercept chat lines for active Roast Battle, WordSeek, or UNO turns. Returns True if consumed."""
        if not update.message or not update.effective_user or not update.effective_chat:
            return False
        text = (text if text is not None else (update.message.text or "")).strip()
        if not text or text.startswith("/"):
            return False
        chat_id = update.effective_chat.id
        u = update.effective_user

        # 1. Active Roast Battle line capture
        b = self.battle.get(chat_id)
        if b and b.phase == "active" and u.id in (b.challenger_id, b.opponent_id):
            accepted, ready, b = self.battle.add_roast_line(chat_id, u.id, text)
            if accepted and b:
                if ready:
                    await update.message.reply_text(
                        self._battle_vote_text(b),
                        parse_mode=ParseMode.HTML,
                        reply_markup=self._battle_vote_kb(b),
                    )
                else:
                    await update.message.reply_text(
                        f"🔥 Roast locked! ({b.challenger_name}: {len(b.lines_a)}/2 | {b.opponent_name}: {len(b.lines_b)}/2)"
                    )
                return True

        # 2. Active WordSeek 5-letter guess
        ws = self.wordseek.get(chat_id)
        if ws and len(text) == 5 and text.isalpha():
            status, g = self.wordseek.submit(chat_id, text, u.first_name or "Player", guesser_id=u.id)
            if status == "not_owner" and g:
                await update.message.reply_text(
                    f"🔒 This is a <b>Paid Challenge</b> by {mention_html(g.owner_id, g.owner_name)}! Only they can guess this round.",
                    parse_mode=ParseMode.HTML,
                )
                return True
            if status == "dup":
                await update.message.reply_text("⚠️ That 5-letter word was already guessed! Try another.")
                return True
            if status == "playing" and g:
                await update.message.reply_text(
                    self._ws_text(g),
                    parse_mode=ParseMode.HTML,
                    reply_markup=self._ws_kb(g),
                )
                return True
            if status == "won" and g:
                reward = g.reward_cents
                await self._credit(u.id, u.first_name or "Player", reward)
                mode_lbl = "Paid Challenge (2.5x)" if g.mode == "paid" else "Normal Mode"
                await update.message.reply_text(
                    f"🏆 <b>{stylize_ego('WORDSEEK SOLVED!')}</b> ({mode_lbl})\n\n"
                    f"🎉 {mention_html(u.id, u.first_name or 'Player')} cracked <code>{g.secret}</code> in <b>{len(g.guesses)}/6</b> tries!\n"
                    f"💰 Won <b>+{fmt_cents(reward)}</b> Wallet!",
                    parse_mode=ParseMode.HTML,
                )
                return True
            if status == "lost" and g:
                lost_note = f"\n💸 Stake lost: <b>{fmt_cents(g.bet_cents)}</b>." if g.mode == "paid" else ""
                await update.message.reply_text(
                    f"💀 <b>{stylize_ego('WORDSEEK OVER')}</b> — Out of tries!\n\n"
                    f"The secret word was <code>{g.secret}</code>.{lost_note}\n"
                    "Start a fresh round with /wordseek or /ws!",
                    parse_mode=ParseMode.HTML,
                )
                return True

        # 3. Active UNO chat shortcut (e.g. R7, B+2, GSkip, W Red, W4 Blue)
        ug = self.uno.get(chat_id)
        if ug and ug.phase == "active" and u.id == ug.current_uid:
            ustatus, umsg, ug2 = self.uno.parse_and_play(chat_id, u.id, text)
            if ustatus == "err":
                await update.message.reply_text(f"⚠️ {umsg}")
                return True
            if ustatus == "won" and ug2:
                await self._credit(u.id, u.first_name or "Player", UNO_WIN_REWARD)
                await update.message.reply_text(
                    f"🏆 <b>{stylize_ego('OLIVIA UNO CHAMPION!')}</b>\n\n"
                    f"🎉 {mention_html(u.id, u.first_name or 'Player')} emptied their hand and won <b>+{fmt_cents(UNO_WIN_REWARD)}</b> Wallet!\n"
                    f"🎴 Final Play: <i>{html.escape(umsg)}</i>",
                    parse_mode=ParseMode.HTML,
                )
                return True
            if ustatus == "played" and ug2:
                await update.message.reply_text(
                    self._uno_board_text(ug2),
                    parse_mode=ParseMode.HTML,
                    reply_markup=self._uno_board_kb(),
                )
                return True

        return False

    # ===================== CALLBACK ROUTER (arc:*) =====================


    # ===================== 8. LIVE-BOARD TIC-TAC-TOE (/ttt) =====================

    async def _ttt_top3(self) -> list[tuple[str, int]]:
        try:
            docs = await self.mongo.db.ttt_stats.find({"wins": {"$gt": 0}}).sort("wins", -1).limit(3).to_list(length=3)
            return [(str(d.get("name") or "Player"), int(d.get("wins", 0))) for d in docs]
        except Exception:
            return []

    async def _ttt_record(self, uid: int, name: str, result: str) -> None:
        if uid <= 0:
            return
        inc = {"wins": 1} if result == "win" else {"losses": 1} if result == "loss" else {"draws": 1}
        try:
            await self.mongo.db.ttt_stats.update_one(
                {"user_id": uid},
                {"$set": {"name": name or "Player"}, "$inc": inc},
                upsert=True,
            )
        except Exception:
            pass

    def _ttt_mode_label(self, g: TTTGame) -> str:
        if g.mode == "pvp":
            return "1v1 PVP"
        return f"{g.difficulty.upper()} AI"

    def _ttt_caption(self, g: TTTGame, extra_note: str = "") -> str:
        header = f"<b>{stylize_ego('OLIVIA TIC-TAC-TOE')}</b>  •  {g.score_x} : {g.score_o}"
        p_x = mention_html(g.x_id, g.x_name)
        p_o = mention_html(g.o_id, g.o_name) if g.o_id > 0 else f"<b>{html.escape(g.o_name)}</b>"
        vs_line = f"❌ {p_x}  vs  ⭕ {p_o}"
        if g.status == "waiting":
            st = f"⏳ <i>Waiting for a friend to join, or tap Play vs Olivia ({g.difficulty.title()} AI).</i>"
        elif g.winner == "X":
            st = f"🏆 <b>{p_x} wins!</b>"
        elif g.winner == "O":
            st = f"🏆 <b>{p_o} wins!</b>"
        elif g.winner == "draw":
            st = "🤝 <b>It's a draw!</b>"
        else:
            cur = p_x if g.turn == "X" else p_o
            st = f"⚡ {cur}'s turn  •  <i>{self._ttt_mode_label(g)}</i>"
        tail = f"\n{extra_note}" if extra_note else ""
        return f"{header}\n{vs_line}\n{st}{tail}"

    def _ttt_kb(self, g: TTTGame) -> InlineKeyboardMarkup:
        rows = []
        if g.status == "waiting":
            rows.append([
                _btn("🤖 𝐏ʟᴀʏ ᴠs 𝐎ʟɪᴠɪᴀ", callback_data="arc:ttt:vsbot", style="success"),
                _btn("⚔️ 𝐉ᴏɪɴ 1ᴠ1", callback_data="arc:ttt:join", style="primary"),
            ])
            rows.append([
                _btn("𝐄ᴀsʏ", callback_data="arc:ttt:diff:easy", style="success" if g.difficulty == "easy" else None),
                _btn("𝐌ᴇᴅɪᴜᴍ", callback_data="arc:ttt:diff:medium", style="primary" if g.difficulty == "medium" else None),
                _btn("𝐇ᴀʀᴅ", callback_data="arc:ttt:diff:hard", style="danger" if g.difficulty == "hard" else None),
            ])
            rows.append([
                _btn("📊 𝐒ᴛᴀᴛs", callback_data="arc:ttt:stats", style="primary"),
                _btn("🛑 𝐄ɴᴅ", callback_data="arc:ttt:end", style="danger"),
            ])
            return InlineKeyboardMarkup(rows)

        # 3x3 Bot API 9.4 Colored Board Grid (Blue empty, Red X, Green O)
        for r in range(3):
            row_btns = []
            for c in range(3):
                idx = r * 3 + c
                mark = g.board[idx]
                if mark == "X":
                    row_btns.append(_btn("✕", callback_data=f"arc:ttt:m:{idx}", style="danger"))
                elif mark == "O":
                    row_btns.append(_btn("◯", callback_data=f"arc:ttt:m:{idx}", style="success"))
                else:
                    row_btns.append(_btn(" ", callback_data=f"arc:ttt:m:{idx}", style="primary"))
            rows.append(row_btns)

        # Turn / Result Banner Button
        if g.status == "playing":
            if g.turn == "X":
                rows.append([_btn(f"⚡ {g.x_name[:18]}'s turn", callback_data="arc:ttt:noop", style="danger")])
            else:
                rows.append([_btn(f"⚡ {g.o_name[:18]}'s turn", callback_data="arc:ttt:noop", style="success")])
            rows.append([
                _btn("🔄 𝐑ᴇsᴛᴀʀᴛ", callback_data="arc:ttt:restart", style="primary"),
                _btn("📊 𝐒ᴛᴀᴛs", callback_data="arc:ttt:stats", style="primary"),
                _btn("🛑 𝐄ɴᴅ", callback_data="arc:ttt:end", style="danger"),
            ])
        else:
            rows.append([
                _btn("🔄 𝐏ʟᴀʏ 𝐀ɢᴀɪɴ", callback_data="arc:ttt:restart", style="success"),
                _btn("📊 𝐒ᴛᴀᴛs", callback_data="arc:ttt:stats", style="primary"),
                _btn("🛑 𝐄ɴᴅ", callback_data="arc:ttt:end", style="danger"),
            ])
        return InlineKeyboardMarkup(rows)

    async def _ttt_send_new(self, reply_target, bot, g: TTTGame) -> None:
        lb = await self._ttt_top3()
        img = await render_ttt_board(
            bot,
            board=g.board,
            x_id=g.x_id,
            x_name=g.x_name,
            o_id=g.o_id,
            o_name=g.o_name,
            score_x=g.score_x,
            score_o=g.score_o,
            turn=g.turn,
            winner=g.winner,
            win_line=g.win_line,
            mode_label=self._ttt_mode_label(g),
            leaderboard=lb,
        )
        cap = self._ttt_caption(g)
        kb = self._ttt_kb(g)
        if img:
            sent = await reply_target.reply_photo(
                photo=io.BytesIO(img),
                caption=cap,
                parse_mode=ParseMode.HTML,
                reply_markup=kb,
            )
        else:
            sent = await reply_target.reply_text(cap, parse_mode=ParseMode.HTML, reply_markup=kb)
        g.message_id = sent.message_id

    async def _ttt_refresh(self, query, bot, g: TTTGame, extra_note: str = "") -> None:
        lb = await self._ttt_top3()
        img = await render_ttt_board(
            bot,
            board=g.board,
            x_id=g.x_id,
            x_name=g.x_name,
            o_id=g.o_id,
            o_name=g.o_name,
            score_x=g.score_x,
            score_o=g.score_o,
            turn=g.turn,
            winner=g.winner,
            win_line=g.win_line,
            mode_label=self._ttt_mode_label(g),
            leaderboard=lb,
        )
        cap = self._ttt_caption(g, extra_note)
        kb = self._ttt_kb(g)
        try:
            if img and query.message and query.message.photo:
                await query.edit_message_media(
                    media=InputMediaPhoto(media=io.BytesIO(img), caption=cap, parse_mode=ParseMode.HTML),
                    reply_markup=kb,
                )
            elif query.message and query.message.photo:
                await query.edit_message_caption(caption=cap, parse_mode=ParseMode.HTML, reply_markup=kb)
            else:
                await query.edit_message_text(cap, parse_mode=ParseMode.HTML, reply_markup=kb)
        except BadRequest:
            pass

    async def cmd_ttt(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        msg = update.message
        u = update.effective_user
        chat = update.effective_chat
        if not msg or not u or not chat:
            return
        diff = "hard"
        if context.args and context.args[0].lower() in ("easy", "medium", "hard"):
            diff = context.args[0].lower()
        mode = "bot" if chat.type == "private" else "pvp"
        g = self.ttt.create(chat.id, u.id, u.first_name or "Player", mode=mode, difficulty=diff)
        await self._ttt_send_new(msg, context.bot, g)

    async def handle_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        q = update.callback_query
        if not q or not q.data or not q.data.startswith("arc:"):
            return
        u = q.from_user
        chat = q.message.chat if q.message else None
        if not chat:
            await q.answer()
            return
        parts = q.data.split(":")
        section = parts[1] if len(parts) > 1 else ""

        # --- Arcade Hub & Economy Bridge ---
        if section == "hub":
            await q.answer()
            try:
                await q.message.reply_text(
                    self._hub_text(),
                    parse_mode=ParseMode.HTML,
                    reply_markup=self._hub_kb(),
                )
            except BadRequest:
                pass
            return

        if section == "econ":
            await q.answer()
            acc = await self.game.get_or_create_account(u.id, u.first_name or "Player")
            bank_str = fmt_cents(acc["bank_cents"]) if acc.get("bank_opened") else "Closed (/bank)"
            text = (
                f"💰 <b>{stylize_ego('ECONOMY CENTER')}</b> — {html.escape(u.first_name or 'Player')}\n\n"
                f"💵 Wallet: <b>{fmt_cents(acc['wallet_cents'])}</b>\n"
                f"🏦 Bank: <b>{bank_str}</b>\n"
                f"⚔️ Kills: <b>{acc.get('kills', 0)}</b> | 🥷 Robs: <b>{acc.get('robs', 0)}</b>"
            )
            await q.message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=game_center_kb(u.id))
            return

        # --- Hub Launch Buttons ---
        if section == "launch":
            target = parts[2] if len(parts) > 2 else ""
            if target == "undercover":
                if chat.type == "private":
                    await q.answer("Add me to a group to play Undercover!", show_alert=True)
                    return
                ok, msg, g = self.undercover.create(chat.id, u.id, u.first_name or "Player")
                if not ok or not g:
                    await q.answer(msg, show_alert=True)
                    return
                await q.answer("Undercover lobby opened! (60s)")
                sent = await q.message.reply_text(
                    self._uc_lobby_text(g), parse_mode=ParseMode.HTML, reply_markup=self._uc_lobby_kb(g)
                )
                g.lobby_msg_id = sent.message_id
                self._spawn(self._uc_lobby_timer(chat.id, sent.message_id, context.bot))
                return
            if target == "uno":
                if chat.type == "private":
                    await q.answer("Add me to a group to play UNO!", show_alert=True)
                    return
                ok, msg, g = self.uno.create(chat.id, u.id, u.first_name or "Player")
                if not ok or not g:
                    await q.answer(msg, show_alert=True)
                    return
                await q.answer("UNO lobby opened! (60s)")
                sent = await q.message.reply_text(
                    self._uno_lobby_text(g), parse_mode=ParseMode.HTML, reply_markup=self._uno_lobby_kb(g)
                )
                g.lobby_msg_id = sent.message_id
                self._spawn(self._uno_lobby_timer(chat.id, sent.message_id, context.bot))
                return
            if target == "ludo":
                if chat.type == "private":
                    await q.answer("Add me to a group to play Ludo!", show_alert=True)
                    return
                ok, msg, g = self.ludo.create(chat.id, u.id, u.first_name or "Player")
                if not ok or not g:
                    await q.answer(msg, show_alert=True)
                    return
                await q.answer("Ludo lobby opened! (60s)")
                sent = await q.message.reply_text(
                    self._ludo_lobby_text(g), parse_mode=ParseMode.HTML, reply_markup=self._ludo_lobby_kb(g)
                )
                g.lobby_msg_id = sent.message_id
                self._spawn(self._ludo_lobby_timer(chat.id, sent.message_id, context.bot))
                return
            if target == "kbc":
                await q.answer("Welcome to the Hotseat!")
                g = self.kbc.start(u.id, chat.id)
                await q.message.reply_text(
                    self._kbc_text(g, u.first_name or "Player"),
                    parse_mode=ParseMode.HTML,
                    reply_markup=self._kbc_kb(g),
                )
                return
            if target == "wordseek":
                await q.answer("Choose your WordSeek mode!")
                await q.message.reply_text(
                    self._ws_mode_text(), parse_mode=ParseMode.HTML, reply_markup=self._ws_mode_kb()
                )
                return
            if target == "redlight":
                ok_pay, bal = await self._debit(u.id, u.first_name or "Player", 10_000)
                if not ok_pay:
                    await q.answer(f"Need $100 Wallet cash (you have {fmt_cents(bal)})!", show_alert=True)
                    return
                await q.answer("Green Light! Go!")
                run = self.redlight.start(u.id, chat.id, 10_000)
                await q.message.reply_text(
                    self._rl_text(run, u.first_name or "Player", "🟢 Green Light! Dash forward or Cash Out after Step 1."),
                    parse_mode=ParseMode.HTML,
                    reply_markup=self._rl_kb(run),
                )
                return
            if target == "ttt":
                await q.answer("Launching Live Tic-Tac-Toe!")
                mode = "bot" if chat.type == "private" else "pvp"
                g = self.ttt.create(chat.id, u.id, u.first_name or "Player", mode=mode, difficulty="hard")
                await self._ttt_send_new(q.message, context.bot, g)
                return
            if target == "battle_help":
                await q.answer("Reply to any rival's message with /battle 100!", show_alert=True)
                return

        # --- 1. Undercover Callbacks (NO Host-Only lock — open to all joined players!) ---
        if section == "uc":
            action = parts[2] if len(parts) > 2 else ""
            if action == "join":
                ok, msg, g = self.undercover.join(chat.id, u.id, u.first_name or "Player")
                await q.answer(msg, show_alert=not ok)
                if ok and g:
                    try:
                        await q.edit_message_text(
                            self._uc_lobby_text(g), parse_mode=ParseMode.HTML, reply_markup=self._uc_lobby_kb(g)
                        )
                    except BadRequest:
                        pass
                return
            if action == "leave":
                ok, msg, g = self.undercover.leave(chat.id, u.id)
                await q.answer(msg, show_alert=not ok)
                if ok:
                    try:
                        if g:
                            await q.edit_message_text(
                                self._uc_lobby_text(g), parse_mode=ParseMode.HTML, reply_markup=self._uc_lobby_kb(g)
                            )
                        else:
                            await q.edit_message_text("🛑 Undercover lobby closed (everyone left).")
                    except BadRequest:
                        pass
                return
            if action == "start":
                g = self.undercover.get(chat.id)
                if not g or u.id not in g.players:
                    await q.answer("Join the lobby first to start the game!", show_alert=True)
                    return
                ok, msg, g = self.undercover.start(chat.id)
                if not ok or not g:
                    await q.answer(msg, show_alert=True)
                    return
                await q.answer("Match started! Tap Reveal My Word!")
                try:
                    await q.edit_message_text(
                        self._uc_clue_text(g), parse_mode=ParseMode.HTML, reply_markup=self._uc_clue_kb()
                    )
                except BadRequest:
                    pass
                return
            if action == "word":
                w = self.undercover.word_for(chat.id, u.id)
                if not w:
                    await q.answer("You are not in this Undercover match!", show_alert=True)
                    return
                await q.answer(f"🔐 YOUR SECRET WORD:\n\n👉 {w}\n\nDon't say this word directly!", show_alert=True)
                return
            if action == "openvote":
                g = self.undercover.get(chat.id)
                if not g or u.id not in g.alive:
                    await q.answer("Only active players in this match can open voting!", show_alert=True)
                    return
                g = self.undercover.open_vote(chat.id)
                if not g:
                    await q.answer("Cannot open voting right now.", show_alert=True)
                    return
                await q.answer("Voting is now open!")
                try:
                    await q.edit_message_text(
                        self._uc_vote_text(g), parse_mode=ParseMode.HTML, reply_markup=self._uc_vote_kb(g)
                    )
                except BadRequest:
                    pass
                return
            if action == "vote" and len(parts) > 3:
                target_uid = int(parts[3])
                ok, msg, g = self.undercover.cast_vote(chat.id, u.id, target_uid)
                await q.answer(msg, show_alert=not ok)
                if ok and g:
                    try:
                        await q.edit_message_text(
                            self._uc_vote_text(g), parse_mode=ParseMode.HTML, reply_markup=self._uc_vote_kb(g)
                        )
                    except BadRequest:
                        pass
                return
            if action == "tally":
                g = self.undercover.get(chat.id)
                if not g or u.id not in g.alive:
                    await q.answer("Only active players in this match can tally votes!", show_alert=True)
                    return
                res = self.undercover.resolve_round(chat.id)
                if not res:
                    await q.answer("Game already ended.", show_alert=True)
                    return
                await q.answer("Votes tallied!")
                st = res["status"]

                if st == "tie":
                    g2 = res["game"]
                    try:
                        await q.edit_message_text(
                            self._uc_clue_text(g2, note="⚖️ <b>Votes Tied!</b> Nobody was eliminated — moving to next round!"),
                            parse_mode=ParseMode.HTML,
                            reply_markup=self._uc_clue_kb(),
                        )
                    except BadRequest:
                        pass
                    return

                if st == "continue":
                    g2 = res["game"]
                    acc_mention = mention_html(res["accused_id"], res["accused_name"])
                    try:
                        await q.edit_message_text(
                            self._uc_clue_text(
                                g2,
                                note=f"💀 {acc_mention} was voted out — and they were <b>INNOCENT!</b> 😱\n🕵️ The Impostor is still hiding! Next round begins!",
                            ),
                            parse_mode=ParseMode.HTML,
                            reply_markup=self._uc_clue_kb(),
                        )
                    except BadRequest:
                        pass
                    return

                imp_mention = mention_html(res["impostor_id"], res["impostor_name"])
                if st == "civilians_win":
                    for puid, pname in res["players"].items():
                        if puid != res["impostor_id"]:
                            await self._credit(puid, pname, UNDERCOVER_CIVILIAN_REWARD)
                    verdict = (
                        f"🎉 <b>CIVILIANS WIN!</b>\n"
                        f"🕵️ Impostor {imp_mention} was caught!\n"
                        f"💰 Every Civilian earned <b>+{fmt_cents(UNDERCOVER_CIVILIAN_REWARD)}</b>!"
                    )
                else:
                    await self._credit(res["impostor_id"], res["impostor_name"], UNDERCOVER_IMPOSTOR_REWARD)
                    verdict = (
                        f"😈 <b>IMPOSTOR WINS!</b>\n"
                        f"🕵️ {imp_mention} survived to the final 2!\n"
                        f"💰 Impostor stole <b>+{fmt_cents(UNDERCOVER_IMPOSTOR_REWARD)}</b>!"
                    )
                try:
                    await q.edit_message_text(
                        f"🕵️ <b>{stylize_ego('UNDERCOVER')} — FINAL VERDICT</b>\n\n"
                        f"{verdict}\n\n"
                        f"🔑 <b>Civilian Word:</b> <code>{html.escape(res['civilian_word'])}</code>\n"
                        f"🎭 <b>Impostor Word:</b> <code>{html.escape(res['impostor_word'])}</code>",
                        parse_mode=ParseMode.HTML,
                    )
                except BadRequest:
                    pass
                return
            if action == "cancel":
                g = self.undercover.get(chat.id)
                if not g or u.id not in g.players:
                    await q.answer("Only players in this match can cancel it!", show_alert=True)
                    return
                self.undercover.cancel(chat.id)
                await q.answer("Undercover cancelled.")
                try:
                    await q.edit_message_text(
                        f"🛑 Undercover match ended by {mention_html(u.id, u.first_name or 'Player')}.",
                        parse_mode=ParseMode.HTML,
                    )
                except BadRequest:
                    pass
                return

        # --- 2. Roast Battle Callbacks (Guaranteed Full Refund on Decline / Cancel / Draw) ---
        if section == "bt":
            action = parts[2] if len(parts) > 2 else ""
            if action == "accept":
                b = self.battle.get(chat.id)
                if not b or b.phase != "invite":
                    await q.answer("This challenge has expired.", show_alert=True)
                    return
                if u.id != b.opponent_id:
                    await q.answer("Only the challenged rival can accept!", show_alert=True)
                    return
                ok_a, _ = await self._debit(b.challenger_id, b.challenger_name, b.bet_cents)
                if not ok_a:
                    self.battle.cancel(chat.id)
                    await q.answer("Challenger no longer has enough cash!", show_alert=True)
                    try:
                        await q.edit_message_text("💸 Roast Battle cancelled — challenger ran out of Wallet cash.")
                    except BadRequest:
                        pass
                    return
                b.staked_a = True
                ok_b, bal_b = await self._debit(b.opponent_id, b.opponent_name, b.bet_cents)
                if not ok_b:
                    refund_note = await self._refund_battle(b)
                    self.battle.cancel(chat.id)
                    await q.answer(f"You need {fmt_cents(b.bet_cents)} (you have {fmt_cents(bal_b)})!", show_alert=True)
                    try:
                        await q.edit_message_text(
                            f"💸 Battle cancelled — opponent lacked Wallet cash.{refund_note}",
                            parse_mode=ParseMode.HTML,
                        )
                    except BadRequest:
                        pass
                    return
                b.staked_b = True
                self.battle.accept(chat.id)
                await q.answer("Battle LIVE! Drop 2 roast lines each!")
                cancel_kb = InlineKeyboardMarkup([[_btn("🛑 𝐂ᴀɴᴄᴇʟ & 𝐑ᴇғᴜɴᴅ", callback_data="arc:bt:cancel", style="danger")]])
                try:
                    await q.edit_message_text(
                        f"🔥 <b>{stylize_ego('ROAST BATTLE LIVE!')}</b>\n\n"
                        f"🔴 {mention_html(b.challenger_id, b.challenger_name)} <b>VS</b> "
                        f"🔵 {mention_html(b.opponent_id, b.opponent_name)}\n"
                        f"💰 <b>Pot:</b> {fmt_cents(b.bet_cents * 2)} <i>(Draw/Cancel = 100% Refund)</i>\n\n"
                        "💬 Both fighters: send <b>2 roast messages</b> right here in chat!\n"
                        "<i>Once both finish 2 lines, Crowd Voting opens automatically.</i>",
                        parse_mode=ParseMode.HTML,
                        reply_markup=cancel_kb,
                    )
                except BadRequest:
                    pass
                return
            if action == "decline":
                b = self.battle.get(chat.id)
                if not b or u.id not in (b.challenger_id, b.opponent_id):
                    await q.answer("Only the fighters can decline!", show_alert=True)
                    return
                self.battle.cancel(chat.id)
                refund_note = await self._refund_battle(b)
                await q.answer("Challenge declined.")
                try:
                    await q.edit_message_text(
                        f"🏃 Roast Battle declined by {mention_html(u.id, u.first_name or 'Player')}.{refund_note}",
                        parse_mode=ParseMode.HTML,
                    )
                except BadRequest:
                    pass
                return
            if action == "cancel":
                b = self.battle.get(chat.id)
                if not b or u.id not in (b.challenger_id, b.opponent_id):
                    await q.answer("Only the fighters can cancel this battle!", show_alert=True)
                    return
                self.battle.cancel(chat.id)
                refund_note = await self._refund_battle(b)
                await q.answer("Battle cancelled & refunded!", show_alert=True)
                try:
                    await q.edit_message_text(
                        f"🛑 <b>Roast Battle Cancelled</b> by {mention_html(u.id, u.first_name or 'Player')}.{refund_note}",
                        parse_mode=ParseMode.HTML,
                    )
                except BadRequest:
                    pass
                return
            if action == "vote" and len(parts) > 3:
                side = parts[3]
                ok, msg, b = self.battle.vote(chat.id, u.id, side)
                await q.answer(msg, show_alert=not ok)
                if ok and b:
                    try:
                        await q.edit_message_text(
                            self._battle_vote_text(b), parse_mode=ParseMode.HTML, reply_markup=self._battle_vote_kb(b)
                        )
                    except BadRequest:
                        pass
                return
            if action == "finish":
                res = self.battle.finish(chat.id)
                if not res:
                    await q.answer("Battle already ended.", show_alert=True)
                    return
                await q.answer("Calculating verdict...")
                b = res["battle"]
                va, vb = res["votes_a"], res["votes_b"]
                pot = res["pot_cents"]
                winner = res["winner"]

                olivia_comment = ""
                try:
                    prompt = (
                        f"Short witty 1-line Hinglish judge comment for a Telegram roast battle between "
                        f"{b.challenger_name} (lines: {b.lines_a}) and {b.opponent_name} (lines: {b.lines_b}). "
                        f"Votes: {va}-{vb}. Keep it fun, playful, under 22 words."
                    )
                    out, _, _ = await self.router.generate_reply(
                        "You are Olivia, a witty Indian girl judging a friendly group roast battle.",
                        prompt,
                    )
                    if out:
                        olivia_comment = f"\n\n💬 <b>Olivia's Verdict:</b> <i>{html.escape(out.strip()[:180])}</i>"
                except Exception:
                    pass

                if winner == "tie":
                    refund_note = await self._refund_battle(b)
                    verdict_line = f"🤝 <b>IT'S A DRAW ({va}–{vb})!</b>{refund_note}"
                elif winner == "a":
                    b.staked_a = b.staked_b = False
                    await self._credit(b.challenger_id, b.challenger_name, pot)
                    verdict_line = (
                        f"🏆 <b>WINNER:</b> {mention_html(b.challenger_id, b.challenger_name)} ({va}–{vb})\n"
                        f"💰 Won the entire <b>{fmt_cents(pot)}</b> pot!"
                    )
                else:
                    b.staked_a = b.staked_b = False
                    await self._credit(b.opponent_id, b.opponent_name, pot)
                    verdict_line = (
                        f"🏆 <b>WINNER:</b> {mention_html(b.opponent_id, b.opponent_name)} ({vb}–{va})\n"
                        f"💰 Won the entire <b>{fmt_cents(pot)}</b> pot!"
                    )

                try:
                    await q.edit_message_text(
                        f"⚖️ <b>{stylize_ego('ROAST BATTLE — FINAL RESULT')}</b>\n\n"
                        f"{verdict_line}{olivia_comment}",
                        parse_mode=ParseMode.HTML,
                    )
                except BadRequest:
                    pass
                return

        # --- 3. Desi KBC Callbacks ---
        if section == "kbc" and len(parts) >= 4:
            action = parts[2]
            owner_uid = int(parts[3])
            if u.id != owner_uid:
                await q.answer("This is not your Hotseat! Start your own with /kbc.", show_alert=True)
                return
            g = self.kbc.get(owner_uid)
            if not g:
                await q.answer("Session expired — run /kbc to play again!", show_alert=True)
                return

            cat, qtext, opts, correct_idx, hint = self.kbc.current_question(g)
            letters = ("A", "B", "C", "D")

            if action == "5050":
                if g.used_5050:
                    await q.answer("50:50 already used!", show_alert=True)
                    return
                g.used_5050 = True
                wrongs = [i for i in range(4) if i != correct_idx]
                g.hidden_opts = set(random.sample(wrongs, 2))
                await q.answer("✂️ 50:50 activated! 2 wrong options removed.")
                try:
                    await q.edit_message_text(
                        self._kbc_text(g, u.first_name or "Player", "✂️ <i>50:50 Lifeline used!</i>"),
                        parse_mode=ParseMode.HTML,
                        reply_markup=self._kbc_kb(g),
                    )
                except BadRequest:
                    pass
                return

            if action == "poll":
                if g.used_poll:
                    await q.answer("Audience Poll already used!", show_alert=True)
                    return
                g.used_poll = True
                pcts = [0, 0, 0, 0]
                correct_pct = random.randint(58, 78)
                pcts[correct_idx] = correct_pct
                rem = 100 - correct_pct
                others = [i for i in range(4) if i != correct_idx and i not in g.hidden_opts]
                for idx_pos, oi in enumerate(others):
                    share = rem if idx_pos == len(others) - 1 else random.randint(0, rem)
                    pcts[oi] = share
                    rem -= share
                poll_str = " | ".join(f"<b>{letters[i]}:</b> {pcts[i]}%" for i in range(4) if i not in g.hidden_opts)
                await q.answer("📊 Audience Poll ready!")
                try:
                    await q.edit_message_text(
                        self._kbc_text(g, u.first_name or "Player", f"📊 <b>Audience Poll:</b> {poll_str}"),
                        parse_mode=ParseMode.HTML,
                        reply_markup=self._kbc_kb(g),
                    )
                except BadRequest:
                    pass
                return

            if action == "ask":
                if g.used_olivia:
                    await q.answer("Ask Olivia already used!", show_alert=True)
                    return
                g.used_olivia = True
                await q.answer("💬 Olivia whispered a hint!")
                try:
                    await q.edit_message_text(
                        self._kbc_text(g, u.first_name or "Player", f"💬 <b>Olivia's Hint:</b> <i>{html.escape(hint)}</i>"),
                        parse_mode=ParseMode.HTML,
                        reply_markup=self._kbc_kb(g),
                    )
                except BadRequest:
                    pass
                return

            if action == "quit":
                earned = self.kbc.earned_cents(g)
                self.kbc.end(owner_uid)
                if earned > 0:
                    await self._credit(owner_uid, u.first_name or "Player", earned)
                await q.answer("Cashed out!")
                try:
                    await q.edit_message_text(
                        f"💰 <b>{stylize_ego('OLIVIA HOTSEAT — WALKED AWAY')}</b>\n\n"
                        f"👤 {mention_html(owner_uid, u.first_name or 'Player')} cashed out with <b>{fmt_cents(earned)}</b> Wallet!",
                        parse_mode=ParseMode.HTML,
                    )
                except BadRequest:
                    pass
                return

            if action == "ans" and len(parts) > 4:
                pick = int(parts[4])
                if pick == correct_idx:
                    g.level += 1
                    g.hidden_opts.clear()
                    if g.level >= len(KBC_LADDER_CENTS):
                        jackpot = KBC_LADDER_CENTS[-1]
                        self.kbc.end(owner_uid)
                        await self._credit(owner_uid, u.first_name or "Player", jackpot)
                        await q.answer("🏆 CROREPATI JACKPOT!!")
                        try:
                            await q.edit_message_text(
                                f"👑 <b>{stylize_ego('OLIVIA HOTSEAT — JACKPOT!')}</b>\n\n"
                                f"🎉 {mention_html(owner_uid, u.first_name or 'Player')} cleared ALL 10 QUESTIONS!\n"
                                f"💰 Grand Prize: <b>+{fmt_cents(jackpot)}</b> added to Wallet!",
                                parse_mode=ParseMode.HTML,
                            )
                        except BadRequest:
                            pass
                        return
                    await q.answer(f"✅ Correct! Level {g.level + 1} unlocked!")
                    try:
                        await q.edit_message_text(
                            self._kbc_text(g, u.first_name or "Player", f"✅ <b>Correct!</b> Locked <b>{fmt_cents(self.kbc.earned_cents(g))}</b> so far."),
                            parse_mode=ParseMode.HTML,
                            reply_markup=self._kbc_kb(g),
                        )
                    except BadRequest:
                        pass
                else:
                    self.kbc.end(owner_uid)
                    await q.answer("❌ Wrong answer!", show_alert=True)
                    try:
                        await q.edit_message_text(
                            f"❌ <b>{stylize_ego('OLIVIA HOTSEAT — GAME OVER')}</b>\n\n"
                            f"👤 {mention_html(owner_uid, u.first_name or 'Player')} missed Q{g.level + 1}!\n"
                            f"✅ Correct Answer: <b>{letters[correct_idx]}. {html.escape(opts[correct_idx])}</b>\n"
                            "Try again anytime with /kbc!",
                            parse_mode=ParseMode.HTML,
                        )
                    except BadRequest:
                        pass
                return

        # --- 4. WordSeek Callbacks (Free + Paid Challenge Mode) ---
        if section == "ws":
            action = parts[2] if len(parts) > 2 else ""
            if action == "start" and len(parts) >= 5:
                mode = parts[3]
                bet_dollars = int(parts[4])
                if self.wordseek.get(chat.id):
                    await q.answer("A WordSeek round is already running in this chat!", show_alert=True)
                    return
                bet_cents = bet_dollars * 100
                if mode == "paid" and bet_cents > 0:
                    ok_pay, bal = await self._debit(u.id, u.first_name or "Player", bet_cents)
                    if not ok_pay:
                        await q.answer(f"Need {fmt_cents(bet_cents)} Wallet cash (you have {fmt_cents(bal)})!", show_alert=True)
                        return
                    _, g = self.wordseek.start(
                        chat.id, mode="paid", owner_id=u.id, owner_name=u.first_name or "Player", bet_cents=bet_cents
                    )
                    await q.answer(f"Paid Challenge started! Win {fmt_cents(g.reward_cents)}!")
                else:
                    _, g = self.wordseek.start(chat.id, mode="free")
                    await q.answer("Normal Free Mode started!")
                try:
                    await q.edit_message_text(
                        self._ws_text(g), parse_mode=ParseMode.HTML, reply_markup=self._ws_kb(g)
                    )
                except BadRequest:
                    pass
                return
            if action == "cancel":
                g = self.wordseek.get(chat.id)
                if not g:
                    await q.answer("No active WordSeek round.", show_alert=True)
                    return
                if g.mode == "paid" and g.owner_id and u.id != g.owner_id:
                    await q.answer("Only the challenger can cancel their Paid WordSeek!", show_alert=True)
                    return
                self.wordseek.cancel(chat.id)
                refund_note = ""
                if g.mode == "paid" and len(g.guesses) == 0 and g.bet_cents > 0:
                    await self._credit(g.owner_id, g.owner_name, g.bet_cents)
                    refund_note = f"\n💰 Full Refund: <b>{fmt_cents(g.bet_cents)}</b> returned to Wallet!"
                await q.answer("WordSeek ended.")
                try:
                    await q.edit_message_text(
                        f"🛑 <b>WordSeek Ended</b> — The word was <code>{g.secret}</code>.{refund_note}",
                        parse_mode=ParseMode.HTML,
                    )
                except BadRequest:
                    pass
                return

        # --- 5. Crimson Red-Light Vault Callbacks ---
        if section == "rl" and len(parts) >= 4:
            action = parts[2]
            owner_uid = int(parts[3])
            if u.id != owner_uid:
                await q.answer("Start your own run with /redlight!", show_alert=True)
                return
            if action == "dash":
                status, run = self.redlight.dash(owner_uid)
                if status == "none" or not run:
                    await q.answer("Run expired — start a new one with /redlight!", show_alert=True)
                    return
                if status == "caught":
                    await q.answer("🔴 RED LIGHT! BUSTED!", show_alert=True)
                    try:
                        await q.edit_message_text(
                            f"🔴 <b>{stylize_ego('RED LIGHT — CAUGHT!')}</b>\n\n"
                            f"💥 {mention_html(owner_uid, u.first_name or 'Player')} moved on Red Light and lost <b>{fmt_cents(run.bet_cents)}</b>!\n"
                            "Try again with /redlight!",
                            parse_mode=ParseMode.HTML,
                        )
                    except BadRequest:
                        pass
                    return
                if status == "jackpot":
                    payout = run.payout_cents
                    await self._credit(owner_uid, u.first_name or "Player", payout)
                    await q.answer("👑 10x VAULT JACKPOT!!")
                    try:
                        await q.edit_message_text(
                            f"👑 <b>{stylize_ego('RED-LIGHT VAULT — 10X JACKPOT!')}</b>\n\n"
                            f"🔥 {mention_html(owner_uid, u.first_name or 'Player')} cleared ALL 6 STEPS!\n"
                            f"💰 Won <b>+{fmt_cents(payout)}</b> Wallet!",
                            parse_mode=ParseMode.HTML,
                        )
                    except BadRequest:
                        pass
                    return
                await q.answer(f"🟢 SAFE! {run.current_multiplier:.1f}x")
                try:
                    await q.edit_message_text(
                        self._rl_text(run, u.first_name or "Player", f"🟢 <b>Safe!</b> You're at <b>{run.current_multiplier:.1f}x</b>!"),
                        parse_mode=ParseMode.HTML,
                        reply_markup=self._rl_kb(run),
                    )
                except BadRequest:
                    pass
                return
            if action == "cash":
                run = self.redlight.cashout(owner_uid)
                if not run or run.step == 0:
                    await q.answer("Nothing to cash out yet!", show_alert=True)
                    return
                payout = run.payout_cents
                await self._credit(owner_uid, u.first_name or "Player", payout)
                await q.answer(f"💰 Cashed out {fmt_cents(payout)}!")
                try:
                    await q.edit_message_text(
                        f"💰 <b>{stylize_ego('RED-LIGHT VAULT — CASHED OUT!')}</b>\n\n"
                        f"🏃 {mention_html(owner_uid, u.first_name or 'Player')} escaped at <b>{run.current_multiplier:.1f}x</b>!\n"
                        f"💵 Added <b>+{fmt_cents(payout)}</b> to Wallet!",
                        parse_mode=ParseMode.HTML,
                    )
                except BadRequest:
                    pass
                return

        # --- 6. OLIVIA UNO Callbacks ---
        if section == "uno":
            action = parts[2] if len(parts) > 2 else ""
            if action == "join":
                ok, msg, g = self.uno.join(chat.id, u.id, u.first_name or "Player")
                await q.answer(msg, show_alert=not ok)
                if ok and g:
                    try:
                        await q.edit_message_text(
                            self._uno_lobby_text(g), parse_mode=ParseMode.HTML, reply_markup=self._uno_lobby_kb(g)
                        )
                    except BadRequest:
                        pass
                return
            if action == "start":
                g = self.uno.get(chat.id)
                if not g or u.id not in g.players:
                    await q.answer("Join the UNO lobby first!", show_alert=True)
                    return
                ok, msg, g = self.uno.start(chat.id)
                if not ok or not g:
                    await q.answer(msg, show_alert=True)
                    return
                await q.answer("UNO Match Started!")
                try:
                    await q.edit_message_text(
                        self._uno_board_text(g), parse_mode=ParseMode.HTML, reply_markup=self._uno_board_kb()
                    )
                except BadRequest:
                    pass
                return
            if action == "hand":
                g = self.uno.get(chat.id)
                if not g or g.phase != "active" or u.id not in g.hands:
                    await q.answer("You are not in this UNO match!", show_alert=True)
                    return
                hand = g.hands[u.id]
                playable = set(self.uno.playable_indices(g, u.id))
                items = [
                    f"{'✅' if i in playable else '•'} {fmt_uno_card(c)} ({uno_card_code(c)})"
                    for i, c in enumerate(hand)
                ]
                summary = "\n".join(items[:14])
                if len(items) > 14:
                    summary += f"\n...+{len(items) - 14} more"
                await q.answer(
                    f"🃏 YOUR UNO HAND ({len(hand)}):\n{summary}\n\n✅ = Playable now!",
                    show_alert=True,
                )
                return
            if action == "auto":
                g = self.uno.get(chat.id)
                if not g or g.phase != "active":
                    await q.answer("No active UNO match.", show_alert=True)
                    return
                if u.id != g.current_uid:
                    await q.answer("Wait for your turn!", show_alert=True)
                    return
                playable = self.uno.playable_indices(g, u.id)
                if not playable:
                    ok, msg, g2 = self.uno.draw_card(chat.id, u.id)
                    await q.answer(f"No playable card — {msg}", show_alert=True)
                    if ok and g2:
                        try:
                            await q.edit_message_text(
                                self._uno_board_text(g2), parse_mode=ParseMode.HTML, reply_markup=self._uno_board_kb()
                            )
                        except BadRequest:
                            pass
                    return
                # Prefer non-wild card first
                pick_idx = next((i for i in playable if g.hands[u.id][i][0] != "W"), playable[0])
                status, msg, g2 = self.uno.play_card(chat.id, u.id, pick_idx)
                if status == "won" and g2:
                    await self._credit(u.id, u.first_name or "Player", UNO_WIN_REWARD)
                    await q.answer("🏆 YOU WON UNO!")
                    try:
                        await q.edit_message_text(
                            f"🏆 <b>{stylize_ego('OLIVIA UNO CHAMPION!')}</b>\n\n"
                            f"🎉 {mention_html(u.id, u.first_name or 'Player')} won <b>+{fmt_cents(UNO_WIN_REWARD)}</b> Wallet!\n"
                            f"🎴 <i>{html.escape(msg)}</i>",
                            parse_mode=ParseMode.HTML,
                        )
                    except BadRequest:
                        pass
                    return
                await q.answer("Card played!")
                if g2:
                    try:
                        await q.edit_message_text(
                            self._uno_board_text(g2), parse_mode=ParseMode.HTML, reply_markup=self._uno_board_kb()
                        )
                    except BadRequest:
                        pass
                return
            if action == "draw":
                ok, msg, g2 = self.uno.draw_card(chat.id, u.id)
                await q.answer(msg, show_alert=True)
                if ok and g2:
                    try:
                        await q.edit_message_text(
                            self._uno_board_text(g2), parse_mode=ParseMode.HTML, reply_markup=self._uno_board_kb()
                        )
                    except BadRequest:
                        pass
                return
            if action == "cancel":
                g = self.uno.get(chat.id)
                if not g or u.id not in g.players:
                    await q.answer("Only players in this match can cancel UNO!", show_alert=True)
                    return
                self.uno.cancel(chat.id)
                await q.answer("UNO match ended.")
                try:
                    await q.edit_message_text(
                        f"🛑 UNO match ended by {mention_html(u.id, u.first_name or 'Player')}.",
                        parse_mode=ParseMode.HTML,
                    )
                except BadRequest:
                    pass
                return

        # --- 7. OLIVIA LUDO Callbacks ---
        if section == "ludo":
            action = parts[2] if len(parts) > 2 else ""
            if action == "join":
                ok, msg, g = self.ludo.join(chat.id, u.id, u.first_name or "Player")
                await q.answer(msg, show_alert=not ok)
                if ok and g:
                    try:
                        await q.edit_message_text(
                            self._ludo_lobby_text(g), parse_mode=ParseMode.HTML, reply_markup=self._ludo_lobby_kb(g)
                        )
                    except BadRequest:
                        pass
                return
            if action == "start":
                g = self.ludo.get(chat.id)
                if not g or u.id not in g.players:
                    await q.answer("Join the Ludo lobby first!", show_alert=True)
                    return
                ok, msg, g = self.ludo.start(chat.id)
                if not ok or not g:
                    await q.answer(msg, show_alert=True)
                    return
                await q.answer("Ludo Race Started!")
                try:
                    await q.edit_message_text(
                        self._ludo_board_text(g), parse_mode=ParseMode.HTML, reply_markup=self._ludo_board_kb()
                    )
                except BadRequest:
                    pass
                return
            if action == "roll":
                status, dice, msg, g2 = self.ludo.roll(chat.id, u.id)
                if status == "err":
                    await q.answer(msg, show_alert=True)
                    return
                if status == "won" and g2:
                    await self._credit(u.id, u.first_name or "Player", LUDO_WIN_REWARD)
                    await q.answer(f"🎲 {dice} — YOU WON LUDO!")
                    try:
                        await q.edit_message_text(
                            f"🏆 <b>{stylize_ego('OLIVIA LUDO CHAMPION!')}</b>\n\n"
                            f"🎉 {mention_html(u.id, u.first_name or 'Player')} reached 🏠 HOME first and won <b>+{fmt_cents(LUDO_WIN_REWARD)}</b> Wallet!\n"
                            f"🎲 <i>{html.escape(msg)}</i>",
                            parse_mode=ParseMode.HTML,
                        )
                    except BadRequest:
                        pass
                    return
                await q.answer(f"🎲 Rolled {dice}!")
                if g2:
                    try:
                        await q.edit_message_text(
                            self._ludo_board_text(g2), parse_mode=ParseMode.HTML, reply_markup=self._ludo_board_kb()
                        )
                    except BadRequest:
                        pass
                return
            if action == "cancel":
                g = self.ludo.get(chat.id)
                if not g or u.id not in g.players:
                    await q.answer("Only players in this match can cancel Ludo!", show_alert=True)
                    return
                self.ludo.cancel(chat.id)
                await q.answer("Ludo match ended.")
                try:
                    await q.edit_message_text(
                        f"🛑 Ludo match ended by {mention_html(u.id, u.first_name or 'Player')}.",
                        parse_mode=ParseMode.HTML,
                    )
                except BadRequest:
                    pass
                return

        # --- 8. Live-Board Tic-Tac-Toe Callbacks ---
        if section == "ttt":
            action = parts[2] if len(parts) > 2 else ""
            g = self.ttt.get(chat.id)
            if action == "noop":
                await q.answer()
                return
            if action == "stats":
                doc = await self.mongo.db.ttt_stats.find_one({"user_id": u.id}) or {}
                w_cnt = int(doc.get("wins", 0))
                l_cnt = int(doc.get("losses", 0))
                d_cnt = int(doc.get("draws", 0))
                await q.answer(f"📊 Your Tic-Tac-Toe Stats\nWins: {w_cnt}  •  Losses: {l_cnt}  •  Draws: {d_cnt}", show_alert=True)
                return
            if not g:
                await q.answer("No active Tic-Tac-Toe match — run /ttt to start!", show_alert=True)
                return
            if action == "end":
                if u.id not in (g.x_id, g.o_id):
                    await q.answer("Only players in this match can end it!", show_alert=True)
                    return
                self.ttt.end(chat.id)
                await q.answer("Tic-Tac-Toe ended.")
                try:
                    if q.message and q.message.photo:
                        await q.edit_message_caption(
                            caption=f"🛑 Tic-Tac-Toe ended by {mention_html(u.id, u.first_name or 'Player')}.",
                            parse_mode=ParseMode.HTML,
                        )
                    else:
                        await q.edit_message_text(
                            f"🛑 Tic-Tac-Toe ended by {mention_html(u.id, u.first_name or 'Player')}.",
                            parse_mode=ParseMode.HTML,
                        )
                except BadRequest:
                    pass
                return
            if action == "diff" and len(parts) >= 4:
                if g.status != "waiting" or u.id != g.x_id:
                    await q.answer("Only the match host can change AI difficulty in lobby!", show_alert=True)
                    return
                d = parts[3].lower()
                if d in ("easy", "medium", "hard"):
                    g.difficulty = d
                    await q.answer(f"AI Difficulty set to {d.title()}")
                    await self._ttt_refresh(q, context.bot, g)
                return
            if action == "vsbot":
                if g.status != "waiting":
                    await q.answer("Match already started!", show_alert=True)
                    return
                g.mode = "bot"
                g.o_id = 0
                g.o_name = "Olivia AI"
                g.status = "playing"
                g.turn = "X"
                await q.answer(f"Playing vs Olivia ({g.difficulty.title()} AI)!")
                await self._ttt_refresh(q, context.bot, g)
                return
            if action == "join":
                if g.status != "waiting":
                    await q.answer("Match already started!", show_alert=True)
                    return
                if u.id == g.x_id:
                    await q.answer("You're already Player X! Tap Play vs Olivia or wait for a friend.", show_alert=True)
                    return
                g.mode = "pvp"
                g.o_id = u.id
                g.o_name = u.first_name or "Player"
                g.status = "playing"
                g.turn = "X"
                await q.answer("Joined as ◯! Match started!")
                await self._ttt_refresh(q, context.bot, g)
                return
            if action == "restart":
                if u.id not in (g.x_id, g.o_id):
                    await q.answer("Only players in this match can restart!", show_alert=True)
                    return
                g.reset_round(swap_starter=False)
                await q.answer("New round started!")
                await self._ttt_refresh(q, context.bot, g)
                return
            if action == "m" and len(parts) >= 4 and parts[3].isdigit():
                cell = int(parts[3])
                if g.status != "playing":
                    await q.answer("Match finished! Tap Play Again.", show_alert=True)
                    return
                if g.board[cell]:
                    await q.answer("That square is already taken!", show_alert=False)
                    return
                expected_uid = g.x_id if g.turn == "X" else g.o_id
                if u.id != expected_uid:
                    await q.answer("It's not your turn!", show_alert=True)
                    return
                mark = g.turn
                if not g.play_move(cell, mark):
                    await q.answer("Invalid move!", show_alert=False)
                    return
                await q.answer()

                # Handle immediate win/draw after human move
                if g.status == "finished":
                    note = ""
                    if g.winner == "X":
                        await self._ttt_record(g.x_id, g.x_name, "win")
                        if g.o_id > 0:
                            await self._ttt_record(g.o_id, g.o_name, "loss")
                        if g.mode == "pvp" or g.difficulty == "hard":
                            await self._credit(g.x_id, g.x_name, TTT_WIN_REWARD)
                            note = f"💰 <b>+{fmt_cents(TTT_WIN_REWARD)}</b> Wallet reward credited!"
                    elif g.winner == "O":
                        await self._ttt_record(g.o_id, g.o_name, "win")
                        await self._ttt_record(g.x_id, g.x_name, "loss")
                        if g.o_id > 0:
                            await self._credit(g.o_id, g.o_name, TTT_WIN_REWARD)
                            note = f"💰 <b>+{fmt_cents(TTT_WIN_REWARD)}</b> Wallet reward credited!"
                    else:
                        await self._ttt_record(g.x_id, g.x_name, "draw")
                        if g.o_id > 0:
                            await self._ttt_record(g.o_id, g.o_name, "draw")
                    await self._ttt_refresh(q, context.bot, g, extra_note=note)
                    return

                # Update live board with human move first
                await self._ttt_refresh(q, context.bot, g)

                # If vs Olivia AI, play AI move smoothly right after!
                if g.mode == "bot" and g.status == "playing" and g.turn == "O":
                    await asyncio.sleep(0.35)
                    ai_cell = choose_bot_move(list(g.board), g.difficulty, ai_mark="O")
                    if ai_cell is not None:
                        g.play_move(ai_cell, "O")
                        if g.status == "finished":
                            if g.winner == "O":
                                await self._ttt_record(g.x_id, g.x_name, "loss")
                            elif g.winner == "draw":
                                await self._ttt_record(g.x_id, g.x_name, "draw")
                        await self._ttt_refresh(q, context.bot, g)
                return
