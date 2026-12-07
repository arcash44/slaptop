"""Funds feature: config-driven toggle funds, holdings, fund search, pages/API."""
import pytest

from backend.core.errors import NotFound
from backend.core.storage import storage
from backend.features.funds import config, service
from backend.sources import get_source


# ---------------------------------------------------------------- config-driven toggle
def test_toggle_funds_follow_config(client):
    funds = client.get("/api/v1/funds").json()["funds"]
    assert [f["symbol"] for f in funds] == [t.symbol for t in config.FUNDS]
    assert [f["label"] for f in funds] == [t.label for t in config.FUNDS]
    assert [f["available"] for f in funds] == [f["source"] == "ssga" for f in funds]
    page = client.get("/funds").text
    assert all(t.label.replace("&", "&amp;") in page for t in config.FUNDS)
    assert f'data-selected="{config.DEFAULT_FUND}"' in page


def test_tab_overrides_and_missing_symbols(monkeypatch):
    monkeypatch.setattr(config, "FUNDS", [
        config.Tab("SPY", "Big", sublabel="S", name="Custom Name", issuer="Custom Issuer"),
        config.Tab("NOPE", "Not listed"),
    ])
    monkeypatch.setattr(config, "DEFAULT_FUND", "NOPE")
    funds = service.list_funds()
    assert [(f["symbol"], f["name"], f["issuer"], f["sublabel"]) for f in funds] == \
        [("SPY", "Custom Name", "Custom Issuer", "S")]
    assert service.default_fund().symbol == "SPY"                     # falls back to the first tab
    monkeypatch.setattr(config, "FUNDS", [])
    assert service.default_fund() is None


def test_stand_ins_for_funds_without_a_source():
    """One STAND_INS table for the whole site (the algorithms page uses it too)."""
    assert service.stand_in("qqq").symbol == "SPYG" and service.stand_in("VOO").symbol == "SPY"
    assert service.stand_in("SOXX").symbol == "XSD" and service.stand_in("SPY") is None
    assert service.stands_in_for("spy") == ("VOO", "IVV", "SPLG") and service.stands_in_for("DIA") == ()
    covered = {t.symbol for t in config.FUNDS} | {s for v in config.STAND_INS.values() for s in v}
    assert {"SPY", "DIA", "VOO", "QQQ", "ONEQ", "SOXX", "VTI", "IWM"} <= covered
    assert config.DEFAULT_FUND in {t.symbol for t in config.FUNDS}
    for key in config.STAND_INS:                                         # every stand-in can be loaded
        fund = service.resolve_fund(key)                                 # (if the fake market lists it)
        assert fund is None or service.has_holdings(fund), key
    assert not service.has_holdings(None) and not service.has_holdings(service.resolve_fund("QQQ"))


def test_resolve_fund():
    assert service.resolve_fund("xlk").symbol == "XLK"                # any fund, not just tabs
    assert service.resolve_fund("XLK").source == "ssga"             # SPDR -> State Street source
    assert service.resolve_fund("QQQ").source is None
    assert service.resolve_fund("AAPL") is None                       # a stock, not a fund
    assert service.resolve_fund("ZZZZ") is None
    assert service.get_fund("XLF") is None                            # not a toggle fund
    assert service.supported_issuers() == ["SPDR"]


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


def test_holdings_are_kept_in_storage(fake_market):
    source = get_source("ssga")
    service.get_holdings("XLK")
    calls = source.calls
    service.get_holdings.cache_clear()
    service.get_holdings("XLK")                                       # read back from storage
    assert source.calls == calls and storage().read_text("funds/XLK.json")


def test_a_failed_refresh_serves_the_last_copy_marked_stale(fake_market, monkeypatch):
    source = get_source("ssga")
    assert service.get_holdings("XLK")["stale"] is False
    service.get_holdings.cache_clear()
    monkeypatch.setattr(config, "HOLDINGS_REFRESH_HOURS", 0)           # every copy is too old
    monkeypatch.setattr(source, "failing", {"XLK"})
    data = service.get_holdings("XLK")
    assert data["stale"] is True and data["count"] == 3


def test_holdings_errors(client):
    assert client.get("/api/v1/funds/QQQ/holdings").status_code == 503   # no source for Invesco
    detail = client.get("/api/v1/funds/QQQ/holdings").json()["detail"]
    assert "SPDR" in detail and "closest one available: SPYG (Large-cap growth)" in detail
    assert "closest" not in client.get("/api/v1/funds/TQQQ/holdings").json()["detail"]   # no stand-in
    assert client.get("/api/v1/funds/XLE/holdings").status_code == 502   # source failed
    assert client.get("/api/v1/funds/AAPL/holdings").status_code == 404  # not a fund
    with pytest.raises(NotFound, match="isn't a fund we recognize"):
        service.get_holdings("AAPL")


# ---------------------------------------------------------------- fund search
def test_fund_search_api(client):
    results = client.get("/api/v1/funds/search?q=spdr dow").json()["results"]
    assert results[0]["symbol"] == "DIA" and results[0]["available"]
    assert client.get("/api/v1/funds/search?q=").json()["results"] == []
    assert all(r["symbol"] != "AAPL" for r in client.get("/api/v1/funds/search?q=apple").json()["results"])


def test_featured_funds_win_ties():
    assert service.search_funds("spdr")[0]["symbol"] in {t.symbol for t in config.FUNDS}
    assert service.best_fund("qqqqzzzzxxxx") is None


def test_typed_text_that_cant_be_a_ticker_never_reaches_a_redirect(client):
    r = client.get("/funds?fund=a%20b%26c", follow_redirects=False)
    assert r.status_code == 404 and "location" not in r.headers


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
