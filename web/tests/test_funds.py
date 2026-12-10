"""
Funds feature: config-driven toggle funds, labels, holdings, fund search, pages/API.

Unit tests build a FundsService with their own settings and fake sources (fund()); the
end-to-end tests go through the app client.
"""
from dataclasses import replace

import pytest

from backend.core.errors import UnknownSymbol
from backend.core.storage import storage
from backend.features.funds import config
from backend.features.funds.service import Fund, FundsService, funds
from backend.sources import market
from fakes import FakeHoldingsSource, copy_config


def fund_service(source=None, scope="", **changes) -> FundsService:
    """A FundsService with a fake State Street source and some settings changed. A `scope` keeps
    its cached values apart from another service's in the same test."""
    service = FundsService(source={"ssga": source or FakeHoldingsSource()}.get,
                           cfg=copy_config(config, **changes))
    service.cache_scope = scope
    return service


# ---------------------------------------------------------------- config-driven toggle
def test_toggle_funds_follow_config(client):
    toggle = client.get("/api/v1/funds").json()["funds"]
    assert [f["symbol"] for f in toggle] == config.FUNDS
    assert [f["label"] for f in toggle] == [config.FUND_LABELS[s] for s in config.FUNDS]
    assert [f["available"] for f in toggle] == [f["source"] == "ssga" for f in toggle]
    page = client.get("/funds").text
    assert all(config.FUND_LABELS[s].replace("&", "&amp;") in page for s in config.FUNDS)
    assert f'data-selected="{config.DEFAULT_FUND}"' in page


def test_toggle_bar_skips_unlisted_funds_and_falls_back_to_the_first():
    service = fund_service(FUNDS=["SPY", "NOPE"], DEFAULT_FUND="NOPE")
    assert [f.symbol for f in service.toggle_funds()] == ["SPY"]
    assert service.default_fund().symbol == "SPY"
    assert fund_service(FUNDS=[]).default_fund() is None


def test_labels_come_from_config_else_the_fund_name():
    service = fund_service(FUND_LABELS={"SPY": "Big"})
    assert service.resolve("spy").label == "Big"
    assert service.resolve("DIA").label == service.resolve("DIA").name


def test_stand_ins_for_funds_without_a_source():
    """One STAND_INS table for the whole site (the algorithms page uses it too)."""
    assert funds.stand_in("qqq").symbol == "SPYG" and funds.stand_in("VOO").symbol == "SPY"
    assert funds.stand_in("SOXX").symbol == "XSD" and funds.stand_in("SPY") is None
    assert funds.stands_in_for("spy") == ("VOO", "IVV", "SPLG") and funds.stands_in_for("DIA") == ()
    covered = set(config.FUNDS) | {s for v in config.STAND_INS.values() for s in v}
    assert {"SPY", "DIA", "VOO", "QQQ", "ONEQ", "SOXX", "VTI", "IWM"} <= covered
    assert config.DEFAULT_FUND in config.FUNDS
    for key in config.STAND_INS:                                         # every stand-in can be loaded
        fund = funds.resolve(key)                                        # (if the fake market lists it)
        assert fund is None or fund.available, key
    assert not funds.resolve("QQQ").available


def test_resolve():
    assert funds.resolve("xlf") == Fund(                              # any fund, not just the toggle bar
        "XLF", "Financial Select Sector SPDR Fund", "SPDR", "ssga", available=True,  # SPDR -> State Street
        label="Financials")
    assert funds.resolve("QQQ").source is None
    assert funds.resolve("AAPL") is None                              # a stock, not a fund
    assert funds.resolve("ZZZZ") is None and funds.resolve("") is None
    assert funds.toggle_fund("XLF") is None and funds.toggle_fund("dia").symbol == "DIA"
    assert funds.require("spy").symbol == "SPY"
    with pytest.raises(UnknownSymbol, match="AAPL isn't a fund we recognize"):
        funds.require("aapl")


def test_supported_examples_name_the_issuers_and_runnable_funds():
    assert funds.supported_examples() == "SPDR funds (SPY, DIA, SPTM, ...)"
    assert fund_service(FUNDS=["QQQ"]).supported_examples() == "SPDR funds"


def test_the_source_lookup_decides_what_is_available():
    """Built with a source lookup that knows no fund source, nothing can be loaded."""
    bare = FundsService(source={}.get)
    assert not bare.resolve("SPY").available
    assert replace(bare.resolve("SPY"), available=True) == funds.resolve("SPY")


# ---------------------------------------------------------------- holdings
def test_holdings_sorted_ranked_and_linked(client):
    data = client.get("/api/v1/funds/SPY/holdings").json()
    weights = [h["weight"] for h in data["holdings"]]
    assert weights == sorted(weights, reverse=True)
    assert [h["rank"] for h in data["holdings"]] == list(range(1, data["count"] + 1))
    by_name = {h["name"]: h for h in data["holdings"]}
    assert by_name["Apple Inc."]["has_page"] and by_name["Apple Inc."]["symbol"] == "AAPL"
    assert not by_name["Not Listed Co"]["has_page"] and not by_name["Us Dollar"]["has_page"]
    assert data["top_n"] == config.TOP_N_SUMMARY
    assert data["top_weight"] == pytest.approx(sum(weights[: config.TOP_N_SUMMARY]), abs=0.01)
    assert data["source"] == "Fake Issuer" and data["as_of"] == "2026-12-03"


