"""
Fibonacci retracement algorithm, tested with made-up prices (no network).
The algorithm lives in backend/features/algorithms/algorithms/fibonacci.py.

Rules under test, in order:
  the pattern  the latest swing up of at least min_gain_pct (ZigZag-style), one clean move
               (max_rally_dip), no close through the invalidation level since the peak,
               at least min_retrace given back, and a pullback no longer than the rally.
               Anything else is left out (not eligible).
  the scale    levels on a log scale by default (straight-line as a setting).
  the stage    where the price is against the level's ATR zone: breached, bouncing (the touch
               bar reached the zone and a later close cleared its high), testing,
               approaching, above.
  the signal   YES = bouncing, with at least min_confluence kinds of support at the level.
  the rating   1-5, each stock on its own result, top rule first:
                 5 strong   YES + enough support + clean rally + still near the level
                            + a quiet pullback + the long-term average rising
                 4 good     YES
                 3 building bouncing without enough support, or testing with support
                 2 watch    testing without support, or approaching
                 1 weak     above and drifting, or breached
"""
from datetime import date, timedelta

import pytest

from backend.features.algorithms.algorithms import Bar, PriceSeries
from backend.features.algorithms.algorithms import fibonacci as fib
from backend.features.algorithms.algorithms.fibonacci import (
    EXCLUDED, RATINGS, REASONS, STAGES, FibResult, confluence, invalidation_ratio, is_strong,
    pivots, quiet_pullback, rate, touch_bar)
from fakes import site_settings

# The rally rules and scale the step tests below are written for (the site's own values are
# in config.py; the check() tests use those, through Settings()).
GAIN_PCT, FALL_PCT, LOG = 100.0, 20.0, True


def Settings(**changes):
    return site_settings("fibonacci", fib.Settings, **changes)


def Report(**changes):
    return site_settings("fibonacci", fib.Report, **changes)


def check(symbol, bars, settings=None):
    return fib.check(symbol, bars, settings or Settings())


def check_watchlist(bars_by_symbol):
    return fib.check_watchlist(bars_by_symbol, Settings())


def report(results, options):
    return fib.report(results, options)


def find_rally(bars, min_gain_pct=GAIN_PCT, fall_pct=FALL_PCT):
    return fib.find_rally(bars, min_gain_pct, fall_pct)


def swing_low(bars, start, peak, min_gain_pct=GAIN_PCT, fall_pct=FALL_PCT):
    return fib.swing_low(bars.high.tolist(), bars.low.tolist(), start, peak, min_gain_pct, fall_pct)


def fib_level(high, low, ratio, log=LOG):
    return fib.fib_level(high, low, ratio, log)


def retracement(high, low, price, log=LOG):
    return fib.retracement(high, low, price, log)


def rally_dip(bars, rally, log=LOG):
    return fib.rally_dip(bars, rally, log)


START = date(2025, 1, 2)


def bars_from(closes, spread=1.0, volume=1e6, pullback_volume=None):
    """Daily bars from a list of closes; high/low sit `spread` around the close. Volume is
    `volume` a day, or pullback_volume after the peak (the last highest close)."""
    peak = max(range(len(closes)), key=lambda i: (closes[i], i)) if closes else 0
    return PriceSeries.of(Bar(START + timedelta(days=i), c, c + spread, c - spread, c,
                              pullback_volume if pullback_volume is not None and i > peak else volume)
                          for i, c in enumerate(closes))


def line(a, b, n):
    """n values from a toward b (b excluded)."""
    return [a + (b - a) * i / n for i in range(n)]


# A +100% rally (lows 99 -> highs 201 with the 1-point spread); log 61.8% level ~ 129.75.
RALLY = line(100, 200, 100) + [200]
APPROACH = RALLY + line(200, 140, 40) + [139, 138, 137, 136, 135]        # above the zone, closing in
TESTING = RALLY + line(200, 133, 40) + [132, 131.5, 131, 130.7, 130.5]   # in the zone, still falling
BOUNCE = RALLY + line(200, 131, 40) + [130.5, 130, 130.5, 131.5, 132.5]  # touched it, closed above that day's high
BREACHED = RALLY + line(200, 124, 40) + [123.5, 123, 122.5, 122, 121.5]  # below the zone, above 78.6%
ABOVE = RALLY + line(200, 140, 40) + [140, 140.5, 141, 141.5, 142]       # above the zone, rising
NO_RSI = Settings(rsi_max=1)            # turns off the RSI washout, to test the other supports alone


