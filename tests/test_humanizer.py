from core.humanizer import AntiRepetitionBuffer, chunk_reply, strip_ai_slop


def test_strip_ai_slop():
    assert strip_ai_slop("Certainly! As an AI, I can help you.") == ""
    assert strip_ai_slop("Certainly! Arre sab theek hai?") == "Arre sab theek hai?"
    assert strip_ai_slop("How can I assist you today?") == ""


def test_chunk_short_single_bubble():
    out = chunk_reply("haan bhai, sab badiya hai")
    assert len(out) == 1


def test_chunk_long_multi_bubble():
    text = "First thought here.\n\nSecond thought here.\n\nThird thought here."
    out = chunk_reply(text)
    assert out == ["First thought here.", "Second thought here.", "Third thought here."]


def test_anti_repetition():
    buf = AntiRepetitionBuffer(maxlen=5)
    buf.record(101, "Arre yaar kya scene hai aaj?")
    assert buf.is_repetitive(101, "Arre yaar kaisa hai?")
    assert not buf.is_repetitive(101, "Kal ka plan bata na")
