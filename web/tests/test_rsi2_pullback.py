"""Connors RSI(2) pullback (backend/features/algorithms/algorithms/rsi2_pullback.py), rated 1-5,
with made-up prices."""
from dataclasses import replace
from datetime import date, timedelta

import numpy as np
import pytest

from backend.features.algorithms.algorithms import Bar, PriceSeries
from backend.features.algorithms.algorithms import rsi2_pullback as rsi2
from backend.features.algorithms.algorithms.indicators import rsi_series, sma
from backend.features.algorithms.algorithms.rated import Report
from fakes import site_settings

S = site_settings("rsi2_pullback", rsi2.Settings)       # the site's: config.py
EVERY_ONE = Report(always_show_rating=1, max_shown=100)
START = date(2024, 1, 1)


def bars_from(closes, volume=1e6):
    """Daily bars; volume: one number for every day, or a list (None = unknown)."""
    volumes = volume if isinstance(volume, list) else [volume] * len(closes)
    return PriceSeries.of(Bar(START + timedelta(days=i), c, c, c, c, v)
                          for i, (c, v) in enumerate(zip(closes, volumes)))


def line(a, b, n):
    return [a + (b - a) * i / n for i in range(n)]


def check(closes, settings=S, **bar_options):
    return rsi2.check("X", bars_from(closes, **bar_options), settings)


UPTREND = line(100, 200, 250)                   # a steady climb: +0.4 a day, the 200-day rising
DEEP = UPTREND + [196, 191, 187]                # three sharp down days
ONE_DROP = UPTREND + [191.6]                    # one bad day: RSI under 5, but yesterday's was 100
MILD = UPTREND + [197.6]                        # a small drop: RSI about 17
BOUNCED = DEEP + [205]                          # back above the 5-day average
FLAT = UPTREND + [UPTREND[-1]] * 10             # stalled at the top


# ---------------------------------------------------------------- each rating on purpose
@pytest.mark.parametrize("closes,stars,reasons", [
    (DEEP, 5, []),
    (ONE_DROP, 4, []),
    (MILD, 3, ["dipping"]),
    (BOUNCED, 2, ["bounced"]),
    (FLAT, 1, ["no_dip"]),
    (UPTREND, 1, ["no_dip"]),
])
def test_price_shapes_get_their_rating(closes, stars, reasons):
    r = check(closes)
    assert (r.rating, r.reasons, r.signal) == (stars, reasons, "YES" if stars >= 4 else "NO")
    assert r.eligible and r.rating_label == rsi2.RATINGS[stars][0]


def test_the_measures_of_a_deep_dip():
    r = check(DEEP)
    assert r.rsi == pytest.approx(rsi_series(DEEP, 2)[-1]) and r.rsi < S.deep_rsi and r.down_days == 3
    assert r.cum_rsi == pytest.approx(sum(rsi_series(DEEP, 2)[-2:])) and r.cum_rsi < S.deep_cum_rsi
    assert r.below_exit and r.trend_rising and r.recently_oversold          # yesterday was oversold too
    assert r.price == 187 and r.exit_sma == round(sma(DEEP, 5), 2) and r.trend_sma == round(sma(DEEP, 200), 2)
    assert r.above_trend_pct == round((187 / sma(DEEP, 200) - 1) * 100, 2)
    assert r.dollar_volume == round(sum(DEEP[-20:]) / 20 * 1e6) and not r.intraday


def test_one_bad_day_is_oversold_but_not_a_washout():
    r = check(ONE_DROP)
    assert r.rsi <= S.deep_rsi and r.cum_rsi > S.deep_cum_rsi and r.down_days == 1


def test_drifting_below_the_exit_is_a_two():
    drift = UPTREND + [199.0, 198.6, 198.4, 198.3]       # slow sag: below the 5-day, RSI under 50
    r = check(drift, replace(S, dip_rsi=10.0))
    assert r.below_exit and 10 < r.rsi <= S.watch_rsi and (r.rating, r.reasons) == (2, ["drifting"])


# ---------------------------------------------------------------- rate() at every boundary
def rated(**fields) -> rsi2.Rsi2Result:
    """A deep dip in a rising uptrend unless fields say otherwise."""
    base = dict(rsi=2.0, cum_rsi=10.0, below_exit=True, trend_rising=True, recently_oversold=False)
    return rsi2.Rsi2Result("X", eligible=True, **{**base, **fields})


@pytest.mark.parametrize("fields,stars", [
    ({}, 5),
    ({"rsi": 5.0}, 5), ({"rsi": 5.01}, 4),                         # RSI2_DEEP_RSI
    ({"cum_rsi": 35.0}, 5), ({"cum_rsi": 35.01}, 4),               # RSI2_DEEP_CUM_RSI
    ({"trend_rising": False}, 4),                                  # a flat or falling 200-day
    ({"rsi": 10.0}, 4), ({"rsi": 10.01}, 3),                       # RSI2_MAX_RSI
    ({"rsi": 25.0}, 3), ({"rsi": 25.01}, 2),                       # RSI2_DIP_RSI
    ({"rsi": 50.0}, 2), ({"rsi": 50.01}, 1),                       # RSI2_WATCH_RSI
    ({"below_exit": False}, 1),                                    # bounced, but wasn't oversold
    ({"below_exit": False, "recently_oversold": True}, 2),
    ({"rsi": 60.0, "recently_oversold": True}, 1),                 # below the exit: the dip rules decide
])
def test_ratings(fields, stars):
    assert rsi2.rate(rated(**fields), S) == stars


