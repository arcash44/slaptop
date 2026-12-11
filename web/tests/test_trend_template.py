"""
Minervini Trend Template (backend/features/algorithms/algorithms/trend_template.py),
tested with made-up prices. Each rule gets a stock that fails only that rule.
"""
from datetime import date, timedelta

import pytest

from backend.features.algorithms.algorithms import Bar
from backend.features.algorithms.algorithms import trend_template as tt
from backend.features.algorithms.algorithms.trend_template import RULES, rs_score
from fakes import site_settings


def Settings(**changes):
    return site_settings("trend_template", tt.Settings, **changes)


def check(symbol, bars, rs_rating, settings=None):
    return tt.check(symbol, bars, rs_rating, settings or Settings())


def check_watchlist(bars_by_symbol):
    return tt.check_watchlist(bars_by_symbol, Settings())

START = date(2024, 1, 1)


def bars_from(closes, spread=0.0):
    return [Bar(START + timedelta(days=i), c, c + spread, c - spread, c, 1e6) for i, c in enumerate(closes)]


def line(a, b, n):
    return [a + (b - a) * i / n for i in range(n)]


LEADER = line(50, 150, 300)                    # a steady year-plus climb: passes everything
RS_ALL = 99                                    # a leader's rating when checked on its own


def test_steady_climber_passes_every_rule():
    r = check("UP", bars_from(LEADER), RS_ALL)
    assert r.signal == "YES" and r.failed == [] and r.passed == list(RULES)
    assert r.metrics["ma50"] > r.metrics["ma150"] > r.metrics["ma200"]
    assert r.metrics["below_high_pct"] < 1 and r.score == RS_ALL


@pytest.mark.parametrize("closes,failing", [
    (LEADER + line(150, 60, 60), "price_above_150_200"),           # crashed under its averages
    (LEADER[:-30] + line(LEADER[-30], 118, 30), "price_above_50"),  # dipped under the 50-day only
    ([100] * 300, "above_52w_low"),                                # flat: no rise off the low
])
def test_failing_a_rule_is_reported(closes, failing):
    r = check("X", bars_from(closes), RS_ALL)
    assert r.signal == "NO" and failing in r.failed


def test_ma_ordering_and_rising_rules():
    # Fell for a year, then a sharp three-month jump: price is above everything,
    # but the 150-day is still below the 200-day.
    closes = line(200, 80, 240) + line(80, 190, 63)
    r = check("TURN", bars_from(closes), RS_ALL)
    assert "ma150_above_200" in r.failed and "price_above_50" in r.passed
    # Still sliding: the prices leaving the 200-day window are higher than the ones joining it.
    sliding = line(300, 80, 280) + line(80, 120, 40)
    assert "ma200_rising" in check("SLIDE", bars_from(sliding), RS_ALL).failed


def test_far_below_the_high_fails():
    closes = line(50, 200, 260) + line(200, 140, 40)                # 30% under its high
    assert "near_52w_high" in check("OFF", bars_from(closes), RS_ALL).failed


def test_thresholds_are_settings():
    closes = line(50, 200, 260) + line(200, 140, 40)
    assert "near_52w_high" in check("OFF", bars_from(closes), RS_ALL, Settings(max_below_high_pct=35)).passed
    assert "relative_strength" in check("UP", bars_from(LEADER), 60).failed          # RS 60 < 70
    assert "relative_strength" in check("UP", bars_from(LEADER), 60, Settings(min_rs=50)).passed
    assert "relative_strength" in check("UP", bars_from(LEADER), None).failed        # unknown RS


def test_not_enough_history():
    r = check("NEW", bars_from(LEADER[:200]), RS_ALL)
    assert not r.eligible and r.signal == "NO"
    assert r.to_dict(RULES)["reason_text"] == ["Not enough price history"]


def test_rs_is_ranked_within_the_watchlist():
    strong, weak = LEADER, line(50, 60, 300)                         # +200% vs +20%
    out = check_watchlist({"WEAK": bars_from(weak), "STRONG": bars_from(strong), "NEW": bars_from(LEADER[:100])})
    by = {r.symbol: r for r in out}
    assert by["STRONG"].metrics["rs_rating"] == 99 and by["WEAK"].metrics["rs_rating"] == 1
    assert [r.symbol for r in out] == ["STRONG", "WEAK", "NEW"]      # passing, then fewer fails, then no data
    assert rs_score([1.0] * 100) is None
    assert check_watchlist({}) == []


def test_result_shape():
    d = check("UP", bars_from(LEADER), RS_ALL).to_dict(RULES)
    assert d["rules_passed"] == d["rules_total"] == 8 and d["reasons"] == [] and d["signal"] == "YES"
