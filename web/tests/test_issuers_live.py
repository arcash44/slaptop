"""
Live check that the fund issuers' holdings files still parse (needs a network).
Skipped by default; run with:   alpaca/.venv/bin/python -m pytest -m live
"""
from datetime import date

import pytest

from backend.sources.ssga import Ssga

pytestmark = pytest.mark.live


def test_state_street_holdings_still_parse():
    snap = Ssga().download("SPY")
    assert len(snap.holdings) > 400 and snap.as_of
    assert any(h.symbol == "AAPL" for h in snap.holdings)


def test_every_scan_fund_has_holdings():
    """Each fund the algorithms page offers (its buttons, and the stand-ins it suggests, such as
    SPSM for IWM) resolves and its holdings download."""
    from backend.features.algorithms import config
    from backend.features.algorithms.target_service import targets
    from backend.features.funds import config as funds_config
    missing = []
    for symbol in {*(s for group in config.SCAN_FUNDS.values() for s in group), *funds_config.STAND_INS}:
        fund = targets.find(symbol)
        if fund is None or not fund.available or not targets.members(fund):
            missing.append(symbol)
    assert not missing, missing


def test_every_funds_tab_has_holdings():
    """Each tab in the Funds page's toggle bar resolves and its holdings download."""
    from backend.features.funds import config
    from backend.features.funds.service import funds
    missing = [symbol for symbol in config.FUNDS
               if funds.resolve(symbol) is None or not funds.holdings(symbol)["holdings"]]
    assert not missing, missing


def test_sector_giving_funds_still_list_sectors():
    """SPTM's mid caps take their sectors from these funds' own files (MDY). State Street already
    dropped the Sector column from every other fund's file (docs/launch-readiness.md F6); if it
    drops this one too, those companies would quietly show as "Other"."""
    from backend.features.funds import config
    from backend.features.funds.service import funds
    from backend.sources import source
    for symbol in config.SECTOR_GIVING_FUNDS:
        holdings = source(funds.require(symbol).source).download(symbol).holdings
        with_sector = sum(h.weight for h in holdings if h.sector)
        assert with_sector >= 0.9 * sum(h.weight for h in holdings), symbol


def test_sec_earnings_give_a_twelve_month_eps():
    """The SEC's frames and per-company data still work for a big, regular filer.
    Needs CONTACT_USER_AGENT="<app> <email>" (skipped without it)."""
    from backend.features.algorithms import config
    from backend.features.algorithms.input_service import inputs
    from backend.features.algorithms.algorithms.earnings import ttm_eps
    from backend.settings import get_settings
    if not get_settings().contact_user_agent:
        pytest.skip("set CONTACT_USER_AGENT to check the SEC")
    facts = inputs.earnings(["AAPL", "MSFT", "JPM"], {})
    for symbol in ("AAPL", "MSFT", "JPM"):
        ttm = ttm_eps(facts[symbol])
        assert ttm and ttm.value > 0, symbol
        assert (date.today() - ttm.period_end).days <= config.EARNINGS_MAX_AGE_DAYS, symbol
