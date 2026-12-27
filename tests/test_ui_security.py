import pytest

from adapters.telegram.ui.security import is_authorized_cb, make_cb, parse_cb
from adapters.telegram.ui.typography import fmt_cents, title


def test_callback_roundtrip_and_ownership():
    raw = make_cb(12345, "mem", "promise")
    assert len(raw.encode("utf-8")) <= 64
    payload = parse_cb(raw)
    assert payload is not None
    assert payload.owner_id == 12345
    assert payload.action == "mem"
    assert payload.arg == "promise"
    assert is_authorized_cb(payload, 12345) is True
    assert is_authorized_cb(payload, 99999) is False
    assert is_authorized_cb(payload, 99999, allow_admins={99999}) is True


def test_callback_too_long_rejected():
    with pytest.raises(ValueError):
        make_cb(123456789, "a" * 30, "b" * 30)


def test_fmt_cents_and_title():
    assert fmt_cents(50000) == "$500.00"
    assert fmt_cents(125050) == "$1,250.50"
    assert fmt_cents(-15000) == "-$150.00"
    assert title("olivia") == "𝐎ʟɪᴠɪᴀ"
