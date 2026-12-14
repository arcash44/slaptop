"""
Minervini Trend Template (backend/features/algorithms/algorithms/trend_template.py), tested with
made-up prices: the eight rules, each 1-5 rating and its boundaries, the stocks left out, and the
RS rating, measured against a fixed reference so a stock's RS never depends on the scan.
"""
from dataclasses import replace
from datetime import date, timedelta

import pytest

from backend.features.algorithms.algorithms import Bar, PriceSeries
from backend.features.algorithms.algorithms import trend_template as tt
from backend.features.algorithms.algorithms.trend_template import BASE_DAYS, RULES, rate, rs_rating, rs_score
from fakes import site_settings

START = date(2023, 1, 1)
DAYS = 400                     # enough for the 200-day average 105 days ago (rising_long)
REFERENCE = sorted(float(n) for n in range(-50, 450, 5))   # 100 made-up reference scores


def Settings(**changes):
    return site_settings("trend_template", tt.Settings, **changes)


def line(a, b, n):
    return [a + (b - a) * i / n for i in range(n)]


def bars_from(closes, spread=1.0, volume=1e6, base_spread=None, base_volume=None):
    """Daily bars on these closes, high/low `spread` either side. The last BASE_DAYS bars (the
    base) can be calmer: base_spread, base_volume."""
    out = []
    for i, c in enumerate(closes):
        in_base = i >= len(closes) - BASE_DAYS
        s = base_spread if in_base and base_spread is not None else spread
        v = base_volume if in_base and base_volume is not None else volume
        out.append(Bar(START + timedelta(days=i), c, c + s, c - s, c, v))
    return PriceSeries.of(out)


CLIMB = line(50, 150, DAYS)                                  # a steady climb: passes all 8 rules
BOUNCE = [100.0] * 200 + line(100, 70, 100) + line(70, 110, 100)     # a dip, then a quick recovery
SLIDE = [100.0] * 200 + line(100, 60, 150) + line(60, 110, 50)       # up off a low, the 200-day still falling
OFF_HIGH = line(50, 60, 200) + line(60, 200, 160) + line(200, 145, 40)   # over the 200-day, under the 150


def leader_bars(**changes):
    """The climb, ending in a tight (smaller ranges), quiet (half the volume) base: a 5."""
    return bars_from(CLIMB, **{"base_spread": 0.2, "base_volume": 5e5, **changes})


def check(bars, rs=99, **settings):
    return tt.check("X", bars, rs, Settings(**settings))


# ---------------------------------------------------------------- the eight rules
def test_a_steady_climb_passes_every_rule():
    r = check(bars_from(CLIMB))
    assert r.eligible and r.passed == list(RULES) and r.failed == [] and r.reasons == []
    assert r.ma50 > r.ma150 > r.ma200 and r.rising_long
    assert r.below_high_pct < 1 and r.above_low_pct > 30 and 0 < r.extended_pct < 10
    assert r.price == CLIMB[-1] and r.price_date == (START + timedelta(days=DAYS - 1)).isoformat()


@pytest.mark.parametrize("closes,failing", [
    (CLIMB[:-30] + line(CLIMB[-30], CLIMB[-30] - 4, 30), "price_above_50"),   # dipped under the 50-day only
    ([100.0] * 200 + line(100, 110, 200), "above_52w_low"),                  # barely off its low
    (OFF_HIGH, "near_52w_high"),                                             # fell 27% off its high
])
def test_failing_a_rule_is_reported(closes, failing):
    r = check(bars_from(closes))
    assert r.eligible and failing in r.failed and r.signal == "NO"
    assert r.reasons == r.failed and [k for k in RULES if k in r.failed] == r.failed   # in RULES order


def test_the_average_rules():
    r = check(bars_from(BOUNCE))                          # above everything, the 150-day still under
    assert r.failed == ["ma150_above_200"]
    assert "ma200_rising" in check(bars_from(SLIDE)).failed
    assert "ma200_rising" in check(bars_from(CLIMB), rising_days=250).failed   # can't tell: not rising


def test_thresholds_are_settings():
    assert "near_52w_high" in check(bars_from(OFF_HIGH), max_below_high_pct=35).passed
    assert "relative_strength" in check(bars_from(CLIMB), rs=60).failed              # RS 60 < 70
    assert "relative_strength" in check(bars_from(CLIMB), rs=60, min_rs=50).passed
    assert "relative_strength" in check(bars_from(CLIMB), rs=None).failed            # unknown RS