# ---------------------------------------------------------------- step 1: the latest rally
def test_rally_is_the_low_up_to_the_high_not_exceeded_since():
    rally = find_rally(bars_from(line(150, 100, 20) + RALLY + line(200, 150, 30), spread=0))
    assert (rally.low, rally.high) == (100, 200) and rally.gain_pct == pytest.approx(100)
    assert (rally.low_index, rally.high_index) == (20, 121)     # of equal highs (200, 200), the latest
    assert find_rally(bars_from([])) is None


def test_the_latest_big_rally_wins_over_an_older_higher_peak():
    # 50 -> 300, a crash to 100, then a new rally to 250: the rally being retraced is 100 -> 250.
    closes = line(50, 300, 150) + [300] + line(300, 100, 100) + line(100, 250, 150) + [250] + line(250, 170, 40)
    rally = find_rally(bars_from(closes, spread=0))
    assert (rally.low, rally.high) == (100, 250) and rally.high_index == 402


def test_a_small_bounce_after_the_peak_is_not_the_rally():
    # 100 -> 200, down to 140, a bounce to 170: still measured on 100 -> 200.
    closes = RALLY + line(200, 140, 30) + line(140, 170, 15)
    rally = find_rally(bars_from(closes, spread=0))
    assert (rally.low, rally.high) == (100, 200)


def test_a_long_climb_is_measured_from_its_last_real_low_not_the_window_start():
    # Up from 10 to 150, a 40% fall to 90, then on to 250 (an all-time high): the rally is
    # 90 -> 250, as a chart reader would draw it, not 10 -> 250 from the window's first day.
    closes = line(10, 150, 200) + line(150, 90, 40) + line(90, 250, 150) + [250]
    rally = find_rally(bars_from(closes, spread=0))
    assert (rally.low, rally.high) == (90, 250) and rally.low_index == 240


def test_the_rally_start_changes_the_answer():
    # The same climb, then down to ~134: 46% off the high. From the window start (10) that's
    # under a fifth of the rally on a log scale; from the real low (90) it's at the 61.8% level.
    closes = line(10, 150, 200) + line(150, 90, 40) + line(90, 250, 150) + [250] + line(250, 134, 40) + [133.5, 133, 132.5, 133, 134]
    r = check("NVDX", bars_from(closes))
    assert r.swing_low == 89 and r.eligible and r.stage in ("bouncing", "testing")
    assert r.retrace == pytest.approx(0.6, abs=0.05)
    old_way = check("NVDX", bars_from(closes), Settings(swing_fall_pct=100))        # no low ever qualifies
    assert old_way.swing_low == 9 and old_way.reasons == ["shallow_pullback"]


def test_swing_low_rules():
    climb = bars_from(line(10, 150, 200) + line(150, 90, 40) + line(90, 250, 150) + [250], spread=0)
    peak = len(climb) - 1
    assert swing_low(climb, 0, peak) == 240                              # after a 40% fall
    assert swing_low(climb, 0, peak, fall_pct=50) == 0                   # 40% isn't enough: window low
    assert swing_low(climb, 0, peak, min_gain_pct=200) == 0              # 90 -> 250 is only +178%
    assert swing_low(climb, 241, peak) == 241                            # can't look back past start
    # A 10% dip inside the climb is not where the rally starts.
    dip = bars_from(line(50, 120, 100) + line(120, 108, 10) + line(108, 250, 100) + [250], spread=0)
    assert swing_low(dip, 0, len(dip) - 1) == 0
    # A real fall whose low is too close to the peak is skipped for an earlier, deeper one.
    two = bars_from(line(100, 60, 30) + line(60, 200, 80) + line(200, 150, 20) + line(150, 230, 40) + [230], spread=0)
    assert swing_low(two, 0, len(two) - 1) == 30                         # 150 -> 230 is only +53%


