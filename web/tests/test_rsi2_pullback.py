"""Connors RSI(2) pullback (backend/features/algorithms/algorithms/rsi2_pullback.py), with made-up prices."""
from datetime import date, timedelta

from backend.features.algorithms.algorithms import Bar
from backend.features.algorithms.algorithms import rsi2_pullback as rsi2
from backend.features.algorithms.algorithms.rsi2_pullback import RULES
from fakes import site_settings


def Settings(**changes):
    return site_settings("rsi2_pullback", rsi2.Settings, **changes)


def check(symbol, bars, settings=None):
    return rsi2.check(symbol, bars, settings or Settings())


def check_watchlist(bars_by_symbol):
    return rsi2.check_watchlist(bars_by_symbol, Settings())

START = date(2024, 1, 1)


def bars_from(closes):
    return [Bar(START + timedelta(days=i), c, c, c, c, 1e6) for i, c in enumerate(closes)]


def line(a, b, n):
    return [a + (b - a) * i / n for i in range(n)]


UPTREND = line(100, 200, 250)
DIP = UPTREND + [196, 191, 187]                 # three sharp down days inside the uptrend


def test_dip_in_an_uptrend_passes():
    r = check("DIP", bars_from(DIP))
    assert r.signal == "YES", r.failed
    assert r.metrics["rsi"] < 10 and r.metrics["above_trend_pct"] > 0 and r.metrics["price"] < r.metrics["exit_sma"]


def test_each_rule_can_fail():
    assert check("UP", bars_from(UPTREND)).failed == ["oversold", "still_down"]       # no dip
    falling = line(200, 100, 250) + [97, 94, 91]                                       # downtrend
    assert check("DOWN", bars_from(falling)).failed == ["uptrend"]
    bounced = DIP + [205]                                                              # back above 5-day
    assert "still_down" in check("BOUNCE", bars_from(bounced)).failed


def test_settings():
    mild = UPTREND + [198.5, 197.5]
    assert "oversold" in check("MILD", bars_from(mild)).failed
    assert check("MILD", bars_from(mild), Settings(max_rsi=40)).signal == "YES"
    assert not check("SHORT", bars_from(DIP), Settings(trend_sma=300)).eligible


def test_watchlist_ranks_most_oversold_first():
    deeper = UPTREND + [190, 182, 175]
    out = check_watchlist({"UP": bars_from(UPTREND), "DIP": bars_from(DIP), "DEEP": bars_from(deeper),
                           "NEW": bars_from(UPTREND[:50])})
    assert [r.symbol for r in out] == ["DEEP", "DIP", "UP", "NEW"]
    assert out[0].to_dict(RULES)["rules_total"] == 3
    assert out[2].to_dict(RULES)["reason_text"][0] == "Fails: " + RULES["oversold"]