# ---------------------------------------------------------------- the 1-5 rating
def test_a_leader_in_a_tight_quiet_base_is_a_5():
    r = check(leader_bars())
    assert (r.rating, r.rating_label, r.signal) == (5, "Leader", "YES")
    assert r.atr_ratio <= 0.8 and r.volume_ratio == pytest.approx(5e5 / 9e5, abs=1e-3)


@pytest.mark.parametrize("bars,rs,why", [
    (bars_from(CLIMB), 99, "a loose, busy base"),
    (leader_bars(base_spread=1.0), 99, "a loose base"),
    (leader_bars(base_volume=1e6), 99, "volume not drying up"),
    (leader_bars(base_volume=None), 99, "volume unknown: never a 5"),
    (leader_bars(), 80, "RS under the leader bar"),
])
def test_all_eight_rules_without_the_leader_extras_is_a_4(bars, rs, why):
    r = check(bars, rs=rs)
    assert (r.rating, r.rating_label, r.signal) == (4, "Stage 2", "YES"), why


def test_unknown_volume_is_never_a_5():
    r = check(leader_bars(base_volume=None, volume=None))
    assert r.volume_ratio is None and r.quiet_volume is None and r.rating == 4


def test_an_extended_stock_caps_at_4():
    rocket = CLIMB[:-25] + line(CLIMB[-25], CLIMB[-25] * 1.6, 25)       # +60% in five weeks
    r = check(leader_bars(), max_extended_pct=0.0)                       # any distance is too far
    assert r.rating == 4
    r = check(bars_from(rocket, base_spread=0.2, base_volume=5e5))
    assert r.extended_pct > 25 and not r.failed and r.rating == 4


@pytest.mark.parametrize("rs,settings", [
    (60, {}),                                                  # missing only the RS
    (None, {}),                                                # RS unknown
    (99, {"max_below_high_pct": 0.1}),                         # missing only the 52-week high
    (99, {"rising_days": 250}),                                # too little history to see it rising
])
def test_seven_of_eight_missing_a_near_miss_rule_is_a_3(rs, settings):
    r = check(leader_bars(), rs=rs, **settings)
    assert len(r.failed) == 1 and r.failed[0] in Settings().near_miss_rules
    assert (r.rating, r.rating_label, r.signal) == (3, "Building", "NO")


def test_seven_of_eight_missing_another_rule_is_not_a_3():
    r = check(bars_from(BOUNCE))
    assert r.failed == ["ma150_above_200"] and r.rating == 2
    assert check(bars_from(BOUNCE), near_miss_rules=("ma150_above_200",)).rating == 3   # the list is a setting


def test_a_young_trend_is_forming_and_disorder_is_weak():
    r = check(bars_from(SLIDE))
    assert r.failed == ["ma150_above_200", "ma200_rising"] and (r.rating, r.rating_label) == (2, "Forming")
    r = check(bars_from(OFF_HIGH))
    assert r.eligible and "price_above_150_200" in r.failed and (r.rating, r.rating_label) == (1, "Weak")


# ---------------------------------------------------------------- rate(): each boundary
@pytest.fixture
def leader():
    """A 5, as check() measures it, to move one number at a time."""
    return check(leader_bars())


@pytest.mark.parametrize("field,setting,above_is_worse", [
    ("rs_rating", "leader_rs", False),
    ("below_high_pct", "leader_max_below_high_pct", True),
    ("extended_pct", "max_extended_pct", True),
])
def test_each_leader_bar_counts_at_its_boundary(leader, field, setting, above_is_worse):
    at = getattr(leader, field)
    assert rate(leader, Settings(**{setting: at})) == 5                       # exactly at the bar: a 5
    worse = at + 0.01 if above_is_worse else at - 1
    assert rate(replace(leader, **{field: worse}), Settings(**{setting: at})) == 4


@pytest.mark.parametrize("ratio,setting,flag", [("atr_ratio", "tight_atr_ratio", "tight"),
                                                ("volume_ratio", "dry_volume_ratio", "quiet_volume")])
def test_the_base_is_tight_and_quiet_up_to_its_limits(leader, ratio, setting, flag):
    """check() decides tight and quiet_volume once; the rating and the page's cell only read them."""
    at = getattr(leader, ratio)
    exactly = check(leader_bars(), **{setting: at})
    assert getattr(exactly, flag) is True and exactly.rating == 5                   # exactly at the bar
    over = check(leader_bars(), **{setting: at - 0.01})
    assert getattr(over, flag) is False and over.rating == 4