def test_when_no_rally_is_big_enough_the_biggest_is_returned():
    rally = find_rally(bars_from(line(100, 130, 60) + [130] + line(130, 120, 20), spread=0))
    assert rally.gain_pct == pytest.approx(30)
    assert find_rally(bars_from(line(200, 100, 60), spread=0)) is None          # only ever fell
    assert find_rally(bars_from([100] * 60, spread=0)) is None                  # never moved


def test_uses_highs_and_lows_not_closes():
    rally = find_rally(bars_from(line(100, 200, 60) + [200] * 5, spread=2))
    assert (rally.low, rally.high) == (98, 202)


def test_small_rally_is_left_out():
    r = check("MEH", bars_from(line(100, 120, 60) + [120] + line(120, 112, 20)))
    assert not r.eligible and r.reasons == ["small_rise"] and r.level is None
    assert r.gain_pct == pytest.approx((121 - 99) / 99 * 100, abs=0.01)
    assert check("DROP", bars_from([300] + line(300, 100, 60))).reasons == ["small_rise"]
    r = check("FALL", bars_from(line(300, 100, 60)))                            # never rose at all
    assert r.reasons == ["small_rise"] and r.gain_pct is None
    assert check("FLAT", bars_from([100] * 120)).reasons == ["small_rise"]


def test_min_gain_is_a_setting():
    closes = line(100, 130, 60) + [130] + line(130, 112, 20) + [111.8, 111.6, 111.5, 111.4, 111.3]
    assert check("MID", bars_from(closes)).reasons == ["small_rise"]
    assert check("MID", bars_from(closes), Settings(min_gain_pct=25)).eligible


# ---------------------------------------------------------------- the scale
def test_levels_are_on_a_log_scale_by_default():
    assert fib_level(100, 10, 0.618) == pytest.approx(100 * 10 ** -0.618)       # $24.10
    assert fib_level(100, 10, 0.618, log=False) == pytest.approx(44.38)         # straight-line
    assert fib_level(100, 10, 0.5) == pytest.approx(10 ** 1.5)                  # halfway, in %
    assert retracement(100, 10, 100) == 0 and retracement(100, 10, 10) == pytest.approx(1)
    assert retracement(100, 10, 44.38, log=False) == pytest.approx(0.618)


def test_the_scale_changes_the_answer():
    # At 130.5 the stock is at the log level (129.75) but well below the straight-line one (137.96).
    assert check("T", bars_from(TESTING)).stage == "testing"
    lin = check("T", bars_from(TESTING), Settings(log_scale=False))
    assert lin.scale == "linear" and lin.stage == "breached" and lin.level == pytest.approx(201 - 102 * 0.618)


# ---------------------------------------------------------------- step 2: one clean move
CHOPPY = line(100, 180, 40) + line(180, 120, 30) + line(120, 200, 40) + [200] + APPROACH[101:]


def test_rally_that_gave_back_most_of_its_gains_is_left_out():
    bars = bars_from(CHOPPY, spread=0)
    rally = find_rally(bars)
    assert rally_dip(bars, rally, log=False) == pytest.approx(0.6)              # 180 -> 120 of 100
    assert rally_dip(bars, rally) == pytest.approx(0.585, abs=1e-3)             # log(1.5) / log(2)
    r = check("CHOP", bars)
    assert not r.eligible and r.reasons == ["choppy_rally"]


def test_max_rally_dip_is_a_setting():
    assert check("CHOP", bars_from(CHOPPY), Settings(max_rally_dip=0.7)).eligible
    assert check("CHOP", bars_from(CHOPPY), Settings(max_rally_dip=None)).eligible
    assert rally_dip(bars_from(RALLY, 0), find_rally(bars_from(RALLY, 0))) == 0  # straight up


# ---------------------------------------------------------------- step 3: still intact
def test_close_through_the_deeper_level_breaks_the_pattern():
    r = check("BROKE", bars_from(RALLY + line(200, 112, 40) + line(112, 135, 20)))
    assert not r.eligible and r.reasons == ["broke_down"]                       # 112 < 78.6% (115.3)
    assert r.invalidation == pytest.approx(fib_level(201, 99, 0.786), abs=1e-3)
    assert r.pullback_low == pytest.approx(112)


def test_a_crash_below_the_rally_start_is_broken_not_a_new_rally():
    closes = line(150, 300, 50) + [300] + line(300, 100, 50) + line(100, 160, 30)
    assert check("CRASH", bars_from(closes)).reasons == ["broke_down"]


