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
from backend.features.algorithms.price_service import prices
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
    fake.bulk_calls.clear(), fake.company_calls.clear()
    facts = inputs.load("earnings", ["AAPL", "TSLA", "GS", "XOM", "ZZZZ"], {})
    assert fake.bulk_calls == [["AAPL", "TSLA", "GS", "XOM", "ZZZZ"]]
    assert fake.company_calls == [["GS", "XOM", "ZZZZ"]]                 # missing or out of date only
    assert set(facts) == {"AAPL", "TSLA", "GS", "XOM"}
    assert facts["XOM"][0] == facts["XOM"][1]                            # per-company figures first
    assert all(isinstance(f, EpsFact) for fs in facts.values() for f in fs)   # sources' Facts -> EpsFacts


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
    fake.company_calls.clear()
    facts = inputs.earnings(["AAPL", "MSFT"], prices.daily_bars(["AAPL", "MSFT"], 10))
    assert fake.company_calls == [["AAPL"]] and facts["AAPL"][0].value == 1.5   # 6.0 / 4
    [row] = runs.results(runs.make("pe_ratio", stock="AAPL"))["ranked"]
    assert row["metrics"]["eps"] == 1.5


def test_no_recent_splits(fake_market, monkeypatch):
    monkeypatch.setattr(fake_market.corporate_actions, "market_splits", [])
    assert inputs.recent_splits() == {}
    assert inputs.earnings(["AAPL"], {})["AAPL"]                            # filed figures as they are
