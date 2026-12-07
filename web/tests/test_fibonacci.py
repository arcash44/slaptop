"""
Fibonacci golden-ratio algorithm, tested with made-up prices (no network).
The algorithm lives in backend/features/algorithms/algorithms/fibonacci.py.

Rules under test, in order:
  the pattern  absolute low -> absolute high (low first), at least min_gain_pct, one clean
               move (max_rally_dip), no close through the invalidation level since the
               peak, and at least min_retrace of the rally given back. Anything else is
               left out (not eligible).
  the signal   YES = above the retracement level, within tolerance, moving toward it.
"""
from datetime import date, timedelta

import pytest

from backend.features.algorithms.algorithms import Bar, clean_bars
from backend.features.algorithms.algorithms.fibonacci import (
    EXCLUDED, REASONS, Settings, check, check_watchlist, fib_level, find_rally,
    invalidation_ratio, rally_dip, slope)

START = date(2025, 1, 2)


def bars_from(closes, spread=0.0):
    """Daily bars from a list of closes; high/low sit `spread` around the close."""
    return [Bar(START + timedelta(days=i), c, c + spread, c - spread, c) for i, c in enumerate(closes)]


def line(a, b, n):
    """n values from a toward b (b excluded)."""
    return [a + (b - a) * i / n for i in range(n)]


RALLY = line(100, 200, 100) + [200]          # +100% rally; 61.8% level = 138.2; 78.6% level = 121.4
PULLBACK = line(200, 141, 40) + [141, 140.5, 140, 139.6, 139.3]


# ---------------------------------------------------------------- step 1: the rally
def test_rally_is_the_absolute_low_up_to_the_absolute_high():
    rally = find_rally(bars_from(line(150, 100, 20) + RALLY + line(200, 150, 30)))
    assert (rally.low, rally.high) == (100, 200) and rally.gain_pct == pytest.approx(100)
    assert (rally.low_index, rally.high_index) == (20, 120)
    assert fib_level(rally, 0.618) == pytest.approx(138.2)
    assert fib_level(rally, 0.5) == pytest.approx(150)
    assert find_rally([]) is None


def test_uses_highs_and_lows_not_closes():
    rally = find_rally(bars_from(line(100, 200, 60) + [200] * 5, spread=2))
    assert (rally.low, rally.high) == (98, 202)


def test_low_after_the_high_is_left_out():
    # 150 -> 300 peak, then a crash to 100: the year's low came AFTER its high.
    closes = line(150, 300, 50) + [300] + line(300, 100, 50) + line(100, 160, 30)
    assert find_rally(bars_from(closes)) is None
    r = check("CRASH", bars_from(closes))
    assert not r.eligible and r.reasons == ["low_after_high"] and r.distance_pct is None


def test_drop_only_year_is_left_out():
    closes = [300] + line(300, 100, 60) + line(100, 180, 30) + [180] * 2
    assert check("DROP", bars_from(closes)).reasons == ["low_after_high"]


# ---------------------------------------------------------------- step 2: big enough
def test_small_rally_is_left_out():
    closes = line(100, 120, 60) + [120] + line(120, 112, 20)          # +20% < 100%
    r = check("MEH", bars_from(closes))
    assert not r.eligible and r.reasons == ["small_rise"] and r.gain_pct == pytest.approx(20)
    assert r.level is None                                             # no retracement looked for


def test_min_gain_is_a_setting():
    closes = line(100, 130, 60) + [130] + line(130, 112, 20) + [111.8, 111.6, 111.5, 111.4, 111.3]
    assert check("MID", bars_from(closes)).reasons == ["small_rise"]                    # 30% < 100%
    assert check("MID", bars_from(closes), Settings(min_gain_pct=25)).eligible
    assert check("BIG", bars_from(RALLY + PULLBACK)).gain_pct == 100                     # exactly 100%: in


def test_flat_stock_is_a_small_rise_not_a_fall():
    assert check("FLAT", bars_from([100] * 120)).reasons == ["small_rise"]
    assert check("SAG", bars_from(line(100, 95, 120))).reasons == ["small_rise"]


