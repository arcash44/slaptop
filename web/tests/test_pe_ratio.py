"""P/E ratio (algorithms/pe_ratio.py): rated 1-5 against the stock's own history, with made-up data."""
from dataclasses import replace
from datetime import date, timedelta

import pytest

from backend.features.algorithms.algorithms import pe_ratio as pe
from backend.features.algorithms.algorithms.bars import Bar, PriceSeries
from backend.features.algorithms.algorithms.earnings import EpsFact, TtmEps
from backend.features.algorithms.algorithms.rated import Report
from fakes import site_settings

S = site_settings("pe_ratio", pe.Settings)               # the site's: config.py
EVERY_ONE = Report(always_show_rating=1, max_shown=100)
TODAY = date(2026, 12, 4)


def bars(price: float, days: int = 5):
    return PriceSeries.of(Bar(TODAY - timedelta(days=i), price, price, price, price, 1e6) for i in range(days))


def weeks(close: float, n: int):
    """n weekly bars, the last one this week."""
    return PriceSeries.of(Bar(TODAY - timedelta(weeks=i), close, close, close, close, 1e6) for i in range(n))


NO_BARS = PriceSeries.of([])


def years(*eps: float, ended_days_ago: int = 40, filed_after: int = 30):
    """Fiscal years, newest first, each ending a year before the next and filed filed_after days
    after it ends."""
    out = []
    for i, value in enumerate(eps):
        end = TODAY - timedelta(days=ended_days_ago + 365 * i)
        out.append(EpsFact(end - timedelta(days=364), end, value, end + timedelta(days=filed_after)))
    return out


def rated(**fields) -> pe.PeResult:
    """A rated result as check() leaves it before rate(): a cheap, growing, established stock
    unless fields say otherwise."""
    base = dict(pe=15.0, pe_pct=10.0, growth_pct=20.0, peg=0.75, young=False, eligible=True)
    return pe.PeResult("X", **{**base, **fields})


def ttm(value: float, end: str) -> TtmEps:
    return TtmEps(value, date.fromisoformat(end), "annual")


# ---------------------------------------------------------------- the history and growth
def test_pe_history_uses_the_ttm_public_each_week():
    history = [(date(2026, 1, 10), ttm(5.0, "2025-12-01")), (date(2026, 3, 1), ttm(-1.0, "2026-02-01")),
               (date(2026, 4, 1), ttm(10.0, "2026-03-01"))]
    weekly = PriceSeries.of(Bar(date(2026, m, d), 100.0, 100.0, 100.0, 100.0, None) for m, d in
                            [(1, 5), (1, 12), (2, 23), (3, 2), (3, 30), (4, 6)])
    assert pe.pe_history(weekly, history) == [20.0, 20.0, 10.0]
    # Jan 5: nothing public yet; Mar 2 and 30: a loss (skipped); Apr 6: the new TTM
    assert pe.pe_history(weekly, []) == []


def test_growth_compares_with_the_ttm_public_a_year_ago():
    history = [(date(2025, 1, 15), ttm(4.0, "2024-12-31")), (date(2025, 11, 1), ttm(5.0, "2025-09-30")),
               (date(2026, 2, 1), ttm(6.0, "2025-12-31"))]
    latest = history[-1][1]
    assert pe.growth(history, latest, date(2026, 12, 4)) == pytest.approx(20.0)   # 6 vs 5 (public 2025-11-01)
    assert pe.growth(history, latest, date(2026, 1, 20)) == pytest.approx(50.0)   # 6 vs 4
    assert pe.growth(history, latest, date(2025, 12, 1)) is None                  # nothing public a year before
    assert pe.growth([(date(2025, 1, 15), ttm(-2.0, "2024-12-31"))] + history[2:], latest, date(2026, 2, 1)) is None


def test_growth_measures_the_ttm_the_pe_uses_whatever_its_public_day():
    """The P/E uses the latest TTM in the filings, so growth does too, even if (by the lag) it
    isn't counted as public yet."""
    history = [(date(2025, 3, 31), ttm(5.0, "2024-12-31")), (date(2026, 12, 10), ttm(5.5, "2026-09-30"))]
    assert pe.growth(history, history[1][1], date(2026, 12, 4)) == pytest.approx(10.0)


