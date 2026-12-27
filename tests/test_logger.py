import asyncio

from core.logger import BotLogger


def test_bot_logger_disabled_when_zero():
    lg = BotLogger(0)
    assert not lg.enabled
    assert asyncio.run(lg.send_raw(None, "hello")) is False


def test_bot_logger_sends_html_payload():
    sent = {}

    class DummyBot:
        async def send_message(self, chat_id, text, parse_mode, disable_web_page_preview):
            sent["chat_id"] = chat_id
            sent["text"] = text
            sent["parse_mode"] = parse_mode

    lg = BotLogger(-1001234567890)
    assert lg.enabled
    ok = asyncio.run(lg.log_new_user(DummyBot(), 42, "Rahul", "rahul_dev"))
    assert ok is True
    assert sent["chat_id"] == -1001234567890
    assert "42" in sent["text"]
    assert "@rahul_dev" in sent["text"]