@pytest.mark.parametrize("ratio,expected", [(0.382, 0.5), (0.5, 0.618), (0.618, 0.786), (0.786, 1.0), (1.0, 1.0)])
def test_the_stop_is_the_next_fibonacci_level(ratio, expected):
    assert invalidation_ratio(ratio) == expected


# ---------------------------------------------------------------- steps 4-5: a real, recent pullback
def test_barely_off_the_high_is_left_out():
    r = check("NEAR_HIGH", bars_from(RALLY + line(200, 185, 30) + [185] * 5))
    assert not r.eligible and r.reasons == ["shallow_pullback"] and r.level is None
    assert check("NEAR_HIGH", bars_from(RALLY + line(200, 185, 30) + [185] * 5),
                 Settings(min_retrace=None)).eligible


def test_part_of_a_bigger_rally_is_measured_against_the_whole_rally():
    # 50 -> 200, a dip to 150 is only a fifth of it on a log scale: barely retraced.
    r = check("WHOLE", bars_from(line(50, 200, 300) + [200] + line(200, 150, 40) + [150] * 5))
    assert (r.swing_low, r.swing_high) == (49, 201) and r.reasons == ["shallow_pullback"]


def test_still_at_the_peak_is_above_and_moving_away():
    r = check("LIVE", bars_from(RALLY), Settings(min_retrace=None))
    assert r.eligible and r.pullback_low is None and r.pullback_days == 0
    assert r.stage == "above" and r.reasons == ["moving_away"]


def test_pullback_longer_than_the_rally_is_stale():
    closes = RALLY + line(200, 140, 150)                                # 150 days down after 100 up
    r = check("SLOW", bars_from(closes))
    assert not r.eligible and r.reasons == ["stale_pullback"]
    assert (r.rally_days, r.pullback_days) == (101, 149)
    assert check("SLOW", bars_from(closes), Settings(max_time_ratio=2)).eligible
    assert check("SLOW", bars_from(closes), Settings(max_time_ratio=None)).eligible


# ---------------------------------------------------------------- the stage (ATR zone)
@pytest.mark.parametrize("closes,stage,reasons", [
    (BOUNCE, "bouncing", []),
    (TESTING, "testing", ["no_bounce_yet"]),
    (APPROACH, "approaching", ["not_there_yet"]),
    (ABOVE, "above", ["moving_away"]),
    (BREACHED, "breached", ["breached"]),
])
def test_stages(closes, stage, reasons):
    r = check("X", bars_from(closes))
    assert r.eligible and r.stage == stage and r.reasons == reasons
    assert r.zone_low == pytest.approx(r.level - r.atr, abs=1e-3)        # one ATR either side
    assert r.zone_high == pytest.approx(r.level + r.atr, abs=1e-3)
    assert r.distance_atr == pytest.approx((r.price - r.level) / r.atr, abs=0.01)


def test_bounce_is_yes_with_its_numbers():
    r = check("UPCO", bars_from(BOUNCE))
    assert r.signal == "YES" and r.is_yes and r.confluence == ["rsi_washout"]
    assert r.level == pytest.approx(fib_level(201, 99, 0.618), abs=1e-3)
    assert r.retrace == pytest.approx(retracement(201, 99, 132.5), abs=1e-3)
    assert r.distance_pct == pytest.approx(abs(132.5 - r.level) / r.level * 100, abs=1e-3)
    assert r.rally_dip == 0.028 and r.gain_pct == pytest.approx(103.03)
    d = r.to_dict()
    assert d["reason_text"] == [] and d["confluence"] == ["rsi_washout"]


# ---------------------------------------------------------------- the bounce trigger
def test_the_touch_bar_is_the_lowest_low_of_the_last_touch_days():
    bars = bars_from([10, 8, 9, 8, 11, 12])
    assert touch_bar(bars, 5) == 3                                # equal lows: the latest
    assert touch_bar(bars, 2) == 4 and touch_bar(bars, 99) == 3


