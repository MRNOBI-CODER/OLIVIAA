"""Periodic background loop wiring 12:01 AM IST birthday wishes, occasion wishes, 24h bounty auto-refunds, Group Visual Auto-Quiz, trend-aware nudges, memory extraction, and proactive DMs."""

import asyncio
import io
import logging
import random
from datetime import datetime, timedelta, timezone

from adapters.telegram.ui.effects import EFFECT_CONFETTI, effect_kwargs
from adapters.telegram.ui.keyboards import quiz_kb
from adapters.telegram.ui.typography import fmt_cents
from core.ai_router import AIRouter
from core.humanizer import strip_ai_slop
from core.reality_engine import build_live_reality_context, get_india_live_trends, get_today_occasion, now_ist
from db.mongo import MongoManager
from modules.game.anime_quiz import QUIZ_REWARD_CENTS, fetch_quiz_image_bytes, fetch_quiz_image_url, pick_random_question
from modules.game.service import GameService
from workers.memory_worker import run_memory_extraction
from workers.scheduler import find_proactive_candidates, find_silent_groups

logger = logging.getLogger(__name__)

SILENCE_NUDGES = [
    "Oye sab so gaye kya? Group ekdum sunsaan pada hai 👀",
    "Kya scene hai yaar, sab gayab ho gaye aaj?",
    "Itna sannata kyun hai bhai, koi chai-shai pee raha hai kya? ☕",
    "Hello?? Koi zinda hai ya sab busy ban rahe hain 😏",
]


async def _process_birthday_wishes(bot, mongo: MongoManager, router: AIRouter) -> None:
    """At 12:01 AM IST on a user's birthday, Olivia writes a genuine personal AI wish and DMs them with Confetti."""
    cur_ist = now_ist()
    if cur_ist.hour == 0 and cur_ist.minute < 1:
        return

    cursor = mongo.db.users.find({
        "birthday_day": cur_ist.day,
        "$or": [{"birthday_month": cur_ist.month}, {"birthday_month": {"$exists": False}}, {"birthday_month": None}],
        "last_bday_wished_year": {"$ne": cur_ist.year},
        "proactive_opt_out": {"$ne": True},
    })
    users = await cursor.to_list(length=50)
    if not users:
        return

    reality = await build_live_reality_context(cur_ist)
    for u in users:
        uid = int(u["user_id"])
        name = u.get("first_name") or "yaar"
        try:
            mem_docs = (
                await mongo.db.memories.find({"user_id": uid, "scope": "private"})
                .sort("importance", -1)
                .limit(6)
                .to_list(length=6)
            )
            mem_lines = "\n".join(f"- {m.get('content', '')}" for m in mem_docs if m.get("content")) or "- None"
            prompt = (
                "You are Olivia, a warm 21-year-old Indian girl from Patna texting a close friend on Telegram. "
                "It just turned their birthday right now! Write a genuine, heartfelt, playful, personal birthday wish "
                "in natural Hinglish (2-4 lines, normal plain text, warm situational emojis like 🎂✨❤️). "
                "Do NOT sound robotic or like a copy-paste template — write from the heart like a real friend!"
            )
            user_ctx = f"Friend's name: {name}\n{reality}\nWhat you remember about them:\n{mem_lines}"
            resp = await router.generate(system_prompt=prompt, history=[], user_message=user_ctx)
            wish = strip_ai_slop(resp.text) or f"Happy Birthday {name}!! 🎂✨ Raat ke 12 bajte hi sabse pehle wish karne aayi hoon, khush raho hamesha! ❤️"

            await bot.send_message(chat_id=uid, text=wish, **effect_kwargs(EFFECT_CONFETTI, True))
            await mongo.db.users.update_one(
                {"user_id": uid},
                {"$set": {"last_bday_wished_year": cur_ist.year, "last_bday_wished_at": datetime.now(timezone.utc)}},
            )
            logger.info("Sent AI birthday wish to user %s (%s)", uid, name)
        except Exception as exc:
            logger.debug("Birthday wish failed for %s: %s", uid, exc)


