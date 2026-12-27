import random

from modules.game.heist import HEIST_ENTRY_CENTS, HeistManager


def test_heist_cancelled_and_refunded_if_solo():
    mgr = HeistManager()
    ok, _, heist = mgr.start_heist(-1001, 10, "Rohit", now=100.0)
    assert ok and heist is not None
    res = mgr.finalize_heist(-1001)
    assert res is not None
    assert res["status"] == "cancelled"
    assert res["refund_cents"] == HEIST_ENTRY_CENTS == 10_000


def test_heist_team_join_and_payout():
    mgr = HeistManager()
    ok, _, _ = mgr.start_heist(-1002, 10, "Rohit", now=100.0)
    assert ok
    ok2, _, _ = mgr.add_player(-1002, 20, "Aman")
    ok3, _, _ = mgr.add_player(-1002, 30, "Priya")
    assert ok2 and ok3

    # Deterministic RNG that forces success (< 0.65)
    class AlwaysWinRandom(random.Random):
        def random(self) -> float:
            return 0.1

    res = mgr.finalize_heist(-1002, rng=AlwaysWinRandom(42))
    assert res is not None
    assert res["status"] == "success"
    assert len(res["players"]) == 3
    assert res["per_player_cents"] >= 60_000
    assert res["total_loot_cents"] == res["per_player_cents"] * 3
