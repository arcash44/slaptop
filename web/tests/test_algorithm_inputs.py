"""
What algorithms NEED besides prices (input_service.py): filed earnings, adjusted for splits.
"""
import types
from datetime import date, timedelta

import pytest

from backend.core.errors import Unavailable
from backend.features.algorithms import config
from backend.features.algorithms.algorithms.earnings import EpsFact
from backend.features.algorithms.catalog_service import catalog
from backend.features.algorithms.input_service import InputService, inputs
from backend.features.algorithms.price_service import WEEKLY_SPLIT, prices
from backend.features.algorithms.service import runs
from backend.sources import source
from fakes import copy_config


def test_every_need_has_a_loader():
    inputs.check(catalog.all())
    weather = types.SimpleNamespace(key="rain", module=types.SimpleNamespace(NEEDS=("weather",)))
    with pytest.raises(ValueError, match="rain NEEDS 'weather'"):
        inputs.check([weather])


def test_earnings_come_in_bulk_then_per_company_for_the_gaps():
    fake = source(config.EARNINGS_SOURCE)
    fake.bulk_calls.clear(), fake.concept_calls.clear()
    facts = inputs.load("earnings", ["AAPL", "TSLA", "GS", "XOM", "ZZZZ"], {})
    assert fake.bulk_calls == [["AAPL", "TSLA", "GS", "XOM", "ZZZZ"]]
    first, *rest = config.EARNINGS_CONCEPTS
    assert fake.concept_calls == [(first, ["GS", "XOM", "ZZZZ"]),        # missing or out of date only,
                                  *((concept, ["XOM", "ZZZZ"]) for concept in rest)]   # GS current after one
    assert set(facts) == {"AAPL", "TSLA", "GS", "XOM"}
    assert facts["XOM"][0] == facts["XOM"][1]                            # per-company figures first
    assert all(isinstance(f, EpsFact) for fs in facts.values() for f in fs)   # sources' Facts -> EpsFacts


def test_weekly_prices_are_split_adjusted_history():
    """HISTORY_YEARS of weekly bars, split-only (like filed EPS), from the price service."""
    class Prices:
        def __init__(self):
            self.asked = []

        def bars(self, symbols, days, series):
            self.asked.append((symbols, days, series))
            return {s: ["bar"] for s in symbols}
    fake = Prices()
    got = InputService(prices=fake, cfg=copy_config(config, HISTORY_YEARS=3)).load("weekly_prices", ["AAPL"], {})
    assert got == {"AAPL": ["bar"]} and fake.asked == [(["AAPL"], 3 * 366, WEEKLY_SPLIT)]


def test_the_per_company_lookup_stops_once_a_twelve_month_eps_is_current(monkeypatch):
    """GS's first concept holds a fiscal year 40 days old, a current TTM, so no other concept is
    asked for. The bulk request gets the history years and the long refresh for old frames."""
    fake = source(config.EARNINGS_SOURCE)
    fake.concept_calls.clear()
    asked = []
    real_bulk = fake.bulk_facts
    monkeypatch.setattr(fake, "bulk_facts", lambda *a: asked.append(a[4:]) or real_bulk(*a))
    facts = inputs.earnings(["GS"], {})
    assert len(facts["GS"]) == 1 and fake.concept_calls == [(config.EARNINGS_CONCEPTS[0], ["GS"])]
    assert asked == [(config.HISTORY_YEARS + 1, config.EARNINGS_OLD_FRAME_REFRESH_DAYS * 86400)]


def test_earnings_need_a_configured_source():
    with pytest.raises(Unavailable, match="EARNINGS_SOURCE"):
        InputService(cfg=copy_config(config, EARNINGS_SOURCE="nope")).earnings(["AAPL"], {})


def test_recent_splits_are_applied_to_filed_eps(fake_market, monkeypatch):
    """A 4-for-1 split after AAPL's latest filing: its EPS is divided by 4 (P/E stays right),
    and AAPL is looked up one by one (only those figures carry filing dates)."""
    monkeypatch.setattr(fake_market.corporate_actions, "market_splits", [
        ("AAPL", 1, 4, date.today() - timedelta(days=10)),
        ("NOPE", 10, 1, date.today() - timedelta(days=30)),                 # not in this run
    ])
    assert inputs.recent_splits()["AAPL"] == [[(date.today() - timedelta(days=10)).isoformat(), 4.0]]
    fake = source(config.EARNINGS_SOURCE)
    fake.concept_calls.clear()
    facts = inputs.earnings(["AAPL", "MSFT"], prices.bars(["AAPL", "MSFT"], 10))
    assert fake.concept_calls == [(config.EARNINGS_CONCEPTS[0], ["AAPL"])]          # current after one
    assert facts["AAPL"][0].value == 1.5                                            # 6.0 / 4
    [row] = runs.results(runs.make("pe_ratio", stock="AAPL"))["top"]
    assert row["eps"] == 1.5


def test_no_recent_splits(fake_market, monkeypatch):
    monkeypatch.setattr(fake_market.corporate_actions, "market_splits", [])
    assert inputs.recent_splits() == {}
    assert inputs.earnings(["AAPL"], {})["AAPL"]                            # filed figures as they are


def test_the_rs_reference_is_one_value_for_the_run():
    """Not per symbol: the same sorted scores, whatever the run checks."""
    class Strength:
        def reference(self):
            return [1.0, 2.0]

        def check(self):
            raise ValueError("no such fund")
    service = InputService(strength=Strength())
    assert service.load("rs_reference", ["AAPL"], {}) == service.load("rs_reference", [], {}) == [1.0, 2.0]
    with pytest.raises(ValueError, match="no such fund"):                 # checked with the rest at startup
        service.check(catalog.all())
