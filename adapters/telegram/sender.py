import asyncio
import logging

from telegram import Message
from telegram.constants import ChatAction
from telegram.error import RetryAfter

from core.humanizer import chunk_reply, compute_typing_delay

logger = logging.getLogger(__name__)


async def send_human_reply(message: Message, text: str, quote: bool = False) -> None:
    chunks = chunk_reply(text)
    for idx, chunk in enumerate(chunks):
        delay = compute_typing_delay(chunk)
        try:
            await message.chat.send_action(ChatAction.TYPING)
        except Exception:
            pass
        await asyncio.sleep(delay)

        for attempt in range(2):
            try:
                await message.reply_text(chunk, do_quote=(quote and idx == 0))
                break
            except RetryAfter as exc:
                wait_for = min(float(exc.retry_after) + 0.5, 10.0)
                logger.warning("Telegram RetryAfter %.1fs", wait_for)
                await asyncio.sleep(wait_for)
            except Exception as exc:
                logger.exception("Failed sending message chunk: %s", exc)
                return
