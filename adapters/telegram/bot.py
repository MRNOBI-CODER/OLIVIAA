import asyncio
import logging

from telegram import BotCommand
from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    ChatMemberHandler,
    CommandHandler,
    InlineQueryHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from adapters.telegram.dedupe import UpdateDeduplicator
from adapters.telegram.arcade_handlers import ArcadeHandlers
from adapters.telegram.inline_games import InlineGameHandlers
from adapters.telegram.extra_handlers import ExtraHandlers
from adapters.telegram.handlers import OliviaHandlers
from adapters.telegram.mod_handlers import ModHandlers
from adapters.telegram.reply_gate import GroupReplyGate
from config.settings import get_settings
from core.ai_router import AIRouter
from core.health_server import HealthServer
from core.humanizer import AntiRepetitionBuffer
from core.logger import BotLogger
from core.prompt_builder import load_identity
from db.mongo import MongoManager
from workers.runner import background_tick_loop

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("olivia")


async def _lease_heartbeat(mongo: MongoManager, worker_id: str, ttl: int) -> None:
    while True:
        await asyncio.sleep(max(10, ttl // 2))
        ok = await mongo.acquire_or_renew_lease("telegram_bot", worker_id, ttl)
        if not ok:
            logger.error("Lost worker lease to another instance! Exiting to avoid 409 Conflict.")
            raise SystemExit(1)


_TRANSIENT_ERR_TYPES = {
    "ReadError",
    "ConnectError",
    "RemoteProtocolError",
    "ReadTimeout",
    "ConnectTimeout",
    "WriteTimeout",
    "PoolTimeout",
    "NetworkError",
    "TimedOut",
    "RetryAfter",
}

_BENIGN_ERR_TOKENS = (
    "query is too old",
    "message is not modified",
    "message to be replied not found",
    "message to edit not found",
    "message can't be deleted",
    "timed out",
    "httpx.readerror",
    "httpx.connecterror",
    "remoteprotocolerror",
    "connection reset by peer",
    "bot was blocked by the user",
    "bot was kicked",
    "user is deactivated",
    "not enough rights to send",
    "have no rights to send a message",
    "chat not found",
)


async def _global_error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    exc = context.error if context else None
    if not exc:
        return
    err_type = type(exc).__name__
    err_low = str(exc).lower()
    # Ignore transient Telegram polling/network blips & harmless deleted-message noise
    if err_type in _TRANSIENT_ERR_TYPES or any(k in err_low for k in _BENIGN_ERR_TOKENS):
        logger.debug("Ignored transient/benign Telegram error (%s): %s", err_type, exc)
        return
    logger.exception("Unhandled error while processing update %s: %s", type(update).__name__, exc)
    tg_log = context.application.bot_data.get("tg_logger") if context and context.application else None
    if tg_log:
        await tg_log.log_error(context.bot, type(update).__name__, exc)


def main() -> None:
    settings = get_settings()
    identity = load_identity()
    mongo = MongoManager(settings.mongo_uri, settings.mongo_db_name)
    tg_logger = BotLogger(settings.log_group_id)

    router = AIRouter(
        cerebras_api_key=settings.cerebras_api_key,
        cerebras_api_keys=settings.all_cerebras_keys,
        cerebras_model=settings.cerebras_model,
        gemini_api_key=settings.gemini_api_key,
        gemini_api_keys=settings.all_gemini_keys,
        gemini_model=settings.gemini_model,
        groq_api_key=settings.groq_api_key,
        groq_api_keys=settings.all_groq_keys,
        groq_model=settings.groq_model,
        openrouter_api_key=settings.openrouter_api_key,
        openrouter_model=settings.openrouter_model,
        timeout_seconds=settings.ai_timeout_seconds,
    )
    reply_gate = GroupReplyGate(
        bot_username=settings.telegram_bot_username,
        join_probability=settings.group_join_probability,
        min_gap_seconds=settings.group_min_gap_seconds,
        max_msgs_per_10min=settings.group_max_msgs_per_10min,
    )
    handlers = OliviaHandlers(
        mongo=mongo,
        router=router,
        identity=identity,
        reply_gate=reply_gate,
        dedupe=UpdateDeduplicator(),
        anti_repeat=AntiRepetitionBuffer(),
        settings=settings,
    )
    handlers.tg_logger = tg_logger
    extra = ExtraHandlers(mongo=mongo, settings=settings, router=router)
    arcade = ArcadeHandlers(mongo=mongo, settings=settings, router=router)
    inline_games = InlineGameHandlers(mongo=mongo, settings=settings)
    handlers.arcade = arcade
    mod = ModHandlers(mongo=mongo, settings=settings, started_at=handlers._started_at)

    async def _status_snapshot() -> dict:
        return {
            "version": "v8.5-ultimate",
            "db_ok": await mongo.ping(),
            "users": await mongo.db.users.count_documents({}),
            "groups": await mongo.db.groups.count_documents({}),
            "stickers": await mongo.db.stickers_bank.count_documents({}),
            "gemini_keys": len(router.gemini_keys),
            "groq_keys": len(router.groq_keys),
        }

    health = HealthServer(port=settings.port, status_provider=_status_snapshot)

    async def post_init(app) -> None:
        if settings.bot_mode == "polling":
            await health.start()

        try:
            me = await app.bot.get_me()
            if me and me.username:
                reply_gate.set_bot_username(me.username)
                handlers.bot_username = me.username
                logger.info("Connected as @%s (id=%s)", me.username, me.id)
        except Exception as exc:
            logger.warning("Could not auto-fetch bot username: %s", exc)

        try:
            await app.bot.set_my_commands([
                BotCommand("start", "Open Olivia main menu"),
                BotCommand("pfp", "View your DP & full profile card"),
                BotCommand("profile", "Your profile & stats with DP"),
                BotCommand("search", "Live web search with Olivia"),
                BotCommand("marry", "Propose to someone (reply)"),
                BotCommand("divorce", "End your marriage"),
                BotCommand("hug", "Give someone a warm hug (reply)"),
                BotCommand("kiss", "Give someone a cute kiss (reply)"),
                BotCommand("roast", "Playful Hinglish roast on a friend"),
                BotCommand("tod", "Play Truth or Dare"),
                BotCommand("game", "Open Game Center"),
                BotCommand("bal", "Check wallet & bank balance"),
                BotCommand("bank", "Open FREE Safe Bank"),
                BotCommand("wanted", "Live Auto-Wanted target & prize"),
                BotCommand("bounty", "Place 24h bounty (min $1,000 Wallet)"),
                BotCommand("daily", "Claim daily bonus"),
                BotCommand("work", "Earn quick cash"),
                BotCommand("quiz", "Play Visual Anime Quiz"),
                BotCommand("heist", "Start a $100 team vault heist in groups"),
                BotCommand("repo", "Bot repository"),
                BotCommand("shop", "Buy shields, bikes, cars & gifts"),
                BotCommand("garage", "View your Bikes & Cars with IDs"),
                BotCommand("gift", "Gift a Bike, Car or Item to friend"),
                BotCommand("sell", "Sell a Bike or Car for 65% cash"),
                BotCommand("leaderboard", "Global leaderboard & rankings"),
                BotCommand("help", "All commands & Group Auto-Quiz toggle"),
            ])
        except Exception as exc:
            logger.warning("Could not register bot commands menu: %s", exc)

        app.bot_data['tg_logger'] = tg_logger
        await mongo.init_indexes()
        try:
            saved_log_id = await mongo.get_logger_chat_id(default=settings.log_group_id)
            tg_logger.set_target(saved_log_id)
            log_slot = await mongo.get_media_slot("logger_media")
            if log_slot and log_slot.get("file_id"):
                tg_logger.set_media(log_slot["file_id"], log_slot.get("media_type", "photo"))
        except Exception as exc:
            logger.debug("Logger DB config load skipped: %s", exc)
        try:
            db_ok = await mongo.ping()
            await tg_logger.log_startup(app.bot, handlers.bot_username, 'V8.5 Ultimate', db_ok, len(router.gemini_keys), len(router.groq_keys))
        except Exception:
            pass
        acquired = await mongo.acquire_or_renew_lease(
            "telegram_bot",
            settings.worker_id,
            settings.lease_ttl_seconds,
            force_takeover=settings.force_lease_takeover,
        )
        if not acquired:
            raise RuntimeError("Another OLIVIA worker already holds the active lease!")
        app.bot_data["lease_task"] = asyncio.create_task(
            _lease_heartbeat(mongo, settings.worker_id, settings.lease_ttl_seconds)
        )
        app.bot_data["bg_task"] = asyncio.create_task(
            background_tick_loop(app.bot, mongo, router, silence_minutes=settings.group_silence_minutes)
        )
        logger.info("OLIVIA V8.5 Ultimate initialized in %s mode (worker=%s)", settings.bot_mode, settings.worker_id)

    async def post_shutdown(app) -> None:
        for key in ("lease_task", "bg_task"):
            task = app.bot_data.get(key)
            if task:
                task.cancel()
        await health.stop()
        await mongo.release_lease("telegram_bot", settings.worker_id)
        mongo.close()
        logger.info("OLIVIA V8.5 Ultimate shut down cleanly.")

    app = (
        ApplicationBuilder()
        .token(settings.telegram_bot_token)
        .concurrent_updates(True)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )

    # User & UI commands
    app.add_handler(CommandHandler("start", handlers.cmd_start))
    app.add_handler(CommandHandler("profile", handlers.cmd_profile))
    app.add_handler(CommandHandler("pfp", handlers.cmd_pfp))
    app.add_handler(CommandHandler("info", handlers.cmd_pfp))
    app.add_handler(CommandHandler("settings", handlers.cmd_settings))
    app.add_handler(CommandHandler("memory", handlers.cmd_memory))
    app.add_handler(CommandHandler("remember", handlers.cmd_remember))
    app.add_handler(CommandHandler("search", handlers.cmd_search))
    app.add_handler(CommandHandler("forget", handlers.cmd_forget))
    app.add_handler(CommandHandler("help", handlers.cmd_help))
    app.add_handler(CommandHandler("about", handlers.cmd_about))
    app.add_handler(CommandHandler("privacy", handlers.cmd_privacy))

    # Social & Fun commands
    app.add_handler(CommandHandler("marry", extra.cmd_marry))
    app.add_handler(CommandHandler("divorce", extra.cmd_divorce))
    app.add_handler(CommandHandler("hug", extra.cmd_hug))
    app.add_handler(CommandHandler("kiss", extra.cmd_kiss))
    app.add_handler(CommandHandler("roast", extra.cmd_roast))
    app.add_handler(CommandHandler("tod", extra.cmd_tod))

    # Game panels & commands
    app.add_handler(CommandHandler("game", handlers.cmd_game))
    app.add_handler(CommandHandler("daily", handlers.cmd_daily))
    app.add_handler(CommandHandler("work", handlers.cmd_work))
    app.add_handler(CommandHandler("quiz", handlers.cmd_quiz))
    app.add_handler(CommandHandler("heist", handlers.cmd_heist))
    app.add_handler(CommandHandler("repo", handlers.cmd_repo))
    app.add_handler(CommandHandler("bank", handlers.cmd_bank))
    app.add_handler(CommandHandler("shop", handlers.cmd_shop))
    app.add_handler(CommandHandler("ranking", handlers.cmd_ranking))
    app.add_handler(CommandHandler("leaderboard", handlers.cmd_leaderboard))
    app.add_handler(CommandHandler("top", handlers.cmd_leaderboard))
    app.add_handler(CommandHandler("wanted", extra.cmd_wanted))
    app.add_handler(CommandHandler("balance", extra.cmd_balance))
    app.add_handler(CommandHandler("bal", extra.cmd_balance))
    app.add_handler(CommandHandler("wallet", extra.cmd_balance))
    app.add_handler(CommandHandler("deposit", extra.cmd_deposit))
    app.add_handler(CommandHandler("withdraw", extra.cmd_withdraw))
    app.add_handler(CommandHandler("give", extra.cmd_give))
    app.add_handler(CommandHandler("gift", extra.cmd_gift))
    app.add_handler(CommandHandler("sell", extra.cmd_sell))
    app.add_handler(CommandHandler("rob", extra.cmd_rob))
    app.add_handler(CommandHandler("kill", extra.cmd_kill))
    app.add_handler(CommandHandler("revive", extra.cmd_revive))
    app.add_handler(CommandHandler("protect", extra.cmd_protect))
    app.add_handler(CommandHandler("bounty", extra.cmd_bounty))
    app.add_handler(CommandHandler("lottery", extra.cmd_lottery))
    app.add_handler(CommandHandler("stats", extra.cmd_stats))
    app.add_handler(CommandHandler("inventory", extra.cmd_inventory))
    app.add_handler(CommandHandler("garage", extra.cmd_garage))
    app.add_handler(CommandHandler("vault", extra.cmd_vault))

    # Group Moderation & Basic Utility commands
    app.add_handler(CommandHandler("ban", mod.cmd_ban))
    app.add_handler(CommandHandler("unban", mod.cmd_unban))
    app.add_handler(CommandHandler("kick", mod.cmd_kick))
    app.add_handler(CommandHandler("mute", mod.cmd_mute))
    app.add_handler(CommandHandler("unmute", mod.cmd_unmute))
    app.add_handler(CommandHandler("warn", mod.cmd_warn))
    app.add_handler(CommandHandler("unwarn", mod.cmd_unwarn))
    app.add_handler(CommandHandler("pin", mod.cmd_pin))
    app.add_handler(CommandHandler("unpin", mod.cmd_unpin))
    app.add_handler(CommandHandler("del", mod.cmd_del))
    app.add_handler(CommandHandler("id", mod.cmd_id))
    app.add_handler(CommandHandler("ping", mod.cmd_ping))
    app.add_handler(CommandHandler("rules", mod.cmd_rules))
    app.add_handler(CommandHandler("setrules", mod.cmd_setrules))

    # Owner & Admin commands
    app.add_handler(CommandHandler("owner", handlers.cmd_owner))
    app.add_handler(CommandHandler("additem", extra.cmd_additem))
    app.add_handler(CommandHandler("delitem", extra.cmd_delitem))
    app.add_handler(CommandHandler("setitempic", extra.cmd_setitempic))
    app.add_handler(CommandHandler("addpack", extra.cmd_addpack))
    app.add_handler(CommandHandler("delpack", extra.cmd_delpack))
    app.add_handler(CommandHandler("setmedia", handlers.cmd_setmedia))
    app.add_handler(CommandHandler("resetmedia", handlers.cmd_resetmedia))
    app.add_handler(CommandHandler("admin", handlers.cmd_admin))
    app.add_handler(CommandHandler("testai", handlers.cmd_testai))
    app.add_handler(CommandHandler("botstatus", extra.cmd_botstatus))
    app.add_handler(CommandHandler("grouplist", extra.cmd_grouplist))
    app.add_handler(CommandHandler("broadcast", extra.cmd_broadcast))
    app.add_handler(CommandHandler("gbroadcast", extra.cmd_gbroadcast))
    app.add_handler(CommandHandler("addadmin", extra.cmd_addadmin))
    app.add_handler(CommandHandler("deladmin", extra.cmd_deladmin))
    app.add_handler(CommandHandler("tag", extra.cmd_tag))
    app.add_handler(CommandHandler("tagall", extra.cmd_tagall))

    # OLIVIA Arcade signature games
    app.add_handler(CommandHandler("games", arcade.cmd_games))
    app.add_handler(CommandHandler("arcade", arcade.cmd_arcade))
    app.add_handler(CommandHandler("undercover", arcade.cmd_undercover))
    app.add_handler(CommandHandler("battle", arcade.cmd_battle))
    app.add_handler(CommandHandler("kbc", arcade.cmd_kbc))
    app.add_handler(CommandHandler("wordseek", arcade.cmd_wordseek))
    app.add_handler(CommandHandler("workseek", arcade.cmd_wordseek))
    app.add_handler(CommandHandler("ws", arcade.cmd_wordseek))
    app.add_handler(CommandHandler("redlight", arcade.cmd_redlight))
    app.add_handler(CommandHandler("ludo", arcade.cmd_ludo))
    app.add_handler(CommandHandler("chatludo", arcade.cmd_chatludo))
    app.add_handler(CommandHandler("uno", arcade.cmd_uno))
    app.add_handler(CommandHandler("chess", arcade.cmd_chess))
    app.add_handler(CommandHandler("carrom", arcade.cmd_carrom))
    app.add_handler(CommandHandler("mines", arcade.cmd_mines))
    app.add_handler(CommandHandler("crash", arcade.cmd_crash))
    app.add_handler(CommandHandler("snakes", arcade.cmd_snakes))
    app.add_handler(CommandHandler("2048", arcade.cmd_2048))
    app.add_handler(CommandHandler("tap", arcade.cmd_tap))
    app.add_handler(CommandHandler("ttt", arcade.cmd_ttt))
    app.add_handler(CommandHandler("tictactoe", arcade.cmd_ttt))
    # Callbacks, group welcome & full multimodal handlers
    app.add_handler(InlineQueryHandler(inline_games.handle_inline_query))
    app.add_handler(CallbackQueryHandler(inline_games.handle_callback, pattern=r"^inl:"))
    app.add_handler(CallbackQueryHandler(arcade.handle_callback, pattern=r"^arc:"))
    app.add_handler(CallbackQueryHandler(handlers.handle_callback))
    app.add_handler(ChatMemberHandler(handlers.handle_bot_added, ChatMemberHandler.MY_CHAT_MEMBER))
    app.add_handler(MessageHandler(filters.StatusUpdate.WEB_APP_DATA, arcade.handle_web_app_data))
    app.add_handler(MessageHandler(filters.PHOTO, handlers.handle_photo))
    app.add_handler(MessageHandler(filters.VIDEO | filters.VIDEO_NOTE | filters.ANIMATION, handlers.handle_video))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, handlers.handle_voice))
    app.add_handler(MessageHandler(filters.Sticker.ALL, handlers.handle_sticker))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handlers.handle_message))
    app.add_error_handler(_global_error_handler)

    # Ensure a MainThread event loop exists (Python 3.14+/3.15 compatibility for PTB)
    try:
        asyncio.get_event_loop()
    except RuntimeError:
        asyncio.set_event_loop(asyncio.new_event_loop())

    if settings.bot_mode == "webhook":
        if not settings.webhook_url:
            raise ValueError("WEBHOOK_URL is required when BOT_MODE=webhook")
        app.run_webhook(
            listen="0.0.0.0",
            port=settings.webhook_port,
            webhook_url=settings.webhook_url,
            drop_pending_updates=True,
        )
    else:
        app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