def test_top_n_follows_config():
    data = fund_service(TOP_N_SUMMARY=1).holdings("SPY")
    assert data["top_n"] == 1 and data["top_weight"] == data["holdings"][0]["weight"]


def test_holdings_are_kept_in_storage():
    source = FakeHoldingsSource()
    service = fund_service(source)
    service.holdings("XLK")
    service.holdings.cache_clear()
    service.holdings("XLK")                                           # read back from storage
    assert source.calls == 1 and storage().read_text("funds/XLK.json")


def test_a_failed_refresh_serves_the_last_copy_marked_stale():
    source = FakeHoldingsSource()
    assert fund_service(source).holdings("XLK")["stale"] is False
    source.failing = {"XLK"}
    every_copy_too_old = fund_service(source, scope="old", HOLDINGS_REFRESH_HOURS=0)
    data = every_copy_too_old.holdings("XLK")
    assert data["stale"] is True and data["count"] == 3 and data["fund"]["available"]


def test_holdings_errors(client):
    assert client.get("/api/v1/funds/QQQ/holdings").status_code == 503   # no source for Invesco
    detail = client.get("/api/v1/funds/QQQ/holdings").json()["detail"]
    assert "SPDR" in detail and "closest one available: SPYG (Large-cap growth)" in detail
    assert "closest" not in client.get("/api/v1/funds/TQQQ/holdings").json()["detail"]   # no stand-in
    assert client.get("/api/v1/funds/XLE/holdings").status_code == 502   # source failed
    assert client.get("/api/v1/funds/AAPL/holdings").status_code == 404  # not a fund
    with pytest.raises(UnknownSymbol, match="isn't a fund we recognize"):
        funds.holdings("AAPL")


# ---------------------------------------------------------------- fund search
def test_fund_search_api(client):
    results = client.get("/api/v1/funds/search?q=spdr dow").json()["results"]
    assert results[0]["symbol"] == "DIA" and results[0]["available"]
    assert client.get("/api/v1/funds/search?q=").json()["results"] == []
    assert all(r["symbol"] != "AAPL" for r in client.get("/api/v1/funds/search?q=apple").json()["results"])


def test_featured_funds_win_ties():
    assert funds.search("spdr")[0]["symbol"] in config.FUNDS
    assert funds.best_match("qqqqzzzzxxxx") is None and funds.best_match("") is None
    assert funds.search("") == []


def test_suggestion_count_follows_config():
    assert len(fund_service(SEARCH_SUGGESTIONS=2).search("spdr")) == 2
    assert len(fund_service(scope="one", SEARCH_SUGGESTIONS=2).search("spdr", limit=1)) == 1


def test_search_uses_the_market_it_was_given():
    class OneFund:
        """A market whose fund search only ever finds XLK."""
        def search_funds(self, query, limit):
            return [{"symbol": "XLK", "display_name": "Tech", "score": 1, "match": "name"}]

        def company(self, symbol):
            return market.company(symbol)
    [hit] = FundsService(market=OneFund()).search("anything")
    assert hit["symbol"] == "XLK" and hit["exchange"] is None and hit["available"]


# ---------------------------------------------------------------- pages
def test_typed_text_that_cant_be_a_ticker_never_reaches_a_redirect(client):
    r = client.get("/funds?fund=a%20b%26c", follow_redirects=False)
    assert r.status_code == 404 and "location" not in r.headers


def test_funds_page_spellings(client):
    r = client.get("/funds?fund=dia", follow_redirects=False)                  # canonical spelling
    assert r.status_code == 301 and r.headers["location"] == "/funds?fund=DIA"
    r = client.get("/funds?fund=XLF", follow_redirects=False)                  # not on the toggle bar
    assert r.status_code == 303 and r.headers["location"] == "/funds/XLF"
    r = client.get("/funds/xlk", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "/funds/XLK"
    assert client.get("/funds/ZZZZ").status_code == 404


def test_fund_search_pages(client):
    r = client.get("/funds/search?q=dow", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/funds/DIA"
    r = client.get("/funds/search?q=qqqqzzzzxxxx")
    assert r.status_code == 404 and "No fund matched" in r.text
    r = client.get("/funds/search?q=")
    assert r.status_code == 200 and "Type a fund name" in r.text


def test_single_fund_page(client):
    page = client.get("/funds/XLK").text
    assert "Technology Select Sector SPDR Fund" in page and 'href="/algorithms/pe_ratio?fund=XLK"' in page
    qqq = client.get("/funds/QQQ").text
    assert 'href="/algorithms/pe_ratio?fund=QQQ"' not in qqq                    # no source: no algorithms link


def test_other_pages_link_to_a_funds_holdings(app):
    import types
    request = types.SimpleNamespace(app=app)
    assert funds.link(request, "dia") == ("/funds/DIA", "See what's in DIA")
    assert funds.link(request, "AAPL") is None
