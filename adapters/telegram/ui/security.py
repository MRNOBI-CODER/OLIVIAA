"""Callback data encoding & ownership verification (strictly <= 64 bytes)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class CallbackPayload:
    owner_id: int
    action: str
    arg: str = ""


def make_cb(owner_id: int, action: str, arg: str = "") -> str:
    raw = f"u:{owner_id}:{action}" if not arg else f"u:{owner_id}:{action}:{arg}"
    if len(raw.encode("utf-8")) > 64:
        raise ValueError(f"Callback payload exceeds 64 bytes: {raw!r}")
    return raw


def parse_cb(data: str | None) -> CallbackPayload | None:
    if not data or not data.startswith("u:"):
        return None
    parts = data.split(":", 3)
    if len(parts) < 3:
        return None
    try:
        owner_id = int(parts[1])
    except ValueError:
        return None
    action = parts[2]
    arg = parts[3] if len(parts) == 4 else ""
    return CallbackPayload(owner_id=owner_id, action=action, arg=arg)


def is_authorized_cb(payload: CallbackPayload, actor_id: int, allow_admins: set[int] | None = None) -> bool:
    if payload.owner_id == 0:
        return True
    if payload.owner_id == actor_id:
        return True
    if allow_admins and actor_id in allow_admins:
        return True
    return False
