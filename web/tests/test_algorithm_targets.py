"""
What an algorithm runs on (target_service.py): a fund's companies, or one stock.
"""
import pytest

from backend.core.errors import UnknownSymbol
from backend.features.algorithms import config
from backend.features.algorithms.target_service import Target, TargetService, targets
from fakes import copy_config


def test_a_target_names_itself_for_urls_keys_and_results():
    spy = Target("fund", "SPY", "SPDR S&P 500", "State Street")
    assert spy.query == {"fund": "SPY"} and spy.key == "fund-SPY"
    assert spy.to_dict() == {"kind": "fund", "fund": {"symbol": "SPY", "name": "SPDR S&P 500", "issuer": "State Street"}}
    aapl = Target("stock", "AAPL", "Apple Inc.")
    assert aapl.query == {"stock": "AAPL"} and aapl.available
    assert aapl.to_dict() == {"kind": "stock", "stock": {"symbol": "AAPL", "name": "Apple Inc."}}


def test_find_is_the_kind_the_ticker_really_is():
    spy = targets.find("spy")
    assert (spy.kind, spy.symbol, spy.available) == ("fund", "SPY", True) and spy.issuer
    assert targets.find("qqq").available is False                           # a fund with no holdings source
    assert targets.find("aapl") == Target("stock", "AAPL", "Apple Inc.")
    assert targets.find("ZZZ") is None and targets.find("") is None


def test_asked_lets_stock_win_over_fund():
    assert targets.asked("SPY", "aapl") == ("aapl", "stock")
    assert targets.asked("spy", "") == ("spy", "fund") and targets.asked("", "") == ("", "fund")


def test_require_raises_for_the_wrong_kind_or_an_unknown_ticker():
    assert targets.require("dia").symbol == "DIA"
    assert targets.require("aapl", "stock").symbol == "AAPL"
    for symbol, kind, error in [("AAPL", "fund", "AAPL isn't a fund we recognize"),
                                ("ZZZ", "stock", "ZZZ isn't a stock we recognize"),
                                ("SPY", "stock", "SPY isn't a stock we recognize")]:   # a fund isn't a stock
        with pytest.raises(UnknownSymbol, match=error):
            targets.require(symbol, kind)


def test_search_takes_an_exact_ticker_then_the_best_name():
    assert targets.search("xlk").query == {"fund": "XLK"}
    assert targets.search("msft").query == {"stock": "MSFT"}
    assert targets.search("apple").query == {"stock": "AAPL"}
    assert targets.search("qqqqzzzzxxxx") is None and targets.search("  ") is None


def test_default_is_the_configured_fund():
    assert targets.default().query == {"fund": config.DEFAULT_FUND}
    assert TargetService(cfg=copy_config(config, DEFAULT_FUND="ZZZZ")).default() is None


def test_members_are_the_largest_listed_holdings():
    capped = TargetService(cfg=copy_config(config, MAX_TICKERS=3))
    spy = capped.members(targets.find("SPY"))
    assert list(spy) == ["AAPL", "MSFT", "NVDA"]                           # largest weights, listed only
    assert spy["AAPL"] == {"name": "Apple Inc.", "weight": 7.1}
    every = targets.members(targets.find("SPY"))
    assert "ZZZZ" not in every and "" not in every                          # not listed, cash
    assert targets.members(targets.find("AAPL")) == {"AAPL": {"name": "Apple Inc.", "weight": None}}