@pytest.mark.parametrize("tail,stage", [
    ([130.5, 130, 130.5, 131.5, 132.5], "bouncing"),   # closed above the touch day's high (131)
    ([130, 130.4, 130.6, 130.8, 130.9], "testing"),    # closes rising, but not above 131: no trigger
    ([131, 130.8, 130.9, 131, 130], "testing"),        # the touch is today: never a bounce yet
    ([131, 131, 131, 130, 133], "bouncing"),           # one sharp reversal day
])
def test_a_bounce_is_a_close_above_the_touch_bars_high(tail, stage):
    r = check("X", bars_from(RALLY + line(200, 131, 40) + tail))
    assert r.stage == stage and r.touch_high == min(tail) + 1


def test_no_touch_no_touch_high():
    r = check("X", bars_from(ABOVE))
    assert r.stage == "above" and r.touch_high is None


# ---------------------------------------------------------------- the 5-star confirmations
@pytest.mark.parametrize("pullback_volume,quiet", [(5e5, True), (8e5, True), (8.1e5, False), (2e6, False)])
def test_a_quiet_pullback_trades_lighter_than_the_rally(pullback_volume, quiet):
    bars = bars_from(BOUNCE, pullback_volume=pullback_volume)
    assert quiet_pullback(bars, fib.find_rally(bars, GAIN_PCT, FALL_PCT), 0.8) is quiet
    assert check("X", bars).quiet_pullback is quiet


def test_unknown_volume_is_no_quiet_pullback():
    bars = bars_from(BOUNCE, volume=None)
    assert quiet_pullback(bars, fib.find_rally(bars, GAIN_PCT, FALL_PCT), 0.8) is None
    since_peak_unknown = bars_from(BOUNCE)[:len(RALLY)].then(bars_from(BOUNCE, volume=None)[len(RALLY):])
    assert check("X", since_peak_unknown).quiet_pullback is None


def test_the_long_term_trend_is_the_average_against_rating_trend_days_ago():
    climb = [100.0] * 150 + BOUNCE                                   # the 200-day average rising
    assert check("X", bars_from(climb)).trend_rising
    assert not check("X", bars_from(climb), Settings(rating_trend_days=len(climb))).trend_rising   # can't tell
    assert not check("X", bars_from(BOUNCE)).trend_rising             # too short for a 200-day average


def test_a_strong_yes_on_real_bars_is_a_5():
    r = check("X", bars_from([100.0] * 150 + BOUNCE, pullback_volume=5e5),
              Settings(rating_min_support=1))
    assert r.is_yes and r.quiet_pullback and r.trend_rising and r.rating == 5


def test_zone_width_is_a_setting():
    assert check("T", bars_from(APPROACH), Settings(tolerance_atr=3)).stage == "testing"


def test_ratio_is_a_setting():
    closes = RALLY + line(200, 145, 40) + [144.5, 144, 144.5, 145, 146]       # near the 50% level
    assert check("HALF", bars_from(closes)).stage == "above"
    r = check("HALF", bars_from(closes), Settings(ratio=0.5))
    assert r.stage == "bouncing" and r.level == pytest.approx((99 * 201) ** 0.5, abs=1e-3)


# ---------------------------------------------------------------- confluence
def test_no_support_means_no_yes():
    r = check("LONE", bars_from(BOUNCE), NO_RSI)
    assert r.stage == "bouncing" and r.confluence == [] and r.reasons == ["no_confluence"]
    assert check("LONE", bars_from(BOUNCE), Settings(rsi_max=1, min_confluence=0)).is_yes
    assert check("TWO", bars_from(BOUNCE), Settings(min_confluence=2)).reasons == ["no_confluence"]


def test_an_old_high_at_the_level_is_support():
    # A swing high at 132 inside the rally sits right on the level.
    closes = line(100, 132, 40) + line(132, 124, 10) + line(124, 200, 60) + [200] + BOUNCE[101:]
    r = check("OLD", bars_from(closes), NO_RSI)
    assert r.confluence == ["prior_high"] and r.is_yes


def test_a_smaller_swings_level_at_the_level_is_a_cluster():
    # A swing low at 116 inside the rally: its 78.6% level (130.3) lands on the main 61.8% one.
    closes = line(100, 121, 30) + line(121, 116, 8) + line(116, 200, 80) + [200] + BOUNCE[101:]
    r = check("CLUS", bars_from(closes), NO_RSI)
    assert r.confluence == ["fib_cluster"] and r.is_yes
    assert check("CLUS", bars_from(closes), Settings(rsi_max=1, cluster_swings=0)).confluence == []


