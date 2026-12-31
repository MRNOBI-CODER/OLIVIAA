"""OLIVIA Inline Play-Anywhere Games (@botusername in ANY Friend's DM or Group).

Type `@Iam_oliviabot ` in ANY chat (even private DMs with friends where the bot isn't added):
1. ❌⭕ Tic-Tac-Toe — 1v1 Friend Duel (Blue/Red/Green Bot API 9.4 colored grid + live score + +$150 reward)
2. 🤖 Tic-Tac-Toe — Solo vs Olivia AI (Unbeatable Hard Minimax right inside any DM)
3. ✊✋✌️ Rock Paper Scissors — 1v1 Secret Pick Duel (instant reveal + score + rematch)
4. 🎲 Quick Coin Flip — Heads or Tails instant drop

Isolated callback prefix `inl:` — zero interference with any existing command or handler.
"""

from __future__ import annotations

import asyncio
import html
import logging
import os
import random
import uuid
from dataclasses import dataclass, field

from telegram import (
    InlineKeyboardMarkup,
    InlineQueryResultArticle,
    InputTextMessageContent,
    Update,
)
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import ContextTypes

from adapters.telegram.ui.card_maker import mention_html
from adapters.telegram.ui.keyboards import _btn
from adapters.telegram.ui.typography import fmt_cents, stylize_ego
from config.settings import Settings
from db.mongo import MongoManager
from modules.game.service import GameService
from modules.game.ttt import TTTGame, choose_bot_move

logger = logging.getLogger("olivia.inline")

INLINE_WIN_REWARD = 15_000  # $150 Wallet bonus
RPS_CHOICES = {
    "r": ("✊", "Rock"),
    "p": ("✋", "Paper"),
    "s": ("✌️", "Scissors"),
}
RPS_BEATS = {"r": "s", "p": "r", "s": "p"}


@dataclass
class InlineRPS:
    p1_id: int
    p1_name: str
    p2_id: int = 0
    p2_name: str = "Waiting for Opponent..."
    p1_pick: str = ""
    p2_pick: str = ""
    score_1: int = 0
    score_2: int = 0
    round_num: int = 1
    finished: bool = False


