"""
What every algorithm shares (backend/features/algorithms/algorithms/rated.py): the result
fields, the one results list (best rating first, every 3+ shown, then filled to the max) and its
counts. Each algorithm's own tiebreak is tested in its own file.
"""
from dataclasses import dataclass

from backend.features.algorithms.algorithms.rated import RatedResult, Report, rank, reporter, shown, texts


@dataclass
class Result(RatedResult):
    """A made-up rated algorithm's result: one field of its own, used as the tiebreak."""
    REASONS = {"no_data": "Not enough price history", "far": "Far from the setup"}
    RATINGS = {5: ("Strong", "Best"), 4: ("Good", "A YES"), 3: ("Building", "Close"),
               2: ("Watch", "Watch it"), 1: ("Weak", "Nothing yet")}
    distance: float = 0.0


def fit(symbol, rating, distance=0.5, **kw):
    return Result(symbol, eligible=True, rating=rating, distance=distance, **kw)


def left_out(symbol):
    return Result(symbol, reasons=["no_data"])


by_distance = lambda r: abs(r.distance)            # noqa: E731
report = reporter(["no_data"], tiebreak=by_distance)


def test_a_result_has_the_shared_fields_and_its_own():
    r = fit("AAPL", 4, distance=-1.5, reasons=["far"], price=10.0, price_date="2026-12-04")
    assert r.is_yes and r.rating_label == "Good"
    assert r.to_dict() == {"symbol": "AAPL", "reasons": ["far"], "eligible": True,
                           "price": 10.0, "price_date": "2026-12-04", "rating": 4, "distance": -1.5,
                           "signal": "YES", "rating_label": "Good", "reason_text": ["Far from the setup"]}
    out = left_out("NONE")
    assert not out.is_yes and out.rating is None and out.rating_label is None and out.signal == "NO"
    assert out.to_dict()["reason_text"] == ["Not enough price history"]


def test_a_yes_is_a_4_or_a_5():
    assert [fit("X", n).signal for n in (5, 4, 3, 2, 1)] == ["YES", "YES", "NO", "NO", "NO"]


def test_texts_holds_the_three_every_page_needs_then_its_own():
    assert texts(Result.REASONS, ("no_data",), {4: ("Good", "A YES")}, rules={"a": "b"}) == {
        "reasons": Result.REASONS, "excluded": ["no_data"],
        "ratings": {"4": {"label": "Good", "text": "A YES"}}, "rules": {"a": "b"}}


def test_rank_is_best_rating_first_then_the_tiebreak_then_the_symbol():
    results = [fit("FAR4", 4, 2.0), fit("ONE", 1), fit("NEAR4", 4, -0.3), fit("FIVE", 5, 3),
               left_out("OUT"), fit("B3", 3, 1), fit("A3", 3, -1)]
    assert [r.symbol for r in rank(results, by_distance)] == ["FIVE", "NEAR4", "FAR4", "A3", "B3", "ONE"]


def test_every_3_star_and_up_is_shown_then_fill_to_the_max():
    ranked = rank([fit(f"G{i}", 4) for i in range(3)] + [fit(f"W{i}", 2) for i in range(10)], by_distance)
    assert len(shown(ranked, Report(always_show_rating=3, max_shown=5))) == 5       # 3 good + 2 watch
    assert len(shown(ranked, Report(always_show_rating=3, max_shown=30))) == 13     # all of them


def test_more_3_star_setups_than_the_max_are_all_shown():
    ranked = rank([fit(f"G{i}", 3) for i in range(40)] + [fit("W", 2)], by_distance)
    top = shown(ranked, Report(always_show_rating=3, max_shown=30))
    assert len(top) == 40 and all(r.rating >= 3 for r in top)          # every 3+, nothing lower


def test_the_always_shown_rating_is_a_setting():
    ranked = rank([fit("S", 5), fit("G", 4), fit("B", 3), fit("W", 2)], by_distance)
    assert [r.symbol for r in shown(ranked, Report(always_show_rating=5, max_shown=2))] == ["S", "G"]
    assert [r.symbol for r in shown(ranked, Report(always_show_rating=5, max_shown=0))] == ["S"]


def test_report_is_one_list_with_counts():
    results = [fit("A", 5), fit("B", 2, 1.0), fit("C", 4, 0.1), left_out("D"), left_out("E")]
    out = report(results, Report(always_show_rating=3, max_shown=2))
    assert set(out) == {"counts", "ratings", "top"}
    assert out["counts"] == {"checked": 5, "measured": 3, "shown": 2, "yes": 2, "left_out": 2, "no_data": 2}
    assert out["ratings"] == {"5": 1, "4": 1, "3": 0, "2": 1, "1": 0}
    assert list(out["ratings"]) == ["5", "4", "3", "2", "1"]
    assert [r["symbol"] for r in out["top"]] == ["A", "C"] and out["top"][0]["rating_label"] == "Strong"
    assert report([], Report(always_show_rating=3, max_shown=30))["top"] == []


def test_an_algorithm_can_add_its_own_counts():
    near = reporter(["no_data"], tiebreak=by_distance,
                    extra_counts=lambda ranked: {"near": sum(abs(r.distance) < 1 for r in ranked)})
    out = near([fit("A", 3, 0.2), fit("B", 3, 2.0), left_out("C")], Report(always_show_rating=3, max_shown=30))
    assert out["near"] == 1 and out["counts"]["measured"] == 2
