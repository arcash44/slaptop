"""P/E ratio (algorithms/pe_ratio.py) and the shared ranking report (ranking.py), with made-up data."""
from datetime import date, timedelta

import pytest

from backend.features.algorithms.algorithms import pe_ratio as pe
from backend.features.algorithms.algorithms.bars import Bar
from backend.features.algorithms.algorithms.earnings import EpsFact
from backend.features.algorithms.algorithms.ranking import RankResult, Report, reporter
from fakes import site_settings

SETTINGS = site_settings("pe_ratio", pe.Settings)       # the site's: config.py
EVERY_ONE = Report(limit=None)

TODAY = date(2026, 12, 4)


def bars(price: float, days: int = 5):
    return [Bar(TODAY - timedelta(days=i), price, price, price, price, 1e6) for i in reversed(range(days))]


def year(eps: float, ended_days_ago: int = 40):
    end = TODAY - timedelta(days=ended_days_ago)
    return [EpsFact(end - timedelta(days=364), end, eps)]


def test_pe_is_price_over_twelve_month_eps():
    r = pe.check("AAPL", bars(150.0), year(6.0), SETTINGS)
    assert r.ranked and r.value == 25.0 and r.reason is None
    assert r.metrics == {"price": 150.0, "price_date": TODAY.isoformat(), "eps": 6.0,
                         "period_end": (TODAY - timedelta(days=40)).isoformat(), "method": "annual",
                         "pe": 25.0, "earnings_yield_pct": 4.0}


@pytest.mark.parametrize("price_bars,facts,reason", [
    ([], year(5.0), "no_price"),
    (bars(100.0), None, "no_earnings"),
    (bars(100.0), [], "no_earnings"),
    (bars(100.0), year(5.0, ended_days_ago=400), "stale_earnings"),
    (bars(100.0), year(-2.0), "losing_money"),
    (bars(100.0), year(0.0), "losing_money"),
])
def test_companies_that_cant_be_ranked(price_bars, facts, reason):
    r = pe.check("X", price_bars, facts, SETTINGS)
    assert not r.ranked and r.reason == reason and reason in pe.REASONS


def test_how_old_earnings_may_be_is_a_setting():
    facts = year(5.0, ended_days_ago=300)
    assert pe.check("X", bars(100.0), facts, pe.Settings(earnings_max_age_days=200)).reason == "stale_earnings"
    assert pe.check("X", bars(100.0), facts, pe.Settings(earnings_max_age_days=365)).ranked


def test_check_watchlist_and_report_rank_lowest_first():
    results = pe.check_watchlist(
        {"CHEAP": bars(50.0), "PRICEY": bars(300.0), "MID": bars(100.0), "LOSS": bars(10.0), "NONE": bars(10.0)},
        SETTINGS, earnings={"CHEAP": year(10.0), "PRICEY": year(5.0), "MID": year(5.0), "LOSS": year(-1.0)})
    data = pe.report(results, EVERY_ONE)
    assert [(r["rank"], r["symbol"], r["value"]) for r in data["ranked"]] == \
        [(1, "CHEAP", 5.0), (2, "MID", 20.0), (3, "PRICEY", 60.0)]
    assert [(r["symbol"], r["reasons"]) for r in data["unranked"]] == \
        [("NONE", ["no_earnings"]), ("LOSS", ["losing_money"])]             # in REASONS order
    assert data["counts"] == {"checked": 5, "ranked": 3, "unranked": 2, "median": 20.0,
                              "no_price": 0, "no_earnings": 1, "stale_earnings": 0, "losing_money": 1}
    assert data["unranked"][1]["reason_text"] == [pe.REASONS["losing_money"]]
    assert pe.check_watchlist({"A": bars(1.0)}, SETTINGS)[0].reason == "no_earnings"   # no earnings given at all


def test_ranking_report_options():
    report = reporter({"why": "Because"}, ascending=False)
    results = [RankResult("A", 1.0), RankResult("B", 3.0), RankResult("C", 2.0), RankResult("D", reason="why"),
               RankResult("E", reason="other")]
    data = report(results, Report(limit=2))
    assert [r["symbol"] for r in data["ranked"]] == ["B", "C"]               # highest first, first 2
    assert data["counts"]["ranked"] == 3                                     # counts cover them all
    assert [r["symbol"] for r in data["unranked"]] == ["D", "E"]             # unknown reasons last
    assert data["unranked"][1]["reason_text"] == ["other"]
    assert report([], EVERY_ONE)["counts"]["median"] is None
