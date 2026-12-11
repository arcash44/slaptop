"""The numbers behind a fund's summary (backend/features/funds/stats.py): pure functions."""
import pytest

from backend.features.funds.stats import contributions, effective_holdings, sector_weights


def test_effective_holdings_is_the_inverse_herfindahl():
    assert effective_holdings([5.0] * 20) == pytest.approx(20)              # equal weights: n
    assert effective_holdings([97.0, 1.0, 1.0, 1.0]) == pytest.approx(1.06, abs=0.01)   # one dominant: ~1
    assert effective_holdings([2.0, 2.0]) == effective_holdings([40.0, 40.0]) == pytest.approx(2)  # rescaled
    assert effective_holdings([]) is None and effective_holdings([0.0]) is None


def test_sector_weights_add_up_largest_first():
    rows = [{"sector": "Tech", "weight": 5.0}, {"sector": "Energy", "weight": 2.0},
            {"sector": "Tech", "weight": 1.004}, {"sector": "Banks", "weight": 2.0}]
    assert sector_weights(rows) == [{"name": "Tech", "weight": 6.0, "count": 2},
                                    {"name": "Banks", "weight": 2.0, "count": 1},     # ties: by name
                                    {"name": "Energy", "weight": 2.0, "count": 1}]
    assert sector_weights([]) == []


def test_contributions_are_weight_times_change_biggest_move_first():
    got = contributions({"A": 10.0, "B": 5.0, "C": 2.0, "D": 1.0}, {"A": 1.0, "B": -4.0, "C": None, "E": 9.0})
    assert got == [{"symbol": "B", "weight": 5.0, "change_pct": -4.0, "points": -0.2},
                   {"symbol": "A", "weight": 10.0, "change_pct": 1.0, "points": 0.1}]   # C, D unknown; E no weight