@pytest.mark.parametrize("changes", [
    {"deep_rsi": 11.0}, {"max_rsi": 30.0}, {"dip_rsi": 60.0}, {"watch_rsi": 20.0},
])
def test_settings_reject_rsi_levels_out_of_order(changes):
    with pytest.raises(ValueError, match="rsi2_pullback Settings"):
        replace(S, **changes)


# ---------------------------------------------------------------- left out
@pytest.mark.parametrize("closes,options,reason", [
    (UPTREND[:150], {}, "not_enough_data"),
    ([c / 50 for c in DEEP], {"volume": 1e9}, "low_price"),                 # $2-4 a share
    (DEEP, {"volume": 1e4}, "thin_trading"),                                # ~$2M a day
    (DEEP, {"volume": [None] * len(DEEP)}, "thin_trading"),                # no volume known at all
    (line(200, 100, 250) + [97, 94, 91], {}, "no_uptrend"),
    ([150.0] * 260, {}, "no_uptrend"),                                      # on the average: not above it
])
def test_stocks_that_are_left_out(closes, options, reason):
    r = check(closes, **options)
    assert not r.eligible and r.rating is None and r.reasons == [reason] and reason in rsi2.EXCLUDED


def test_dollar_volume_counts_only_days_whose_volume_is_known():
    """Two known days of 1M shares (the rest unknown): the average is over those two, not 20."""
    volume = [None] * (len(DEEP) - 3) + [1e6, 1e6, None]
    r = check(DEEP, volume=volume)
    assert r.dollar_volume == round((196 + 191) / 2 * 1e6) and r.eligible
    assert check(DEEP, replace(S, min_dollar_volume=2e8), volume=volume).reasons == ["thin_trading"]


def test_todays_open_session_is_marked_intraday():
    r = check(DEEP, volume=[1e6] * (len(DEEP) - 1) + [None])
    assert r.intraday and r.rating == 5                                     # still rated on it
    assert r.dollar_volume == round(sum(DEEP[-21:-1]) / 20 * 1e6)           # completed days only


# ---------------------------------------------------------------- the YES list is the old three rules
def random_stocks(n=80, days=300):
    """Random walks with an upward drift and the odd sharp drop, so every outcome turns up."""
    rng = np.random.default_rng(7)
    stocks = {}
    for i in range(n):
        steps = rng.normal(0.001 * (i % 3), 0.02, days)
        steps[-rng.integers(1, 4):] -= rng.uniform(0, 0.04)             # a recent dip, of varying depth
        stocks[f"S{i}"] = list(100 * np.exp(np.cumsum(steps)))
    return stocks


def test_with_no_price_or_volume_limits_yes_is_exactly_the_old_three_rules():
    """YES = close above the 200-day average, RSI(2) at or below max_rsi, close below the 5-day."""
    no_limits = replace(S, min_price=0.0, min_dollar_volume=0.0)
    stocks = random_stocks()
    results = rsi2.check_watchlist({sym: bars_from(c) for sym, c in stocks.items()}, no_limits)
    yes = {r.symbol for r in results if r.is_yes}
    rules = {sym for sym, c in stocks.items()
             if c[-1] > sma(c, S.trend_sma) and rsi_series(c, S.rsi_period)[-1] <= S.max_rsi
             and c[-1] < sma(c, S.exit_sma)}
    assert yes == rules and 0 < len(yes) < sum(r.eligible for r in results)


# ---------------------------------------------------------------- the list
def test_report_orders_by_rating_then_most_oversold():
    results = rsi2.check_watchlist({"DEEP": bars_from(DEEP), "ONE": bars_from(ONE_DROP), "MILD": bars_from(MILD),
                                    "UP": bars_from(UPTREND), "NEW": bars_from(UPTREND[:50])}, S)
    data = rsi2.report(results, EVERY_ONE)
    assert [r["symbol"] for r in data["top"]] == ["DEEP", "ONE", "MILD", "UP"]
    assert data["counts"] == {"checked": 5, "measured": 4, "shown": 4, "yes": 2, "left_out": 1,
                              "not_enough_data": 1, "low_price": 0, "thin_trading": 0, "no_uptrend": 0}
    assert data["ratings"] == {"5": 1, "4": 1, "3": 1, "2": 0, "1": 1}
    row = data["top"][2]
    assert row["reason_text"] == [rsi2.REASONS["dipping"]] and row["rating_label"] == "Dipping"
    same = rsi2.report([rsi2.Rsi2Result("B", eligible=True, rating=4, rsi=8.0),
                        rsi2.Rsi2Result("A", eligible=True, rating=4, rsi=9.0)], EVERY_ONE)
    assert [r["symbol"] for r in same["top"]] == ["B", "A"]                # lower RSI first


def test_texts_cover_every_reason_and_rating():
    assert list(rsi2.TEXTS["reasons"]) == list(rsi2.REASONS) and rsi2.TEXTS["excluded"] == list(rsi2.EXCLUDED)
    assert list(rsi2.REASONS)[:4] == list(rsi2.EXCLUDED)
    assert set(rsi2.TEXTS["ratings"]) == {"1", "2", "3", "4", "5"} and rsi2.TEXTS["intraday"]
