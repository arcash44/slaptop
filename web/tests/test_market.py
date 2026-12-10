"""sources/market.py: the web app's door to Alpaca market data (the fake Alpaca in tests)."""
import pandas as pd
import pytest

from backend.core.errors import NotFound, UnknownSymbol, UpstreamError
from backend.sources import Company, MarketData, market


def test_company_from_the_symbol_list():
    assert market.company("aapl") == Company("AAPL", "Apple Inc.", "Apple Inc. Common Stock", "NASDAQ", False)
    spy = market.company("SPY")
    assert spy.is_fund and spy.name == "SPDR S&P 500 ETF Trust"
    assert market.company("ZZZZZZ") is None and market.company("") is None


@pytest.mark.parametrize("kind,message", [
    ("stock", "ZZZ isn't a stock we recognize."),
    ("fund", "ZZZ isn't a fund we recognize."),
    ("stock or fund", "ZZZ isn't a stock or fund we recognize."),
])
def test_an_unknown_ticker_is_one_error_with_its_kind(kind, message):
    with pytest.raises(UnknownSymbol, match=message) as e:
        market.require_company(" zzz ", kind)
    assert isinstance(e.value, NotFound) and e.value.status_code == 404
    assert str(UnknownSymbol("zzz")) == "ZZZ isn't a stock or fund we recognize."
    assert market.require_company("msft").symbol == "MSFT"


def test_fund_search_and_alpaca_calls():
    assert market.search_funds("spdr dow", limit=3)[0]["symbol"] == "DIA"
    assert market.snapshot("AAPL")["price"] > 0 and "is_open" in market.clock()
    assert not market.trading_days(start=pd.Timestamp.now().date() - pd.Timedelta(days=10),
                                   end=pd.Timestamp.now().date()).empty
    assert not market.bars(["AAPL", "MSFT"], "1Day", start="30d").empty
    assert isinstance(market.splits(start="30d"), pd.DataFrame)


class Broken:
    """A data_stream whose every Alpaca call fails."""
    def __getattr__(self, name):
        def fail(*args, **kwargs):
            raise ConnectionError("Alpaca down")
        return fail


@pytest.mark.parametrize("call", [
    lambda m: m.snapshot("AAPL"), lambda m: m.clock(), lambda m: m.trading_days("2026-01-01", "2026-02-01"),
    lambda m: m.bars("AAPL", "1Day", "30d"), lambda m: m.splits("30d"),
])
def test_a_failed_alpaca_call_is_an_upstream_error(call):
    with pytest.raises(UpstreamError, match="Market data provider error") as e:
        call(MarketData(client=Broken()))
    assert e.value.status_code == 502 and isinstance(e.value.__cause__, ConnectionError)


def test_our_own_errors_pass_through():
    class Refusing:
        def get_snapshot(self, symbol):
            raise NotFound("not here")
    with pytest.raises(NotFound, match="not here"):
        MarketData(client=Refusing()).snapshot("AAPL")


def test_bulk_uses_data_streams_own_budget_lane():
    entered = []

    class Recording:
        def bulk(self):
            entered.append(True)
            return "lane"
    assert MarketData(client=Recording()).bulk() == "lane" and entered == [True]