# ---------------------------------------------------------------- suspect earnings
@pytest.mark.parametrize("pe_value,growth_pct,bad", [
    (0.01, 20.0, True),         # e.g. EPS per Class A share against a Class B price
    (1.0, 20.0, False),         # PE_MIN_PLAUSIBLE itself is fine
    (15.0, 1900.0, True),       # 20x the year before
    (15.0, 900.0, False),       # 10x: the limit itself is fine
    (15.0, -95.0, True),        # 1/20
    (15.0, -89.0, False),       # just over 1/10
    (15.0, None, False),
])
def test_suspect_earnings(pe_value, growth_pct, bad):
    assert pe.suspect(pe_value, growth_pct, S) is bad


# ---------------------------------------------------------------- the rating, at every boundary
@pytest.mark.parametrize("fields,stars", [
    ({}, 5),
    ({"pe_pct": 25.0}, 5), ({"pe_pct": 25.01}, 3),                      # PE_CHEAP_PCT
    ({"growth_pct": 10.0, "peg": 1.0}, 5), ({"growth_pct": 9.99, "peg": 1.0}, 4),   # PE_STRONG_GROWTH_PCT
    ({"peg": 1.0}, 5), ({"peg": 1.01}, 4),                              # PE_STRONG_MAX_PEG
    ({"pe": 25.0, "peg": 0.9}, 5), ({"pe": 25.01, "peg": 0.9}, 4),      # PE_STRONG_MAX_PE
    ({"growth_pct": 0.0, "peg": None}, 4), ({"growth_pct": -0.1, "peg": None}, 3),   # shrinking: never a YES
    ({"growth_pct": None, "peg": None}, 3),                             # unknown growth: never a YES
    ({"pe_pct": 50.0}, 3), ({"pe_pct": 50.01}, 2),                      # PE_FAIR_PCT
    ({"pe_pct": 75.0}, 2), ({"pe_pct": 75.01}, 1),                      # PE_DEAR_PCT
    ({"pe_pct": 40.0, "growth_pct": -25.0, "peg": None}, 3),            # PE_TRAP_DECLINE_PCT itself
    ({"pe_pct": 40.0, "growth_pct": -25.01, "peg": None}, 1),
    ({"pe": 100.0, "peg": 5.0}, 4), ({"pe": 100.01, "peg": 5.0}, 1),    # PE_MAX_MEANINGFUL
])
def test_established_ratings(fields, stars):
    assert pe.rate(rated(**fields), S) == stars


def test_the_one_star_cap_beats_every_five_star_condition():
    assert pe.rate(rated(pe_pct=1.0, growth_pct=-30.0, peg=None), S) == 1      # cheap, but a value trap
    assert pe.rate(rated(pe=120.0, pe_pct=1.0, growth_pct=500.0, peg=0.24), S) == 1   # earnings too small


@pytest.mark.parametrize("fields,stars", [
    ({"pe": 15.0, "growth_pct": None, "peg": None}, 3),                 # PE_YOUNG_CHEAP_PE, growth unknown
    ({"pe": 15.0, "growth_pct": 0.0, "peg": None}, 3),
    ({"pe": 15.0, "growth_pct": -0.1, "peg": None}, 2),                 # shrinking: at most Watch
    ({"pe": 15.01}, 2), ({"pe": 25.0}, 2),                              # PE_YOUNG_FAIR_PE
    ({"pe": 25.01}, 1),
    ({"pe": 10.0, "growth_pct": -30.0, "peg": None}, 1),                # the same 1-star cap
    ({"pe": 8.0, "growth_pct": 50.0, "peg": 0.16}, 3),                  # every 5-star condition but history
])
def test_young_ratings(fields, stars):
    assert pe.rate(rated(young=True, pe_pct=None, **fields), S) == stars


def test_the_young_cap_is_a_setting():
    capped = replace(S, young_max_rating=2)
    assert pe.rate(rated(young=True, pe_pct=None, pe=8.0), capped) == 2