def test_a_5_needs_the_200_day_rising_for_months(leader):
    assert rate(replace(leader, rising_long=False), Settings()) == 4


def test_forming_needs_five_rules_and_rule_1(leader):
    def with_failed(*keys):
        return replace(leader, passed=[k for k in RULES if k not in keys], failed=list(keys))
    assert rate(with_failed("ma150_above_200", "ma200_rising", "near_52w_high"), Settings()) == 2   # 5 pass
    assert rate(with_failed("ma150_above_200", "ma200_rising", "near_52w_high", "above_52w_low"),
                Settings()) == 1                                                                 # 4 pass
    assert rate(with_failed("price_above_150_200", "price_above_50"), Settings()) == 1             # no rule 1


# ---------------------------------------------------------------- left out
def test_below_the_200_day_is_left_out_not_rated():
    r = check(bars_from(CLIMB + line(150, 60, 60)))
    assert not r.eligible and r.rating is None and r.reasons == ["below_200_day"]
    assert r.ma200 is not None and r.passed == r.failed == []


def test_not_enough_history_is_left_out():
    r = check(bars_from(CLIMB[:tt.YEAR]))
    assert not r.eligible and r.rating is None and r.reasons == ["not_enough_data"]
    assert r.to_dict()["reason_text"] == ["Not enough price history"]


def test_settings_check_themselves():
    with pytest.raises(ValueError, match="near_miss_rules"):
        Settings(near_miss_rules=("nope",))
    with pytest.raises(ValueError, match="leader_rs must be at least min_rs"):
        Settings(min_rs=90, leader_rs=85)


# ---------------------------------------------------------------- RS against a fixed reference
def test_rs_score_weights_the_latest_quarter():
    assert rs_score([1.0] * tt.YEAR) is None                               # not a full year
    flat_then_up = [100.0] * (tt.YEAR - tt.QUARTER) + line(100, 110, tt.QUARTER + 1)
    up_then_flat = line(100, 110, tt.QUARTER + 1) + [110.0] * (tt.YEAR - tt.QUARTER)
    assert rs_score(flat_then_up) > rs_score(up_then_flat) > 0


def test_rs_rating_places_a_score_among_the_reference():
    assert rs_rating(1e9, REFERENCE) == 99 and rs_rating(-1e9, REFERENCE) == 1
    assert rs_rating(REFERENCE[49], REFERENCE) == 50
    assert rs_rating(None, REFERENCE) is None and rs_rating(10.0, []) is None


def test_a_stocks_rs_is_the_same_alone_and_in_any_watchlist():
    """The regression test for RS ranked inside each scan: one stock alone was always 99."""
    stock = bars_from(CLIMB)
    alone = tt.check_watchlist({"AAPL": stock}, Settings(), rs_reference=REFERENCE)[0]
    crowd = {f"S{n}": bars_from(line(50, 50 + 3 * n, DAYS)) for n in range(1, 60)}
    among = {r.symbol: r for r in tt.check_watchlist({**crowd, "AAPL": stock}, Settings(), rs_reference=REFERENCE)}
    assert alone.rs_rating == among["AAPL"].rs_rating == rs_rating(rs_score(CLIMB), REFERENCE) < 99
    assert tt.check_watchlist({}, Settings(), rs_reference=REFERENCE) == []


def test_report_lists_best_rating_then_strongest_rs():
    results = [check(bars_from(CLIMB), rs=75), check(leader_bars(), rs=90), check(bars_from(CLIMB), rs=95),
               check(bars_from(CLIMB), rs=None, min_rs=1), check(bars_from(CLIMB[:100]))]
    for symbol, r in zip("ABCDE", results):
        r.symbol = symbol
    out = tt.report(results, site_settings("trend_template", tt.Report))
    assert [r["symbol"] for r in out["top"]] == ["B", "C", "A", "D"]       # the 5, the 4s by RS, then the 3
    assert out["counts"]["not_enough_data"] == 1 and out["counts"]["yes"] == 3
    assert out["top"][0]["rating_label"] == "Leader"
    assert out["top"][-1]["reason_text"] == ["Fails: " + RULES["relative_strength"]]