def test_the_moving_average_at_the_level_is_support():
    closes = RALLY + line(200, 131, 30) + [131, 130.5] * 12 + [131, 131.5, 132.5]   # sat on it a month
    assert check("AVG", bars_from(closes), NO_RSI).confluence == []          # too short for 200 days
    assert check("AVG", bars_from(closes), Settings(rsi_max=1, sma_days=20)).confluence == ["sma"]


def test_rsi_washout_is_support():
    bars = bars_from(BOUNCE)
    rally = find_rally(bars)
    assert confluence(bars, None, rally, 130, 5, Settings()) == ["rsi_washout"]
    assert confluence(bars, None, rally, 130, 5, NO_RSI) == []


def test_pivots_are_the_extremes_of_their_neighbours():
    bars = bars_from([1, 3, 2, 5, 4, 4, 6, 0.5, 2], spread=0)
    assert pivots(bars, 0, len(bars), 1, "high") == [1, 3, 6]
    assert pivots(bars, 0, len(bars), 1, "low") == [2, 4, 5, 7]
    assert pivots(bars, 2, 5, 1, "high") == [3]                       # only inside [start, end)
    assert pivots(bars, 0, len(bars), 9, "high") == []                # not enough bars either side


# ---------------------------------------------------------------- data, watchlist, report
@pytest.mark.parametrize("bad", [dict(touch_days=0), dict(trend_days=1)])
def test_settings_that_cant_work_are_refused(bad):
    with pytest.raises(ValueError, match="touch_days must be at least 1 and trend_days at least 2"):
        Settings(**bad)


def test_missing_data():
    assert check("NONE", []).reasons == ["not_enough_data"]
    assert check("SHORT", bars_from([100 + i for i in range(30)])).reasons == ["not_enough_data"]
    # The ATR needs atr_days + 1 bars even if min_days asks for fewer.
    assert check("TINY", bars_from(RALLY[:10]), Settings(min_days=5, atr_days=14)).reasons == ["not_enough_data"]


def test_watchlist_checks_every_stock_in_order():
    out = check_watchlist({"DROP": bars_from([300] + line(300, 100, 60)), "FAR": bars_from(ABOVE),
                           "YES": bars_from(BOUNCE)})
    assert [r.symbol for r in out] == ["DROP", "FAR", "YES"]          # ordering is report()'s job


# ---------------------------------------------------------------- the page's list
def test_ties_go_to_the_stock_closest_to_the_level():
    """Fibonacci's tiebreak in the shared list (rated.py): the same rating, closest in ATRs first."""
    results = [FibResult(s, eligible=True, rating=4, distance_atr=atr)
               for s, atr in [("FAR", 2.0), ("NEAR", -0.3), ("MID", 1.0)]]
    assert [r["symbol"] for r in report(results, Report())["top"]] == ["NEAR", "MID", "FAR"]


def test_one_stock_that_doesnt_fit_is_counted_like_any_other():
    # A one-stock run is a tab like any fund: a stock that doesn't fit is left out, by reason.
    [alone] = check_watchlist({"MEH": bars_from(line(100, 120, 60) + [120] + line(120, 112, 20))})
    out = report([alone], Report())
    assert out["top"] == [] and out["counts"]["left_out"] == out["counts"]["small_rise"] == 1


def test_report_is_one_ranked_list_with_counts():
    results = check_watchlist({"B": bars_from(BOUNCE), "T": bars_from(TESTING), "A": bars_from(ABOVE),
                               "S": bars_from(RALLY + line(200, 140, 150)), "D": bars_from([300] + line(300, 100, 60))})
    out = report(results, Report())
    assert set(out) == {"counts", "stages", "ratings", "top"}                  # one list, nothing else
    assert [(r["symbol"], r["rating"]) for r in out["top"]] == [("B", 4), ("T", 3), ("A", 1)]
    c = out["counts"]
    assert (c["checked"], c["measured"], c["shown"], c["yes"], c["left_out"]) == (5, 3, 3, 1, 2)
    assert c["stale_pullback"] == c["small_rise"] == 1
    assert out["stages"] == {"bouncing": 1, "testing": 1, "approaching": 0, "above": 1, "breached": 0}
    assert [r["symbol"] for r in report(results, Report(max_shown=1))["top"]] == ["B", "T"]   # 3+ stay


