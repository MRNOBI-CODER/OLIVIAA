import random

from adapters.telegram.reply_gate import GroupReplyGate


def test_reply_gate_priorities():
    gate = GroupReplyGate(bot_username="oliviabot", join_probability=0.0, min_gap_seconds=60)
    assert gate.should_reply(1, 10, "hi", is_reply_to_bot=True) == (True, "reply_to_bot")
    assert gate.should_reply(1, 10, "hey @oliviabot sun") == (True, "mention")
    assert gate.should_reply(1, 10, "olivia kya kar rahi") == (True, "name_call")
    assert gate.should_reply(1, 10, "normal chat message", rng=random.Random(1))[0] is False


def test_reply_gate_active_thread():
    gate = GroupReplyGate(bot_username="oliviabot", join_probability=0.0, active_thread_seconds=90)
    gate.record_bot_reply(chat_id=99, target_user_id=42)
    assert gate.should_reply(99, 42, "sach mein?") == (True, "active_thread")
    assert gate.should_reply(99, 77, "unrelated chat") == (False, "cooldown")