async def _process_occasion_wishes(bot, mongo: MongoManager, router: AIRouter) -> None:
    """Send a genuine, unscripted AI wish from Olivia on major Indian/global occasions at the right IST time."""
    cur_ist = now_ist()
    occ = get_today_occasion(cur_ist)
    if not occ or not occ.get("broadcast_ok"):
        return

    if (cur_ist.hour, cur_ist.minute) < (occ["trigger_hour"], occ["trigger_min"]):
        return

    flag_key = f"occasion_sent:{occ['key']}"
    already = await mongo.get_feature_flag(flag_key, default=False)
    if already:
        return

    await mongo.set_feature_flag(flag_key, True)
    reality = await build_live_reality_context(cur_ist)
    try:
        resp = await router.generate(
            system_prompt=(
                "You are Olivia, a 21-year-old girl from Patna, Bihar. Write a warm, natural, real-girl wish "
                "in everyday Hinglish (2-3 short lines, normal plain text, 1-2 fitting emojis) for today's occasion. "
                "Keep it genuine and personal — never generic corporate broadcast style!"
            ),
            history=[],
            user_message=f"Occasion: {occ['label']}\n{reality}",
        )
        wish = strip_ai_slop(resp.text)
    except Exception:
        wish = f"Sabko dil se {occ['label']} ki dher saari shubhkamnayein! ✨❤️"

    if not wish:
        return

    grp_docs = await mongo.db.groups.find({"chat_enabled": {"$ne": False}}).to_list(length=300)
    usr_docs = await mongo.db.users.find({"proactive_opt_out": {"$ne": True}}).to_list(length=500)
    for g in grp_docs:
        try:
            await bot.send_message(chat_id=g["chat_id"], text=wish)
        except Exception:
            pass
    for u in usr_docs:
        try:
            await bot.send_message(chat_id=u["user_id"], text=wish, **effect_kwargs(EFFECT_CONFETTI, True))
        except Exception:
            pass
    logger.info("Sent AI occasion wish for %s", occ["key"])


async def _process_expired_bounties(bot, game: GameService) -> None:
    """Refund 24h unclaimed bounties back to creator's Wallet and notify them."""
    refunded = await game.refund_expired_bounties()
    for r in refunded:
        try:
            await bot.send_message(
                chat_id=r["creator_id"],
                text=(
                    f"🎯 𝐁ᴏᴜɴᴛʏ 𝐄xᴘɪʀᴇᴅ & 𝐑ᴇғᴜɴᴅᴇᴅ!\n\n"
                    f"Your {fmt_cents(r['amount_cents'])} bounty on user `{r['target_id']}` was not claimed within 24 hours.\n"
                    f"The full {fmt_cents(r['amount_cents'])} has been refunded to your Wallet! 💰"
                ),
            )
        except Exception:
            pass


async def _drop_group_auto_quizzes(bot, mongo: MongoManager) -> None:
    """Drop a live Visual Anime Quiz (character photo + 4 open buttons) in active groups where Auto-Quiz is ON."""
    if not await mongo.get_feature_flag("global_game_enabled", default=True):
        return
    if not await mongo.get_feature_flag("global_quiz_enabled", default=True):
        return
    cutoff = datetime.now(timezone.utc) - timedelta(hours=6)
    groups = await mongo.db.groups.find({
        "game_enabled": {"$ne": False},
        "auto_quiz_enabled": {"$ne": False},
        "last_activity_at": {"$gte": cutoff},
    }).to_list(length=100)
    if not groups:
        return

    q = pick_random_question(groups[0]['chat_id'])
    img_bytes = await fetch_quiz_image_bytes(q)
    img_url = "" if img_bytes else await fetch_quiz_image_url(q)
    caption = (
        f"🎌 𝐀ᴜᴛᴏ 𝐀ɴɪᴍᴇ 𝐐ᴜɪᴢ — 𓆩 𝐄ɢᴏ 𝐍ᴇᴛᴡᴏʀᴋꜱ 𓆪\n\n"
        f"📺 {q.anime}\n"
        f"❓ {q.question}\n\n"
        f"💰 First Correct Answer Reward: {fmt_cents(QUIZ_REWARD_CENTS)}!"
    )
    kb = quiz_kb(0, q.idx, q.options, is_group_auto=True)
    for g in groups:
        try:
            if img_bytes:
                photo_buf = io.BytesIO(img_bytes)
                photo_buf.name = "anime_quiz.jpg"
                await bot.send_photo(chat_id=g["chat_id"], photo=photo_buf, caption=caption, reply_markup=kb)
            elif img_url:
                await bot.send_photo(chat_id=g["chat_id"], photo=img_url, caption=caption, reply_markup=kb)
            else:
                await bot.send_message(chat_id=g["chat_id"], text=caption, reply_markup=kb)
        except Exception as exc:
            logger.debug("Auto-quiz drop skipped for %s: %s", g["chat_id"], exc)