# ---------------------------------------------------------------- step 3: one clean move
CHOPPY = line(100, 180, 40) + line(180, 120, 30) + line(120, 200, 40) + [200] + PULLBACK


def test_rally_that_gave_back_most_of_its_gains_is_left_out():
    bars = bars_from(CHOPPY)
    assert rally_dip(bars, find_rally(bars)) == pytest.approx(0.6)     # 180 -> 120 of a 100 rally
    r = check("CHOP", bars)
    assert not r.eligible and r.reasons == ["choppy_rally"] and r.rally_dip == pytest.approx(0.6)


def test_max_rally_dip_is_a_setting():
    assert check("CHOP", bars_from(CHOPPY), Settings(max_rally_dip=0.7)).eligible
    assert check("CHOP", bars_from(CHOPPY), Settings(max_rally_dip=None)).eligible
    assert rally_dip(bars_from(RALLY), find_rally(bars_from(RALLY))) == 0      # straight up


# ---------------------------------------------------------------- step 4: still intact
BROKE = RALLY + line(200, 115, 40) + line(115, 139, 20) + [139.2, 139, 138.9, 138.8, 138.7]


def test_close_through_the_deeper_level_breaks_the_pattern():
    r = check("BROKE", bars_from(BROKE))                               # 115 < 121.4 (78.6% level)
    assert not r.eligible and r.reasons == ["broke_down"]
    assert r.invalidation == pytest.approx(121.4) and r.pullback_low == pytest.approx(115)


def test_invalidation_level_is_a_setting():
    assert check("BROKE", bars_from(BROKE), Settings(invalidation_ratio=1.0)).eligible


@pytest.mark.parametrize("ratio,setting,expected", [
    (0.618, None, 0.786), (0.5, None, 0.618), (0.786, None, 1.0), (1.0, None, 1.0),
    (0.618, 0.9, 0.9),                                                  # setting past the ratio: used
    (0.618, 0.5, 0.786),                                                # not past it: next level
])
def test_invalidation_ratio(ratio, setting, expected):
    assert invalidation_ratio(ratio, setting) == expected


# ---------------------------------------------------------------- step 5: a serious pullback
def test_barely_off_the_high_is_left_out():
    # A giant rally, but only 15% of it given back: not a retracement worth showing.
    closes = RALLY + line(200, 185, 30) + [185] * 5
    r = check("NEAR_HIGH", bars_from(closes))
    assert not r.eligible and r.reasons == ["shallow_pullback"] and r.retrace == pytest.approx(0.15)
    assert r.level is None


def test_min_retrace_is_a_setting():
    closes = RALLY + line(200, 185, 30) + [184.8, 184.6, 184.4, 184.2, 184]
    assert check("NEAR_HIGH", bars_from(closes), Settings(min_retrace=0.1)).eligible
    assert check("NEAR_HIGH", bars_from(closes), Settings(min_retrace=None)).eligible


def test_part_of_a_bigger_rally_is_measured_against_the_whole_rally():
    # 50 -> 200 over the years, a dip to 150 is only a third of it: the big move is
    # what's measured, so this isn't near its 61.8% level (107.3), it's barely retraced.
    closes = line(50, 200, 300) + [200] + line(200, 150, 40) + [150] * 5
    r = check("WHOLE", bars_from(closes))
    assert (r.swing_low, r.swing_high) == (50, 200) and r.reasons == ["shallow_pullback"]
    assert r.retrace == pytest.approx(1 / 3, abs=1e-3)


# ---------------------------------------------------------------- the signal
def test_clean_rally_pulling_back_to_618_is_yes():
    r = check("UPCO", bars_from(RALLY + PULLBACK))
    assert r.signal == "YES", r.reasons
    assert r.eligible and r.side == "above" and r.trend == "toward" and r.gain_pct == pytest.approx(100)
    assert r.rally_dip == 0 and r.pullback_low == pytest.approx(139.3)
    assert r.retrace == pytest.approx((200 - 139.3) / 100)
    assert r.distance_pct == pytest.approx(abs(139.3 - 138.2) / 138.2 * 100, abs=1e-3)


