"""Group Team Vault Heist mini-game ($100 entry fee, 2-5 players, 60s lobby)."""

from __future__ import annotations

import html
import random
import time
from dataclasses import dataclass, field

HEIST_ENTRY_CENTS = 10_000  # $100
HEIST_LOBBY_SECONDS = 60
HEIST_COOLDOWN_SECONDS = 180
HEIST_MIN_PLAYERS = 2
HEIST_MAX_PLAYERS = 5

SUCCESS_CHANCE_BY_CREW = {
    2: 0.55,
    3: 0.65,
    4: 0.72,
    5: 0.78,
}


def mention_html(user_id: int, name: str) -> str:
    safe = html.escape((name or "Player")[:48])
    return f'<a href="tg://user?id={user_id}">{safe}</a>'


@dataclass
class ActiveHeist:
    chat_id: int
    creator_id: int
    started_at: float
    players: dict[int, str] = field(default_factory=dict)  # user_id -> display_name
    message_id: int | None = None
    finished: bool = False


class HeistManager:
    def __init__(self) -> None:
        self._active: dict[int, ActiveHeist] = {}
        self._cooldowns: dict[int, float] = {}

    def get_active(self, chat_id: int) -> ActiveHeist | None:
        h = self._active.get(chat_id)
        if h and h.finished:
            self._active.pop(chat_id, None)
            return None
        return h

    def cooldown_remaining(self, chat_id: int, now: float | None = None) -> int:
        now = now or time.monotonic()
        until = self._cooldowns.get(chat_id, 0.0)
        rem = int(until - now)
        return max(0, rem)

    def start_heist(self, chat_id: int, creator_id: int, creator_name: str, now: float | None = None) -> tuple[bool, str, ActiveHeist | None]:
        now = now or time.monotonic()
        if self.get_active(chat_id):
            return False, "A heist is already recruiting in this group! Tap Join Heist to jump in.", None
        rem = self.cooldown_remaining(chat_id, now)
        if rem > 0:
            return False, f"Police patrols are still active! Wait {rem}s before starting another heist.", None
        heist = ActiveHeist(
            chat_id=chat_id,
            creator_id=creator_id,
            started_at=now,
            players={creator_id: creator_name or "Leader"},
        )
        self._active[chat_id] = heist
        return True, "Heist lobby opened.", heist

    def add_player(self, chat_id: int, user_id: int, name: str) -> tuple[bool, str, ActiveHeist | None]:
        heist = self.get_active(chat_id)
        if not heist:
            return False, "No active heist lobby in this group right now.", None
        if user_id in heist.players:
            return False, "You are already part of this heist crew!", heist
        if len(heist.players) >= HEIST_MAX_PLAYERS:
            return False, f"This heist crew is already full ({HEIST_MAX_PLAYERS}/{HEIST_MAX_PLAYERS})!", heist
        heist.players[user_id] = name or "Player"
        return True, "Joined the heist crew!", heist

    def finalize_heist(self, chat_id: int, rng: random.Random | None = None) -> dict | None:
        heist = self._active.pop(chat_id, None)
        if not heist or heist.finished:
            return None
        heist.finished = True
        rng = rng or random
        crew_count = len(heist.players)

        if crew_count < HEIST_MIN_PLAYERS:
            return {
                "status": "cancelled",
                "players": dict(heist.players),
                "refund_cents": HEIST_ENTRY_CENTS,
            }

        self._cooldowns[chat_id] = time.monotonic() + HEIST_COOLDOWN_SECONDS
        chance = SUCCESS_CHANCE_BY_CREW.get(crew_count, 0.78)
        succeeded = rng.random() < chance
        if succeeded:
            per_player = rng.randint(60_000, 110_000)  # $600 to $1,100 each
            total_loot = per_player * crew_count
            return {
                "status": "success",
                "players": dict(heist.players),
                "per_player_cents": per_player,
                "total_loot_cents": total_loot,
                "chance_pct": int(chance * 100),
            }
        return {
            "status": "failed",
            "players": dict(heist.players),
            "lost_cents": HEIST_ENTRY_CENTS,
            "chance_pct": int(chance * 100),
        }
