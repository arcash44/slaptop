"""Trailing-twelve-month EPS from filed figures (algorithms/earnings.py), with made-up filings."""
from datetime import date, timedelta

from backend.features.algorithms.algorithms.earnings import (
    EpsFact, Split, TtmEps, adjust_for_splits, quarters, ttm_eps, ttm_history)


def f(start: str, end: str, eps: float) -> EpsFact:
    return EpsFact(date.fromisoformat(start), date.fromisoformat(end), eps)


# A calendar-year company: FY2025, then 10-Qs for 2026 (quarters and year-to-date).
FY24 = f("2024-01-01", "2024-12-31", 8.0)
FY25 = f("2025-01-01", "2025-12-31", 10.0)
Q1_25, Q2_25, Q3_25 = f("2025-01-01", "2025-03-31", 2.0), f("2025-04-01", "2025-06-30", 2.5), f("2025-07-01", "2025-09-30", 2.5)
Q1_26, Q2_26, Q3_26 = f("2026-01-01", "2026-03-31", 3.0), f("2026-04-01", "2026-06-30", 3.0), f("2026-07-01", "2026-09-30", 3.5)
H1_25, H1_26 = f("2025-01-01", "2025-06-30", 4.5), f("2026-01-01", "2026-06-30", 6.0)
M9_25, M9_26 = f("2025-01-01", "2025-09-30", 7.0), f("2026-01-01", "2026-09-30", 9.5)


def test_nothing_filed():
    assert ttm_eps([]) is None
    assert ttm_eps([f("2010-01-01", "2020-12-31", 5.0)]) is None          # longer than a year: ignored


def test_latest_period_is_a_fiscal_year():
    t = ttm_eps([FY24, FY25, Q1_25])
    assert (t.value, t.period_end, t.method) == (10.0, date(2025, 12, 31), "annual")


def test_year_to_date_arithmetic():
    """Last fiscal year + this YTD - last year's YTD: 10 + 9.5 - 7 = 12.5."""
    t = ttm_eps([FY25, M9_25, M9_26])
    assert (t.value, t.period_end, t.method) == (12.5, date(2026, 9, 30), "ytd")


def test_longest_year_to_date_is_preferred():
    t = ttm_eps([FY25, H1_25, H1_26, M9_25, M9_26, Q3_25, Q3_26])
    assert t.value == 12.5 and t.method == "ytd"                          # 9 months, not the quarter


def test_first_quarter_counts_as_year_to_date():
    t = ttm_eps([FY25, Q1_25, Q1_26])                                     # 10 + 3 - 2
    assert (t.value, t.method) == (11.0, "ytd")


def test_last_four_quarters_with_q4_worked_out_from_the_year():
    """Q4 2025 is never filed alone: 10 - (2 + 2.5 + 2.5) = 3. TTM = 3 + 3 + 3 + 3.5."""
    t = ttm_eps([FY25, Q1_25, Q2_25, Q3_25, Q1_26, Q2_26, Q3_26])
    assert (t.value, t.period_end, t.method) == (12.5, date(2026, 9, 30), "quarters")


def test_missing_quarter_can_be_any_one_of_the_four():
    for known, missing_end in (([Q2_25, Q3_25], date(2025, 3, 31)),        # first
                               ([Q1_25, Q3_25], date(2025, 6, 30))):       # middle
        q = quarters([FY25, *known, f("2025-10-01", "2025-12-31", 3.0)])
        assert missing_end in q, missing_end
    q = quarters([FY25, Q1_25, Q2_25, Q3_25])                             # last: Q4
    assert q[date(2025, 12, 31)] == EpsFact(date(2025, 10, 1), date(2025, 12, 31), 3.0)


def test_a_year_with_too_few_quarters_works_nothing_out():
    assert set(quarters([FY25, Q1_25, Q2_25])) == {Q1_25.end, Q2_25.end}


def test_off_calendar_fiscal_year():
    """Fiscal years ending in September (like Apple): only the dates differ."""
    fy = f("2024-09-29", "2025-09-27", 7.5)
    ytd, before = f("2025-09-28", "2026-03-28", 4.9), f("2024-09-29", "2025-03-29", 4.0)
    t = ttm_eps([fy, ytd, before])
    assert (t.value, t.period_end, t.method) == (8.4, date(2026, 3, 28), "ytd")


def test_gaps_mean_no_answer():
    assert ttm_eps([Q2_26, Q3_26]) is None                                # two quarters, no year
    assert ttm_eps([FY24, M9_26]) is None                                 # no last year's YTD


def test_first_figure_per_period_wins():
    """Callers list their preferred figure first (diluted before basic, newest filing first)."""
    basic = f("2025-01-01", "2025-12-31", 10.5)
    assert ttm_eps([FY25, basic]).value == 10.0
    assert ttm_eps([basic, FY25]).value == 10.5


def test_days():
    assert FY25.days == 364 and (Q1_26.end - timedelta(days=Q1_26.days)) == Q1_26.start


