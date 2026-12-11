"""Shared indicators (backend/features/algorithms/algorithms/indicators.py, built on TA-Lib),
checked against their textbook definitions."""
import math
from datetime import date, timedelta

import pytest

from backend.features.algorithms.algorithms import Bar
from backend.features.algorithms.algorithms.indicators import (
    atr, avg_volume, down_streak, pct_change, percentile, percentile_ranks, rsi, rsi_series, slope, sma)

PRICES = [44.3, 44.1, 44.2, 43.6, 44.3, 44.8, 45.1, 45.4, 45.8, 46.1, 45.9, 46.0, 45.6, 46.3, 46.3,
          46.0, 46.4, 46.2, 45.6, 46.2]


def test_sma():
    assert sma([1, 2, 3, 4, 5], 2) == 4.5 and sma([1, 2, 3], 1) == 3 and sma([1, 2, 3], 1, ago=1) == 2
    assert sma([1, 2, 3, 4, 5], 2, ago=9) is None
    assert sma([1, 2, 3, 4, 5], 2, ago=2) == 2.5                      # ending two values back
    assert sma([1, 2], 3) is None and sma([1, 2], 0) is None and sma([1, 2, 3], 2, ago=-1) is None


def wilder_rsi(prices, n):
    """Wilder's original RSI (1978): average the first n changes, then smooth by (prev*(n-1)+x)/n."""
    changes = [b - a for a, b in zip(prices, prices[1:])]
    gain = sum(max(c, 0) for c in changes[:n]) / n
    loss = sum(max(-c, 0) for c in changes[:n]) / n
    for c in changes[n:]:
        gain, loss = (gain * (n - 1) + max(c, 0)) / n, (loss * (n - 1) + max(-c, 0)) / n
    return 100 - 100 / (1 + gain / loss)


@pytest.mark.parametrize("period", [2, 5, 14])
def test_rsi_is_wilders_definition(period):
    assert rsi(PRICES, period) == pytest.approx(wilder_rsi(PRICES, period))


def test_rsi_edges():
    assert rsi([1, 2, 3], 3) is None and rsi([1, 2], 0) is None       # not enough data / bad period
    assert rsi([1, 2, 3, 4], 2) == 100.0                              # only gains
    assert rsi([4, 3, 2, 1], 2) == 0.0                                # only losses
    assert rsi(PRICES, 14, ago=1) == pytest.approx(wilder_rsi(PRICES[:-1], 14))   # a day earlier
    assert rsi(PRICES, 14, ago=99) is None


def wilder_atr(highs, lows, closes, n):
    """Average True Range by hand: the first n true ranges averaged, then Wilder-smoothed."""
    tr = [max(h - l, abs(h - pc), abs(l - pc)) for h, l, pc in zip(highs[1:], lows[1:], closes)]
    avg = sum(tr[:n]) / n
    for x in tr[n:]:
        avg = (avg * (n - 1) + x) / n
    return avg


def test_atr_is_wilders_definition():
    highs = [p + 0.5 for p in PRICES]
    lows = [p - 0.4 for p in PRICES]
    assert atr(highs, lows, PRICES, 5) == pytest.approx(wilder_atr(highs, lows, PRICES, 5))
    assert atr(highs, lows, PRICES, 14) == pytest.approx(wilder_atr(highs, lows, PRICES, 14))
    assert atr([2, 2], [1, 1], [1.5, 1.5], 2) is None and atr(highs, lows, PRICES, 0) is None


def test_rsi_series_is_rsi_at_every_day():
    series = rsi_series(PRICES, 2)
    assert len(series) == len(PRICES) and math.isnan(series[1]) and not math.isnan(series[2])
    assert all(series[-1 - ago] == pytest.approx(rsi(PRICES, 2, ago)) for ago in range(len(PRICES) - 2))
    assert all(math.isnan(x) for x in rsi_series(PRICES[:2], 2)) and len(rsi_series([], 2)) == 0
    assert all(math.isnan(x) for x in rsi_series(PRICES, 1))                # a 1-day RSI isn't one


def test_down_streak_counts_lower_closes_in_a_row():
    assert down_streak([5, 6, 5, 4, 3]) == 3
    assert down_streak([5, 4, 4]) == 0                          # unchanged isn't lower
    assert down_streak([3, 2, 1]) == 2 and down_streak([1]) == 0 and down_streak([]) == 0


def test_pct_change_and_slope():
    assert pct_change([100, 110, 121], 2) == pytest.approx(21)
    assert pct_change([100], 1) is None and pct_change([1, 2], 0) is None
    assert slope([10, 9, 8, 7, 10]) == pytest.approx(-0.2) and slope([5]) == 0


def test_avg_volume_skips_unknown_volume():
    """Today's bar has no volume while the market is open (bars.Bar): the average is over the
    last N bars whose volume is known, so a partial day never makes a stock look quiet."""
    day = date(2026, 12, 1)
    bars = [Bar(day + timedelta(days=i), 10, 10, 10, 10, v) for i, v in enumerate([100, 200, 300, 400, None])]
    assert avg_volume(bars, 2) == 350 and avg_volume(bars, 4) == 250 and avg_volume(bars, 50) == 250
    assert avg_volume(bars[-1:], 5) is None and avg_volume([], 5) is None and avg_volume(bars, 0) is None
    priced = [Bar(day + timedelta(days=i), c, c, c, c, v) for i, (c, v) in enumerate([(10, 100), (20, 100), (30, None)])]
    assert avg_volume(priced, 5, dollars=True) == 1500                      # close x shares: (1,000 + 2,000) / 2


def test_percentile_is_the_share_at_or_below():
    values = [10.0, 20.0, 30.0, 40.0]
    assert percentile(25.0, values) == 50.0
    assert percentile(20.0, values) == 50.0                       # a value counts itself
    assert percentile(5.0, values) == 0.0 and percentile(40.0, values) == 100.0   # the boundaries
    assert percentile(99.0, values) == 100.0
    assert percentile(7.0, [7.0, 7.0, 7.0]) == 100.0 and percentile(6.9, [7.0, 7.0, 7.0]) == 0.0   # all equal
    assert percentile(1.0, []) is None


def test_percentile_ranks():
    assert percentile_ranks({"A": 5.0}) == {"A": 99}
    ranks = percentile_ranks({"low": -10, "mid": 3, "high": 40})
    assert ranks == {"low": 1, "mid": 50, "high": 99}
