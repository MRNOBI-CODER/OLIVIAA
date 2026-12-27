from modules.game.service import (
    GIVE_TAX_BPS,
    ROB_TAX_BPS,
    calc_kill_reward_cents,
    calc_rob_tax_cents,
)


def test_rob_and_give_tax_integer_half_up():
    assert ROB_TAX_BPS == 980
    assert GIVE_TAX_BPS == 980
    assert calc_rob_tax_cents(0) == 0
    assert calc_rob_tax_cents(10000) == 980     # 9.8% of $100.00 = $9.80
    assert calc_rob_tax_cents(50000) == 4900    # 9.8% of $500.00 = $49.00
    assert calc_rob_tax_cents(100) == 10        # 9.8% of $1.00 = 9.8c -> 10c


def test_kill_streak_rewards_v5():
    # 1st kill: auto random $100-$200
    for _ in range(20):
        r1 = calc_kill_reward_cents(1)
        assert 10000 <= r1 <= 20000
    # Streak 2 -> $200, 3 -> $250, 4 -> $300, 5 -> $350, 6+ capped at $350
    assert calc_kill_reward_cents(2) == 20000
    assert calc_kill_reward_cents(3) == 25000
    assert calc_kill_reward_cents(4) == 30000
    assert calc_kill_reward_cents(5) == 35000
    assert calc_kill_reward_cents(6) == 35000
    assert calc_kill_reward_cents(10) == 35000