@pytest.mark.parametrize("fields,reason", [
    ({"young": True, "pe_pct": None, "growth_pct": -50.0}, "new_listing"),          # young: always this
    ({"pe": 150.0, "growth_pct": -50.0}, "earnings_falling"),
    ({"pe": 150.0}, "earnings_tiny"),
    ({"growth_pct": None, "pe_pct": 60.0}, "growth_unknown"),
    ({"growth_pct": -5.0, "pe_pct": 60.0}, "earnings_shrinking"),
    ({"pe_pct": 60.0}, "not_cheap_for_itself"),
])
def test_a_rated_no_gets_the_first_reason_that_applies(fields, reason):
    assert pe.reason(rated(**fields), S) == reason


@pytest.mark.parametrize("changes", [
    {"cheap_pct": 50.0}, {"fair_pct": 80.0}, {"dear_pct": 50.0},
    {"young_cheap_pe": 30.0}, {"strong_growth_pct": 0.0},
])
def test_settings_reject_levels_out_of_order(changes):
    with pytest.raises(ValueError, match="pe_ratio Settings"):
        replace(S, **changes)


# ---------------------------------------------------------------- check()
# Three years at $5 a share, then $6 (public 10 days ago): with the price at $100 every week, the
# history is ~150 weeks at a P/E of 20 and one at 16.7.
FACTS = years(6.0, 5.0, 5.0, 5.0)
HISTORY = weeks(100.0, 160)


def test_a_cheap_growing_stock_is_a_strong_yes():
    r = pe.check("AAPL", bars(90.0), HISTORY, FACTS, S)
    assert (r.signal, r.rating, r.rating_label, r.reasons) == ("YES", 5, "Strong", [])
    assert (r.pe, r.eps, r.method, r.earnings_yield_pct) == (15.0, 6.0, "annual", 6.67)
    assert (r.pe_pct, r.pe_median, r.growth_pct, r.peg, r.young) == (0.0, 20.0, 20.0, 0.75, False)
    assert (r.price, r.price_date, r.period_end) == (90.0, TODAY.isoformat(), (TODAY - timedelta(days=40)).isoformat())
    assert r.eligible


def test_a_stock_dear_for_itself():
    r = pe.check("X", bars(130.0), HISTORY, FACTS, S)                     # P/E 21.7: above every week
    assert (r.pe_pct, r.rating, r.signal, r.reasons) == (100.0, 1, "NO", ["not_cheap_for_itself"])


def test_too_little_history_is_a_young_company():
    r = pe.check("IPO", bars(60.0), weeks(100.0, S.min_history_weeks - 1), FACTS, S)
    assert r.young and r.pe_pct is None and r.pe_median is None
    assert (r.pe, r.rating, r.signal, r.reasons) == (10.0, 3, "NO", ["new_listing"])
    assert not pe.check("X", bars(60.0), weeks(100.0, S.min_history_weeks), FACTS, S).young


def test_unknown_growth_is_never_a_yes():
    r = pe.check("X", bars(60.0), HISTORY, years(6.0), S)                 # one year filed: no history either
    assert r.growth_pct is None and r.peg is None and r.signal == "NO"


@pytest.mark.parametrize("price_bars,facts,reason", [
    (NO_BARS, years(5.0), "no_price"),
    (bars(100.0), [], "no_earnings"),
    (bars(100.0), years(5.0, ended_days_ago=400), "stale_earnings"),
    (bars(100.0), years(-2.0), "losing_money"),
    (bars(100.0), years(0.0), "losing_money"),
    (bars(0.05), years(5.0), "suspect_earnings"),                        # P/E 0.01
    (bars(100.0), years(100.0, 5.0), "suspect_earnings"),                # 20x the year before
    (bars(100.0), years(0.25, 5.0), "suspect_earnings"),                 # 1/20 of it
])
def test_stocks_that_are_left_out(price_bars, facts, reason):
    r = pe.check("X", price_bars, HISTORY, facts, S)
    assert not r.eligible and r.rating is None and r.signal == "NO" and r.reasons == [reason]
    assert reason in pe.EXCLUDED


