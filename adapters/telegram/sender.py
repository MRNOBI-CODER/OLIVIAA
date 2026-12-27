import asyncio
import logging

from telegram import Message
from telegram.constants import ChatAction
from telegram.error import RetryAfter

from core.humanizer import chunk_reply

logger = logging.getLogger(__name__)


async def send_human_reply(message: Message, text: str, quote: bool = False) -> None:
    chunks = chunk_reply(text)
    for idx, chunk in enumerate(chunks):
        # First bubble sends immediately (typing was already triggered before AI call);
        # subsequent bubbles get a quick natural texting pause.
        if idx > 0:
            try:
                await message.chat.send_action(ChatAction.TYPING)
            except Exception:
                pass
            await asyncio.sleep(0.22)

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