async def _natural_group_starter(router: AIRouter) -> str:
    """Occasionally spark a real, unscripted chat about what's trending online in India today."""
    trends = await get_india_live_trends(limit=5)
    if trends and random.random() < 0.55:
        topic = random.choice(trends)
        try:
            resp = await router.generate(
                system_prompt=(
                    "You are Olivia, a 21-year-old college girl from Patna in a Telegram friends group that went quiet. "
                    "Write ONE super casual, natural Hinglish line (max 18 words, plain text, 1 emoji) casually bringing up "
                    "this trending topic like you just saw it on Insta/X and want your friends' opinion. Never sound like a news anchor."
                ),
                history=[],
                user_message=f"Trending topic: {topic}",
            )
            line = strip_ai_slop(resp.text)
            if line:
                return line
        except Exception:
            pass
    return random.choice(SILENCE_NUDGES)


async def background_tick_loop(
    bot,
    mongo: MongoManager,
    router: AIRouter,
    silence_minutes: int = 60,
    interval_seconds: int = 60,
) -> None:
    """Fast 60s tick for birthday/occasion wishes & 24h bounty refunds; memory/nudges every 5m; group Auto-Quiz every 30m."""
    game = GameService(mongo.db)
    tick = 0
    while True:
        await asyncio.sleep(interval_seconds)
        tick += 1
        try:
            await _process_birthday_wishes(bot, mongo, router)
            await _process_occasion_wishes(bot, mongo, router)
            await _process_expired_bounties(bot, game)

            if tick % 30 == 0:
                await _drop_group_auto_quizzes(bot, mongo)

            if tick % 5 != 0:
                continue

            active_chat_ids = await mongo.db.messages_buffer.distinct("chat_id")
            for chat_id in active_chat_ids[:15]:
                docs = (
                    await mongo.db.messages_buffer.find({"chat_id": chat_id, "role": "user"})
                    .sort("created_at", -1)
                    .limit(10)
                    .to_list(length=10)
                )
                if len(docs) < 3:
                    continue
                is_group = int(chat_id) < 0
                user_id = int(docs[0]["user_id"])
                texts = [d.get("content", "") for d in reversed(docs)]
                await run_memory_extraction(mongo.db, router, user_id, int(chat_id), is_group, texts)

            for grp in await find_silent_groups(mongo.db, silence_minutes=silence_minutes):
                chat_id = grp["chat_id"]
                try:
                    nudge = await _natural_group_starter(router)
                    await bot.send_message(chat_id=chat_id, text=nudge)
                    await mongo.db.groups.update_one(
                        {"chat_id": chat_id},
                        {"$set": {"silence_nudged": True, "nudged_at": datetime.now(timezone.utc)}},
                    )
                except Exception as exc:
                    logger.debug("Silence nudge failed for %s: %s", chat_id, exc)

            for cp in await find_proactive_candidates(mongo.db):
                uid = cp["user_id"]
                summary = cp.get("summary", "")
                if not summary:
                    continue
                try:
                    resp = await router.generate(
                        system_prompt="Write one short natural Hinglish follow-up line (max 18 words) about this pending topic. No robotic greetings.",
                        history=[],
                        user_message=summary,
                    )
                    line = strip_ai_slop(resp.text)
                    if line:
                        await bot.send_message(chat_id=uid, text=line)
                    await mongo.db.conversation_checkpoints.update_one(
                        {"_id": cp["_id"]},
                        {"$set": {"nudged": True, "nudged_at": datetime.now(timezone.utc)}},
                    )
                except Exception as exc:
                    logger.debug("Proactive DM skipped for %s: %s", uid, exc)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Background tick error: %s", exc)