def test_how_old_earnings_may_be_is_a_setting():
    facts = years(5.0, ended_days_ago=300)
    assert pe.check("X", bars(100.0), NO_BARS, facts, S).reasons == ["stale_earnings"]
    assert pe.check("X", bars(100.0), NO_BARS, facts, replace(S, earnings_max_age_days=365)).eligible


def test_filings_too_old_to_touch_the_history_are_skipped(monkeypatch):
    """Only facts that ended within history_years + 2 years are worked through: older ones (here
    absurd ones, 20 years back) can't change a TTM any week of the history used."""
    ancient = years(*[1000.0] * 3, ended_days_ago=20 * 365)
    seen = []
    real = pe.ttm_history
    monkeypatch.setattr(pe, "ttm_history", lambda facts, *a: seen.append(list(facts)) or real(facts, *a))
    with_old = pe.check("X", bars(90.0), HISTORY, FACTS + ancient, S)
    assert seen == [FACTS] and with_old == pe.check("X", bars(90.0), HISTORY, FACTS, S)


def test_a_past_week_uses_only_earnings_public_then():
    """The $6 year was filed 10 days ago, so only the last two weeks' P/Es use it (16.7); every
    earlier week used $5 (20). Filed later than today, no week uses it."""
    r = pe.check("X", bars(100.0), HISTORY, FACTS, S)
    weekly_pes = pe.pe_history(HISTORY, [(TODAY - timedelta(days=10), ttm(6.0, "2026-10-25"))])
    assert r.pe == 16.67 and weekly_pes == [100 / 6] * 2
    assert r.pe_pct == round(2 / 158 * 100, 1)                         # 158 weeks had a public TTM
    late = years(6.0, 5.0, 5.0, 5.0, filed_after=200)
    assert pe.check("X", bars(100.0), HISTORY, late, S).pe_pct == 0.0


# ---------------------------------------------------------------- the list
def test_check_watchlist_passes_each_stock_its_own_data():
    results = pe.check_watchlist({"A": bars(90.0), "B": bars(90.0)}, S,
                                 earnings={"A": FACTS}, weekly_prices={"A": HISTORY, "B": HISTORY})
    assert [(r.symbol, r.rating, r.reasons) for r in results] == [("A", 5, []), ("B", None, ["no_earnings"])]


def test_report_orders_by_rating_then_cheapest_for_itself_young_last():
    def result(symbol, rating, pe_pct, young=False):
        return pe.PeResult(symbol, eligible=True, rating=rating, pe_pct=pe_pct, young=young, pe=10.0)
    results = [result("Y", 3, None, young=True), result("B", 3, 40.0), result("A", 3, 45.0),
               result("S", 5, 10.0), pe.PeResult("L", reasons=["losing_money"]),
               pe.PeResult("Q", reasons=["suspect_earnings"])]
    data = pe.report(results, EVERY_ONE)
    assert [r["symbol"] for r in data["top"]] == ["S", "B", "A", "Y"]
    assert data["counts"] == {"checked": 6, "measured": 4, "shown": 4, "yes": 1, "left_out": 2,
                              "no_price": 0, "no_earnings": 0, "stale_earnings": 0, "losing_money": 1,
                              "suspect_earnings": 1}
    assert data["ratings"] == {"5": 1, "4": 0, "3": 3, "2": 0, "1": 0}


def test_rows_are_flat_with_their_texts():
    row = pe.check("AAPL", bars(130.0), HISTORY, FACTS, S).to_dict()
    assert row["pe"] == 21.67 and row["pe_median"] == 20.0 and row["rating_label"] == "Expensive"
    assert row["reason_text"] == [pe.REASONS["not_cheap_for_itself"]]


def test_texts_cover_every_reason_and_rating():
    assert list(pe.TEXTS["reasons"]) == list(pe.REASONS) and pe.TEXTS["excluded"] == list(pe.EXCLUDED)
    assert list(pe.REASONS)[:5] == list(pe.EXCLUDED)
    assert set(pe.TEXTS["ratings"]) == {"1", "2", "3", "4", "5"}
    assert pe.NEEDS == ("earnings", "weekly_prices")