def test_breached_level_is_no_but_still_listed():
    closes = RALLY + line(200, 132, 40) + [131.5, 131, 130.6, 130.3, 130]            # 5.9% below
    r = check("BRK", bars_from(closes))                                  # above 121.4: intact
    assert r.eligible and r.signal == "NO" and r.breached and "breached" in r.reasons


def test_just_below_the_level_is_wrong_side():
    closes = RALLY + line(200, 138.5, 40) + [138.4, 138.3, 138.1, 138, 137.9]
    r = check("UNDER", bars_from(closes))
    assert r.reasons == ["wrong_side", "moving_away"] and not r.breached   # below and still falling


def test_near_but_moving_away_is_no():
    closes = RALLY + line(200, 139, 40) + [139, 139.3, 139.6, 140, 140.4]            # bouncing up
    r = check("AWAY", bars_from(closes))
    assert r.signal == "NO" and r.reasons == ["moving_away"] and r.trend == "away"


def test_not_close_enough_is_no():
    closes = RALLY + line(200, 160, 40) + [159, 158, 157, 156, 155]
    r = check("FAR", bars_from(closes))
    assert r.signal == "NO" and "not_close_enough" in r.reasons and r.trend == "toward"


def test_still_at_the_peak_is_not_complete():
    assert check("LIVE", bars_from(RALLY)).reasons == ["shallow_pullback"]
    r = check("LIVE", bars_from(RALLY), Settings(min_retrace=None))
    assert r.eligible and r.pullback_low is None and "swing_not_complete" in r.reasons
    assert r.trend == "away" and "moving_away" in r.reasons             # still rising, away from it


def test_missing_data():
    assert check("NONE", []).reasons == ["not_enough_data"]
    assert check("SHORT", bars_from([100 + i for i in range(30)])).reasons == ["not_enough_data"]
    # bad rows are dropped before counting: 45 good + 40 broken = not enough
    good = bars_from(line(100, 150, 45))
    broken = [Bar(START + timedelta(days=200 + i), float("nan"), 0, -1, None) for i in range(40)]
    assert len(clean_bars(good + broken)) == 45
    upside_down = Bar(START, 10, 9, 11, 10)                                    # high below low
    assert clean_bars([None, Bar(None, 1, 1, 1, 1), upside_down]) == []
    assert check("GAPS", good + broken).reasons == ["not_enough_data"]


# ---------------------------------------------------------------- settings + watchlist
def test_ratio_and_tolerance_are_settings():
    closes = RALLY + line(200, 152, 40) + [151.6, 151.2, 150.8, 150.5, 150.3]
    assert check("HALF", bars_from(closes)).signal == "NO"                               # 61.8%: far
    assert check("HALF", bars_from(closes), Settings(ratio=0.5)).signal == "YES"
    assert check("HALF", bars_from(closes), Settings(tolerance_pct=10)).signal == "YES"


def test_trend_uses_regression_not_endpoints():
    assert slope([10, 9, 8, 7, 10]) == pytest.approx(-0.2)   # same first/last, but trending down
    assert slope([1, 2, 3]) == pytest.approx(1)
    assert slope([5]) == 0


def test_watchlist_puts_yes_first_and_left_out_last():
    far = RALLY + line(200, 160, 40) + [159, 158, 157, 156, 155]
    drop = [300] + line(300, 100, 60)
    out = check_watchlist({"DROP": bars_from(drop), "FAR": bars_from(far), "YES": bars_from(RALLY + PULLBACK)})
    assert [r.symbol for r in out] == ["YES", "FAR", "DROP"]
    assert out[0].to_dict()["reason_text"] == []


def test_every_reason_has_text():
    assert set(EXCLUDED) <= set(REASONS)