# ---------------------------------------------------------------- stock splits
def test_figures_filed_before_a_split_are_put_in_todays_shares():
    """NVDA-style 10-for-1 split: figures filed before it are divided by 10; figures filed
    after it (restated by the company) are already in the new shares and stay as they are."""
    from backend.features.algorithms.algorithms.earnings import Split, adjust_for_splits
    split = Split(date(2026, 6, 10), 10.0)
    old = EpsFact(date(2025, 1, 1), date(2025, 12, 31), 30.0, filed=date(2026, 2, 20))
    restated = EpsFact(date(2025, 1, 1), date(2025, 12, 31), 3.0, filed=date(2026, 8, 25))
    unknown = EpsFact(date(2026, 1, 1), date(2026, 3, 31), 9.0)              # no filing date: its end
    after = EpsFact(date(2026, 7, 1), date(2026, 9, 30), 1.2, filed=date(2026, 11, 1))
    out = adjust_for_splits([old, restated, unknown, after], [split, Split(date(2026, 7, 1), 0)])
    assert [x.value for x in out] == [3.0, 3.0, 0.9, 1.2] and out[1] is restated and out[3] is after
    reverse = adjust_for_splits([old], [Split(date(2026, 6, 10), 0.1)])     # 1-for-10: EPS grows
    assert reverse[0].value == 300.0


def test_a_split_inside_the_twelve_months_doesnt_mix_share_counts():
    """Year-to-date math across a split: every figure is put in today's shares first."""
    from backend.features.algorithms.algorithms.earnings import Split, adjust_for_splits
    filed = {FY25: date(2026, 2, 1), H1_25: date(2025, 8, 1)}
    facts = [EpsFact(x.start, x.end, x.value * 4, filed.get(x, date(2026, 8, 1))) for x in (FY25, H1_25)]
    facts.append(EpsFact(H1_26.start, H1_26.end, H1_26.value, date(2026, 8, 1)))   # after the split
    t = ttm_eps(adjust_for_splits(facts, [Split(date(2026, 5, 1), 4.0)]))
    assert (t.value, t.method) == (10.0 + 6.0 - 4.5, "ytd")


def test_is_current_uses_the_price_date():
    from backend.features.algorithms.algorithms.earnings import is_current
    t = ttm_eps([FY25])
    assert is_current(t, date(2026, 3, 1), 200) and not is_current(t, date(2026, 12, 1), 200)
    assert not is_current(None, date(2026, 3, 1), 200)


# ---------------------------------------------------------------- ttm_history
def filed(fact: EpsFact, day: str) -> EpsFact:
    return EpsFact(fact.start, fact.end, fact.value, date.fromisoformat(day))


def history(facts):
    return ttm_history(facts, quarter_lag_days=45, annual_lag_days=90)


def test_history_counts_a_ttm_from_its_filing_date():
    """A quarter that ended March 31 and was filed May 5 isn't public on April 20."""
    facts = [filed(Q1_25, "2025-05-01"), filed(FY25, "2026-02-10"), filed(Q1_26, "2026-05-05")]
    assert history(facts) == [
        (date(2026, 2, 10), TtmEps(10.0, date(2025, 12, 31), "annual")),
        (date(2026, 5, 5), TtmEps(11.0, date(2026, 3, 31), "ytd")),          # 10 + 3 - 2
    ]


def test_without_a_filing_date_the_secs_deadline_is_used():
    """A fiscal year counts from its end + 90 days (the 10-K deadline: December 31 -> March 31,
    not February 14); a quarter's TTM from its end + 45 (the 10-Q deadline)."""
    assert [day for day, _ in history([Q1_25, FY25, Q1_26])] == [date(2026, 3, 31), date(2026, 5, 15)]


def test_a_later_filing_repeating_the_period_doesnt_make_it_late():
    """The SEC keeps each period's latest filing: next year's 10-Q repeats this quarter as its
    comparison figure. The deadline (end + 45 days) still says when it was public."""
    facts = [filed(FY25, "2027-02-10"), filed(Q1_25, "2026-05-01"), filed(Q1_26, "2027-05-04")]
    assert [day for day, _ in history(facts)] == [date(2026, 3, 31), date(2026, 5, 15)]
    with_first = facts + [filed(f("2026-01-01", "2026-03-31", 3.0), "2026-04-28")]   # the first 10-Q
    assert history(with_first)[-1][0] == date(2026, 4, 28)


def test_history_is_one_ttm_per_period_end_sorted_by_public_day():
    facts = [FY24, FY25, Q1_25, Q2_25, Q3_25, Q1_26, Q2_26, Q3_26]
    got = history(facts)
    assert [ttm.period_end for _, ttm in got] == [date(2024, 12, 31), date(2025, 12, 31), date(2026, 3, 31),
                                                  date(2026, 6, 30), date(2026, 9, 30)]
    assert [ttm.method for _, ttm in got] == ["annual", "annual", "ytd", "quarters", "quarters"]
    assert got[-1][1] == ttm_eps(facts)                                    # the latest is today's TTM
    assert [day for day, _ in got] == sorted(day for day, _ in got)


def test_a_split_between_two_periods_is_already_in_todays_shares():
    """The service adjusts the facts first (adjust_for_splits), so every TTM in the history is in
    today's shares: a 2-for-1 split between two 10-Ks halves the older year only."""
    facts = adjust_for_splits([filed(FY24, "2025-02-01"), filed(FY25, "2026-02-01")],
                              [Split(date(2025, 6, 2), 2.0)])
    assert [ttm.value for _, ttm in history(facts)] == [4.0, 10.0]


def test_a_missing_quarter_leaves_no_ttm_for_the_periods_it_breaks():
    q4_25 = f("2025-10-01", "2025-12-31", 3.0)
    got = history([Q1_25, Q2_25, Q3_25, q4_25, Q2_26])                    # 2026 Q1 never filed
    assert got == [(date(2026, 2, 14), TtmEps(10.0, date(2025, 12, 31), "quarters"))]
    assert history([]) == []
