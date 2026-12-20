"""
The RS reference (strength_service.py): every RS_REFERENCE_FUND company's 12-month strength,
sorted, kept in storage for RS_REFERENCE_SECONDS. Built with fake targets and prices.
"""
import types
from datetime import date, timedelta

import pytest

from backend.core import config as site
from backend.core.errors import MarketNotSetUp, UpstreamError
from backend.features.algorithms import config
from backend.features.algorithms.algorithms import Bar, PriceSeries
from backend.features.algorithms.algorithms.trend_template import YEAR, rs_score
from backend.features.algorithms.strength_service import StrengthService, strength
from fakes import copy_config

FUND = types.SimpleNamespace(kind="fund", symbol="SPY", available=True)


def bars(start, end, n=YEAR + 1):
    return PriceSeries.of(Bar(date(2024, 1, 1) + timedelta(days=i), c, c, c, c, 1e6)
                          for i, c in enumerate(start + (end - start) * i / n for i in range(n)))


class Targets:
    def __init__(self, fund=FUND):
        self.fund = fund

    def find(self, symbol):
        return self.fund if self.fund and symbol == self.fund.symbol else None

    def require(self, fund):
        assert fund == self.fund.symbol
        return self.fund

    def members(self, target):
        return {"UP": {}, "FLAT": {}, "NEW": {}}


class Prices:
    def __init__(self):
        self.asked = []

    def bars(self, symbols, days):
        self.asked.append((symbols, days))
        return {"UP": bars(50, 150), "FLAT": bars(100, 100), "NEW": bars(10, 20, n=30)}


def service(prices=None, **cfg):
    return StrengthService(targets=Targets(), prices=prices or Prices(), cfg=copy_config(config, **cfg))


def test_the_reference_is_every_member_scored_and_sorted():
    fake = Prices()
    got = service(fake).reference()
    assert got == sorted([rs_score(bars(50, 150).close), 0.0])      # NEW: too young to score
    assert fake.asked == [(["UP", "FLAT", "NEW"], config.TT_LOOKBACK_DAYS)]


def test_it_is_kept_and_reused_then_rebuilt_once_old():
    fake = Prices()
    first = service(fake).reference()
    assert service(fake).reference() == first and len(fake.asked) == 1       # shared through storage
    service(fake, RS_REFERENCE_SECONDS=0).reference()                           # too old: built again
    assert len(fake.asked) == 2


def test_each_fund_has_its_own_reference():
    fake = Prices()
    service(fake).reference()
    StrengthService(targets=Targets(types.SimpleNamespace(**{**vars(FUND), "symbol": "DIA"})), prices=fake,
                    cfg=copy_config(config, RS_REFERENCE_FUND="DIA")).reference()
    assert len(fake.asked) == 2


@pytest.mark.parametrize("fund", [None, types.SimpleNamespace(kind="stock", symbol="SPY", available=True),
                                  types.SimpleNamespace(kind="fund", symbol="SPY", available=False)])
def test_check_needs_a_fund_with_holdings(fund):
    with pytest.raises(ValueError, match="RS_REFERENCE_FUND 'SPY' isn't a fund"):
        StrengthService(targets=Targets(fund), prices=Prices(), cfg=config).check()


class Unreachable(Targets):
    """Targets before the symbol list can load: market data can't answer (`error`)."""

    def __init__(self, error):
        super().__init__()
        self.error = error

    def find(self, symbol):
        raise self.error


@pytest.mark.parametrize("error", [MarketNotSetUp(site.MARKET_TEXTS["no_keys"]),
                                   UpstreamError(site.MARKET_TEXTS["failed"])])
def test_check_is_skipped_without_market_data_so_the_app_still_starts(error, caplog):
    StrengthService(targets=Unreachable(error), prices=Prices(), cfg=config).check()
    assert f"Skipped checking RS_REFERENCE_FUND 'SPY': {error}" in caplog.text


def test_the_shipped_reference_fund_is_fine():
    strength.check()
    reference = strength.reference()
    assert reference and reference == sorted(reference)