def test_every_reason_has_text():
    assert set(EXCLUDED) <= set(REASONS)
    assert {r for r in STAGES.values() if r} | {"no_confluence"} <= set(REASONS)


# ---------------------------------------------------------------- step 10: the 1-5 rating
def result(**kw):
    """A stock that fits the pattern; a strong YES unless told otherwise."""
    base = dict(symbol="X", eligible=True, stage="bouncing", confluence=["sma", "prior_high"],
                rally_dip=0.1, distance_atr=0.5, quiet_pullback=True, trend_rising=True)
    return FibResult(**{**base, **kw})


def test_a_yes_with_everything_going_for_it_is_5():
    assert rate(result(), Settings()) == 5
    assert rate(result(distance_atr=-1.5), Settings()) == 5          # just under the level counts too


@pytest.mark.parametrize("missing", [
    dict(confluence=["sma"]),                     # only one kind of support
    dict(rally_dip=0.3),                          # a rally with a deep dip in it
    dict(distance_atr=2.0),                       # already run well away from the level
    dict(quiet_pullback=False),                   # heavy selling into the level
    dict(quiet_pullback=None),                    # volume unknown: never promote on missing data
    dict(trend_rising=False),                     # the long-term average isn't rising
])
def test_a_yes_missing_one_strong_mark_is_4(missing):
    assert rate(result(**missing), Settings()) == 4


@pytest.mark.parametrize("stage,confluence,expected", [
    ("bouncing", [], 3),                          # bounced, not enough support for a YES
    ("bouncing", ["sma"], 3),                     # (min_confluence 2 here)
    ("testing", ["rsi_washout"], 3),              # at the level, with support
    ("testing", [], 2),                           # at the level, nothing behind it
    ("approaching", ["sma"], 2),                  # not there yet, support or not
    ("approaching", [], 2),
    ("above", ["sma"], 1),                        # drifting away
    ("breached", ["sma", "prior_high"], 1),       # fell through
])
def test_no_signals_by_stage(stage, confluence, expected):
    assert rate(result(stage=stage, confluence=confluence), Settings(min_confluence=2)) == expected


def test_the_strong_marks_are_settings():
    loose = Settings(rating_min_support=1, rating_max_dip=0.5, rating_max_atr=3)
    weak_yes = result(confluence=["sma"], rally_dip=0.4, distance_atr=2.5)
    assert rate(weak_yes, Settings()) == 4 and rate(weak_yes, loose) == 5
    assert is_strong(result(), Settings()) and not is_strong(weak_yes, Settings())


def test_every_rating_has_a_name_and_meaning():
    assert sorted(RATINGS) == [1, 2, 3, 4, 5]
    assert all(name and meaning for name, meaning in RATINGS.values())


def test_check_rates_every_stock_that_fits():
    r = check("UPCO", bars_from(BOUNCE))                         # a YES with one kind of support
    assert (r.rating, r.rating_label) == (4, "Good")
    assert r.to_dict()["rating_label"] == "Good" == RATINGS[4][0]
    assert check("T", bars_from(TESTING)).rating == 3            # at the level, RSI washed out
    assert check("A", bars_from(ABOVE)).rating == 1
    left_out = check("NONE", [])                                 # left out: no rating at all
    assert left_out.rating is None and left_out.rating_label is None


def test_ratings_are_absolute_not_relative():
    """The same stock gets the same rating alone or among others."""
    alone = check("UPCO", bars_from(BOUNCE)).rating
    crowd = [check(s, bars_from(c)) for s, c in [("UPCO", BOUNCE), ("T", TESTING), ("A", ABOVE)]]
    assert next(r for r in crowd if r.symbol == "UPCO").rating == alone


def test_report_counts_ratings():
    results = [check(s, bars_from(c)) for s, c in [("B", BOUNCE), ("T", TESTING), ("A", ABOVE)]]
    assert report(results, Report())["ratings"] == {"5": 0, "4": 1, "3": 1, "2": 0, "1": 1}