class InlineGameHandlers:
    def __init__(self, mongo: MongoManager, settings: Settings) -> None:
        self.mongo = mongo
        self.settings = settings
        self.game = GameService(mongo.db)
        # Keyed by Telegram's unique inline_message_id
        self.ttt_sessions: dict[str, TTTGame] = {}
        self.rps_sessions: dict[str, InlineRPS] = {}

    async def _credit(self, uid: int, name: str, cents: int) -> None:
        if uid <= 0 or cents <= 0:
            return
        try:
            await self.game.get_or_create_account(uid, name or "Player")
            await self.mongo.db.game_accounts.update_one(
                {"user_id": uid},
                {"$inc": {"wallet_cents": cents}},
            )
        except Exception:
            pass

    async def _edit_inline(self, bot, imid: str, text: str, kb: InlineKeyboardMarkup | None = None) -> None:
        try:
            await bot.edit_message_text(
                inline_message_id=imid,
                text=text,
                parse_mode=ParseMode.HTML,
                reply_markup=kb,
            )
        except BadRequest:
            pass

    # ===================== INLINE QUERY POPUP (@botusername) =====================

    async def handle_inline_query(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        iq = update.inline_query
        if not iq or not iq.from_user:
            return
        u = iq.from_user
        uname = html.escape(u.first_name or "Player")
        qtext = (iq.query or "").strip().lower()

        # 1. Tic-Tac-Toe 1v1 Friend Duel
        ttt_pvp_text = (
            f"<b>{stylize_ego('OLIVIA TIC-TAC-TOE — 1v1 DUEL')}</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"❌ <b>Player X:</b> {mention_html(u.id, u.first_name or 'Player')}\n"
            "⭕ <b>Player O:</b> <i>Waiting for opponent...</i>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "<i>Tap Join below to start playing right here!</i>"
        )
        ttt_pvp_kb = InlineKeyboardMarkup([
            [
                _btn("⚔️ 𝐉ᴏɪɴ & 𝐏ʟᴀʏ (◯)", callback_data=f"inl:ttt:join:{u.id}", style="success"),
                _btn("🤖 𝐏ʟᴀʏ ᴠs 𝐎ʟɪᴠɪᴀ", callback_data=f"inl:ttt:bot:{u.id}", style="primary"),
            ]
        ])

        # 2. Tic-Tac-Toe Solo vs Olivia AI
        ttt_bot_text = (
            f"<b>{stylize_ego('OLIVIA TIC-TAC-TOE — VS AI')}</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"❌ <b>Player X:</b> {mention_html(u.id, u.first_name or 'Player')}\n"
            "⭕ <b>Player O:</b> <b>Olivia AI</b> <i>(Hard)</i>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "<i>Tap Start Match to play on the colored 3×3 board!</i>"
        )
        ttt_bot_kb = InlineKeyboardMarkup([
            [_btn("🚀 𝐒ᴛᴀʀᴛ ᴠs 𝐎ʟɪᴠɪᴀ 𝐀𝐈", callback_data=f"inl:ttt:bot:{u.id}", style="danger")]
        ])

        # 3. Rock Paper Scissors 1v1 Duel
        rps_text = (
            f"<b>{stylize_ego('ROCK PAPER SCISSORS — 1v1')}</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"• <b>Challenger:</b> {mention_html(u.id, u.first_name or 'Player')}\n"
            "• <b>Opponent:</b> <i>Waiting...</i>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "<i>Both players pick secretly below — instant reveal!</i>"
        )
        rps_kb = InlineKeyboardMarkup([
            [
                _btn("✊ 𝐑ᴏᴄᴋ", callback_data=f"inl:rps:pick:{u.id}:r", style="danger"),
                _btn("✋ 𝐏ᴀᴘᴇʀ", callback_data=f"inl:rps:pick:{u.id}:p", style="primary"),
                _btn("✌️ 𝐒ᴄɪssᴏʀs", callback_data=f"inl:rps:pick:{u.id}:s", style="success"),
            ]
        ])

        # 4. Instant Coin Flip
        coin = random.choice(["🪙 HEADS", "🪙 TAILS"])
        coin_text = (
            f"<b>{stylize_ego('OLIVIA COIN FLIP')}</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"• <b>Flipped by:</b> {uname}\n"
            f"• <b>Result:</b> <b>{coin}</b>"
        )

        # 5. OLIVIA ARENA Mini App Room Cards (Zero-leak Telegram Direct Mini App links)
        bot_uname = (getattr(self.settings, "telegram_bot_username", "") or "Iam_oliviabot").lstrip("@")
        app_name = (os.getenv("ARCADE_MINIAPP_NAME") or "arena").strip().strip("/") or "arena"
        arena_games = [
            ("uno", "🃏", "UNO Royale", "uno cards royale fan deck multiplayer", "Glossy curved fan cards, +2/+4 stacking & live UNO! room"),
            ("ludo", "🎲", "Ludo Imperial", "ludo dice board race multiplayer", "Obsidian jewel board, animated pawns, kill sparks & 2–4P room"),
            ("carrom", "🎯", "Carrom Pro", "carrom board striker physics 1v1", "Teak & brass board, predictive aim ray & Red Queen bonus"),
            ("snakes", "🐍", "Snakes & Ladders", "snakes ladders quick board", "Neon 10×10 board with glowing serpents & golden ladders"),
            ("mines", "💎", "Mines VIP", "mines gem bomb multiplier vip", "5×5 obsidian gem grid — dodge bombs & cash out up to 18x"),
            ("crash", "🚀", "Crash Rocket", "crash rocket multiplier curve", "Watch the neon rocket climb & cash out before it explodes"),
            ("chess", "♟️", "Chess Arena", "chess grandmaster kai minimax 1v1", "Sculpted SVG Staunton pieces, full rules & Alpha-Beta KAI AI"),
            ("g2048", "⚡", "2048 Neon", "2048 neon puzzle tiles", "Obsidian-glass 4×4 tile merger with milestone coin drops"),
            ("fasttap", "🔥", "Fast Tap Duel", "fast tap speed duel reflex", "10-second reflex battle vs KAI & EGO Squad (+$120 reward)"),
        ]
        arena_items = []
        for gkey, gemo, gtitle, gtags, gdesc in arena_games:
            rcode = f"OLV-{uuid.uuid4().hex[:4].upper()}"
            direct_miniapp_url = f"https://t.me/{bot_uname}/{app_name}?startapp={gkey}_{rcode}"
            join_link = f"https://t.me/{bot_uname}?start=room_{rcode}_{gkey}"
            card_text = (
                f"{gemo} <b>{stylize_ego(f'OLIVIA ARENA — {gtitle.upper()}')}</b>\n"
                "━━━━━━━━━━━━━━━━━━\n"
                f"• <b>Room Host:</b> {mention_html(u.id, u.first_name or 'Player')}\n"
                f"• <b>Room Code:</b> <code>{rcode}</code>\n"
                "• <b>Squad:</b> Friends + Olivia, KAI, DUKEY &amp; AZAI\n"
                "━━━━━━━━━━━━━━━━━━\n"
                "<i>Tap below to open full-screen natively inside Telegram!</i>"
            )
            card_kb = InlineKeyboardMarkup([
                [_btn(f"{gemo} Open {gtitle}", url=direct_miniapp_url, style="primary")],
                [_btn("💰 Open in DM (Wallet Sync)", url=join_link, style="success")],
            ])
            arena_items.append((
                f"arcade web arena {gtags}",
                InlineQueryResultArticle(
                    id=f"arena_{gkey}_{uuid.uuid4().hex[:6]}",
                    title=f"{gemo} Play {gtitle} — Room {rcode}",
                    description=gdesc,
                    input_message_content=InputTextMessageContent(card_text, parse_mode=ParseMode.HTML),
                    reply_markup=card_kb,
                ),
            ))

        all_items = arena_items + [
            (
                "ttt 1v1 tic tac toe duel friend",
                InlineQueryResultArticle(
                    id=f"ttt_pvp_{uuid.uuid4().hex[:8]}",
                    title="❌⭕ Tic-Tac-Toe — 1v1 Friend Duel",
                    description="Play live Tic-Tac-Toe right inside this DM or group (+$150 win bonus)",
                    input_message_content=InputTextMessageContent(ttt_pvp_text, parse_mode=ParseMode.HTML),
                    reply_markup=ttt_pvp_kb,
                ),
            ),
            (
                "ttt ai bot solo olivia",
                InlineQueryResultArticle(
                    id=f"ttt_bot_{uuid.uuid4().hex[:8]}",
                    title="🤖 Tic-Tac-Toe — Solo vs Olivia AI",
                    description="Challenge Olivia's unbeatable Hard AI right inside any chat",
                    input_message_content=InputTextMessageContent(ttt_bot_text, parse_mode=ParseMode.HTML),
                    reply_markup=ttt_bot_kb,
                ),
            ),
            (
                "rps rock paper scissors duel",
                InlineQueryResultArticle(
                    id=f"rps_{uuid.uuid4().hex[:8]}",
                    title="✊✋✌️ Rock Paper Scissors — 1v1",
                    description="Secret-pick 1v1 duel with live score & instant rematch",
                    input_message_content=InputTextMessageContent(rps_text, parse_mode=ParseMode.HTML),
                    reply_markup=rps_kb,
                ),
            ),
            (
                "coin flip heads tails toss",
                InlineQueryResultArticle(
                    id=f"coin_{uuid.uuid4().hex[:8]}",
                    title="🪙 Instant Coin Flip",
                    description="Flip a fair coin right in chat (Heads / Tails)",
                    input_message_content=InputTextMessageContent(coin_text, parse_mode=ParseMode.HTML),
                ),
            ),
        ]

        results = [item for tags, item in all_items if (not qtext or qtext in tags)]
        if not results:
            results = [item for _, item in all_items]

        try:
            await iq.answer(results, cache_time=0, is_personal=True)
        except Exception as exc:
            logger.debug("Inline answer skipped: %s", exc)

    # ===================== INLINE TIC-TAC-TOE RENDERERS =====================

    def _ttt_text(self, g: TTTGame, note: str = "") -> str:
        p_x = mention_html(g.x_id, g.x_name)
        p_o = mention_html(g.o_id, g.o_name) if g.o_id > 0 else f"<b>{html.escape(g.o_name)}</b>"
        mode_tag = "1v1 PvP" if g.mode == "pvp" else f"{g.difficulty.title()} AI"
        if g.winner == "X":
            st = f"🏆 <b>{p_x} wins!</b>"
        elif g.winner == "O":
            st = f"🏆 <b>{p_o} wins!</b>"
        elif g.winner == "draw":
            st = "🤝 <b>It's a draw!</b>"
        else:
            cur = p_x if g.turn == "X" else p_o
            st = f"⚡ {cur}'s turn  •  <i>{mode_tag}</i>"
        tail = f"\n{note}" if note else ""
        return (
            f"<b>{stylize_ego('OLIVIA TIC-TAC-TOE')}</b>  •  <b>{g.score_x} : {g.score_o}</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"❌ {p_x}  vs  ⭕ {p_o}\n"
            f"{st}{tail}"
        )

    def _ttt_kb(self, g: TTTGame) -> InlineKeyboardMarkup:
        rows = []
        for r in range(3):
            row = []
            for c in range(3):
                idx = r * 3 + c
                mark = g.board[idx]
                if mark == "X":
                    row.append(_btn("✕", callback_data=f"inl:ttt:m:{idx}", style="danger"))
                elif mark == "O":
                    row.append(_btn("◯", callback_data=f"inl:ttt:m:{idx}", style="success"))
                else:
                    row.append(_btn(" ", callback_data=f"inl:ttt:m:{idx}", style="primary"))
            rows.append(row)

        if g.status == "playing":
            if g.turn == "X":
                rows.append([_btn(f"⚡ {g.x_name[:18]}'s turn", callback_data="inl:noop", style="danger")])
            else:
                rows.append([_btn(f"⚡ {g.o_name[:18]}'s turn", callback_data="inl:noop", style="success")])
            rows.append([
                _btn("🔄 𝐑ᴇsᴛᴀʀᴛ", callback_data="inl:ttt:restart", style="primary"),
                _btn("🛑 𝐄ɴᴅ", callback_data="inl:ttt:end", style="danger"),
            ])
        else:
            rows.append([
                _btn("🔄 𝐏ʟᴀʏ 𝐀ɢᴀɪɴ", callback_data="inl:ttt:restart", style="success"),
                _btn("🛑 𝐄ɴᴅ", callback_data="inl:ttt:end", style="danger"),
            ])
        return InlineKeyboardMarkup(rows)

    # ===================== INLINE RPS RENDERERS =====================

    def _rps_text(self, r: InlineRPS, verdict: str = "") -> str:
        p1 = mention_html(r.p1_id, r.p1_name)
        p2 = mention_html(r.p2_id, r.p2_name) if r.p2_id > 0 else "<i>Waiting...</i>"
        if r.finished:
            e1, n1 = RPS_CHOICES[r.p1_pick]
            e2, n2 = RPS_CHOICES[r.p2_pick]
            body = (
                f"• {p1}: <b>{e1} {n1}</b>\n"
                f"• {p2}: <b>{e2} {n2}</b>\n\n"
                f"{verdict}"
            )
        else:
            s1 = "✅ Ready" if r.p1_pick else "⏳ Picking..."
            s2 = "✅ Ready" if r.p2_pick else "⏳ Waiting..."
            body = f"• {p1}: <i>{s1}</i>\n• {p2}: <i>{s2}</i>\n\n<i>Pick secretly below!</i>"
        return (
            f"<b>{stylize_ego('ROCK PAPER SCISSORS')}</b>  •  <b>{r.score_1} : {r.score_2}</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"{body}"
        )

    def _rps_kb(self, r: InlineRPS) -> InlineKeyboardMarkup:
        if r.finished:
            return InlineKeyboardMarkup([
                [
                    _btn("🔄 𝐑ᴇᴍᴀᴛᴄʜ", callback_data="inl:rps:rematch", style="success"),
                    _btn("🛑 𝐄ɴᴅ", callback_data="inl:rps:end", style="danger"),
                ]
            ])
        return InlineKeyboardMarkup([
            [
                _btn("✊ 𝐑ᴏᴄᴋ", callback_data=f"inl:rps:pick:{r.p1_id}:r", style="danger"),
                _btn("✋ 𝐏ᴀᴘᴇʀ", callback_data=f"inl:rps:pick:{r.p1_id}:p", style="primary"),
                _btn("✌️ 𝐒ᴄɪssᴏʀs", callback_data=f"inl:rps:pick:{r.p1_id}:s", style="success"),
            ]
        ])

    # ===================== UNIFIED INLINE CALLBACK ROUTER =====================

    async def handle_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        q = update.callback_query
        if not q or not q.data or not q.from_user:
            return
        imid = q.inline_message_id
        if not imid:
            await q.answer("Start this game via inline mode (@botusername)!", show_alert=True)
            return

        u = q.from_user
        parts = q.data.split(":")
        if len(parts) < 2 or parts[0] != "inl":
            return
        if parts[1] == "noop":
            await q.answer()
            return

        game_kind = parts[1]
        action = parts[2] if len(parts) > 2 else ""

        # ---- A. INLINE TIC-TAC-TOE ----
        if game_kind == "ttt":
            if action == "join" and len(parts) >= 4 and parts[3].isdigit():
                host_id = int(parts[3])
                if u.id == host_id:
                    await q.answer("Wait for your friend to tap Join, or tap Play vs Olivia!", show_alert=True)
                    return
                host_doc = await self.mongo.db.users.find_one({"user_id": host_id}) or {}
                host_name = str(host_doc.get("first_name") or host_doc.get("name") or "Player X")
                g = TTTGame(
                    chat_id=0,
                    x_id=host_id,
                    x_name=host_name,
                    o_id=u.id,
                    o_name=u.first_name or "Player O",
                    mode="pvp",
                    difficulty="hard",
                    status="playing",
                )
                self.ttt_sessions[imid] = g
                await q.answer("Joined as ◯! Match started!")
                await self._edit_inline(context.bot, imid, self._ttt_text(g), self._ttt_kb(g))
                return

            if action == "bot" and len(parts) >= 4 and parts[3].isdigit():
                g = TTTGame(
                    chat_id=0,
                    x_id=u.id,
                    x_name=u.first_name or "Player",
                    o_id=0,
                    o_name="Olivia AI",
                    mode="bot",
                    difficulty="hard",
                    status="playing",
                )
                self.ttt_sessions[imid] = g
                await q.answer("Playing vs Olivia (Hard AI)!")
                await self._edit_inline(context.bot, imid, self._ttt_text(g), self._ttt_kb(g))
                return

            g = self.ttt_sessions.get(imid)
            if not g:
                await q.answer("Match expired — type @botusername to start a new game!", show_alert=True)
                return

            if action == "end":
                if u.id not in (g.x_id, g.o_id):
                    await q.answer("Only match players can end this game!", show_alert=True)
                    return
                self.ttt_sessions.pop(imid, None)
                await q.answer("Game ended.")
                await self._edit_inline(
                    context.bot,
                    imid,
                    f"🛑 Tic-Tac-Toe ended by {mention_html(u.id, u.first_name or 'Player')}.\n"
                    f"Final Score: <b>{g.score_x} : {g.score_o}</b>",
                )
                return

            if action == "restart":
                if u.id not in (g.x_id, g.o_id):
                    await q.answer("Only match players can restart!", show_alert=True)
                    return
                g.reset_round(swap_starter=False)
                await q.answer("New round!")
                await self._edit_inline(context.bot, imid, self._ttt_text(g), self._ttt_kb(g))
                return

            if action == "m" and len(parts) >= 4 and parts[3].isdigit():
                cell = int(parts[3])
                if g.status != "playing":
                    await q.answer("Round over! Tap Play Again.", show_alert=True)
                    return
                if g.board[cell]:
                    await q.answer("Square already taken!")
                    return
                expected = g.x_id if g.turn == "X" else g.o_id
                if u.id != expected:
                    await q.answer("It's not your turn!", show_alert=True)
                    return

                # Refresh real display name when player taps
                if g.turn == "X" and u.first_name:
                    g.x_name = u.first_name
                elif g.turn == "O" and u.first_name:
                    g.o_name = u.first_name

                g.play_move(cell, g.turn)
                await q.answer()

                if g.status == "finished":
                    note = ""
                    if g.winner == "X":
                        await self._credit(g.x_id, g.x_name, INLINE_WIN_REWARD)
                        note = f"💰 <b>+{fmt_cents(INLINE_WIN_REWARD)}</b> Wallet credited!"
                    elif g.winner == "O" and g.o_id > 0:
                        await self._credit(g.o_id, g.o_name, INLINE_WIN_REWARD)
                        note = f"💰 <b>+{fmt_cents(INLINE_WIN_REWARD)}</b> Wallet credited!"
                    await self._edit_inline(context.bot, imid, self._ttt_text(g, note), self._ttt_kb(g))
                    return

                await self._edit_inline(context.bot, imid, self._ttt_text(g), self._ttt_kb(g))

                if g.mode == "bot" and g.status == "playing" and g.turn == "O":
                    await asyncio.sleep(0.30)
                    ai_cell = choose_bot_move(list(g.board), g.difficulty, ai_mark="O")
                    if ai_cell is not None:
                        g.play_move(ai_cell, "O")
                        await self._edit_inline(context.bot, imid, self._ttt_text(g), self._ttt_kb(g))
                return

        # ---- B. INLINE ROCK PAPER SCISSORS ----
        if game_kind == "rps":
            if action == "end":
                r = self.rps_sessions.pop(imid, None)
                await q.answer("RPS ended.")
                if r:
                    await self._edit_inline(
                        context.bot,
                        imid,
                        f"🛑 Rock Paper Scissors ended.\nFinal Score: <b>{r.score_1} : {r.score_2}</b>",
                    )
                return

            if action == "rematch":
                r = self.rps_sessions.get(imid)
                if not r:
                    await q.answer("Match expired!", show_alert=True)
                    return
                if u.id not in (r.p1_id, r.p2_id):
                    await q.answer("Only match players can start a rematch!", show_alert=True)
                    return
                r.p1_pick = ""
                r.p2_pick = ""
                r.finished = False
                r.round_num += 1
                await q.answer("New round — pick secretly!")
                await self._edit_inline(context.bot, imid, self._rps_text(r), self._rps_kb(r))
                return

            if action == "pick" and len(parts) >= 5:
                host_id = int(parts[3]) if parts[3].isdigit() else 0
                choice = parts[4]
                if choice not in RPS_CHOICES:
                    return
                r = self.rps_sessions.get(imid)
                if not r:
                    host_doc = await self.mongo.db.users.find_one({"user_id": host_id}) or {}
                    host_name = str(host_doc.get("first_name") or host_doc.get("name") or "Player 1")
                    r = InlineRPS(p1_id=host_id, p1_name=host_name)
                    self.rps_sessions[imid] = r

                if r.finished:
                    await q.answer("Round finished — tap Rematch!", show_alert=True)
                    return

                if u.id == r.p1_id:
                    if r.p1_pick:
                        await q.answer("You already locked your pick!", show_alert=True)
                        return
                    r.p1_name = u.first_name or r.p1_name
                    r.p1_pick = choice
                    await q.answer(f"Locked {RPS_CHOICES[choice][1]}!")
                else:
                    if r.p2_id == 0:
                        r.p2_id = u.id
                        r.p2_name = u.first_name or "Player 2"
                    elif u.id != r.p2_id:
                        await q.answer("This 1v1 duel already has 2 players!", show_alert=True)
                        return
                    if r.p2_pick:
                        await q.answer("You already locked your pick!", show_alert=True)
                        return
                    r.p2_pick = choice
                    await q.answer(f"Locked {RPS_CHOICES[choice][1]}!")

                if r.p1_pick and r.p2_pick:
                    r.finished = True
                    if r.p1_pick == r.p2_pick:
                        verdict = "🤝 <b>It's a Draw!</b>"
                    elif RPS_BEATS[r.p1_pick] == r.p2_pick:
                        r.score_1 += 1
                        verdict = f"🏆 <b>{mention_html(r.p1_id, r.p1_name)} wins Round {r.round_num}!</b>"
                    else:
                        r.score_2 += 1
                        verdict = f"🏆 <b>{mention_html(r.p2_id, r.p2_name)} wins Round {r.round_num}!</b>"
                    await self._edit_inline(context.bot, imid, self._rps_text(r, verdict), self._rps_kb(r))
                else:
                    await self._edit_inline(context.bot, imid, self._rps_text(r), self._rps_kb(r))
                return
