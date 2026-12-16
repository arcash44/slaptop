"""
Funds feature: config-driven toggle funds, labels, holdings and their summary, fund search,
one URL per fund, today's movers, pages and API.

Unit tests build a FundsService with their own settings and fake sources (fund()); the
end-to-end tests go through the app client.
"""
import json
import re
import threading
import types
from dataclasses import replace
from datetime import datetime

import pytest
from markupsafe import escape

from backend.core import clock
from backend.core.errors import UnknownSymbol, UpstreamError
from backend.core.storage import storage
from backend.features.algorithms.config import DEFAULT_ALGORITHM
from backend.features.funds import config
from backend.features.funds.movers_service import MoversService, movers
from backend.features.funds.service import Fund, FundsService, funds
from backend.features.funds.view_service import FundViewService, views
from backend.sources import Holding, HoldingsSnapshot, market
from fakes import CashOnlyHoldings, FakeHoldingsSource, copy_config, data_texts, freeze_market_time, main_html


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
    assert funds.stand_in("qqq").symbol == "QNDX" and funds.stand_in("VOO").symbol == "SPY"
    assert funds.stand_in("ONEQ").symbol == "SPYG"                       # no SPDR tracks the Composite
    assert funds.stand_in("SOXX").symbol == "XSD" and funds.stand_in("SPY") is None
    assert funds.stand_in("IWM").symbol == "SPSM" and funds.stand_in("IWM").label == "Small caps (S&P 600)"
    assert funds.stands_in_for("spy") == ("VOO", "IVV", "SPLG") and funds.stands_in_for("DIA") == ()
    covered = set(config.FUNDS) | {s for v in config.STAND_INS.values() for s in v}
    assert {"SPY", "DIA", "VOO", "QQQ", "ONEQ", "SOXX", "VTI"} <= covered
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
    assert funds.supported_examples() == "SPDR funds (SPY, DIA, QNDX, ...)"
    assert fund_service(FUNDS=["QQQ"]).supported_examples() == "SPDR funds"


def test_the_source_lookup_decides_what_is_available():
    """Built with a source lookup that knows no fund source, nothing can be loaded."""
    bare = FundsService(source={}.get)
    assert not bare.resolve("SPY").available
    assert replace(bare.resolve("SPY"), available=True) == funds.resolve("SPY")


# ---------------------------------------------------------------- holdings
def test_holdings_are_companies_ranked_by_weight(client):
    data = client.get("/api/v1/funds/SPY/holdings").json()
    weights = [h["weight"] for h in data["holdings"]]
    assert weights == sorted(weights, reverse=True)
    assert [h["rank"] for h in data["holdings"]] == list(range(1, data["count"] + 1))   # no gaps
    apple = next(h for h in data["holdings"] if h["symbol"] == "AAPL")
    assert apple == {"rank": 1, "symbol": "AAPL", "name": "Apple Inc.", "weight": 7.1,
                     "sector": "Information Technology"}
    assert next(h for h in data["holdings"] if h["symbol"] == "IPO")["sector"] == config.OTHER_SECTOR   # none given
    assert data["top_n"] == config.TOP_N_SUMMARY
    assert data["top_weight"] == pytest.approx(sum(weights[: config.TOP_N_SUMMARY]), abs=0.01)
    assert data["largest"] == {"symbol": "AAPL", "name": "Apple Inc.", "weight": 7.1}
    assert data["source"] == "Fake Issuer" and data["as_of"] == "2026-12-03"


def test_cash_futures_and_unlisted_holdings_are_other():
    """Not companies: not counted, ranked or in the sectors, but listed under OTHER_LABEL."""
    data = fund_service().holdings("SPY")
    assert {o["name"] for o in data["other"]} == {"Us Dollar", "S&P500 Emini Fut Dec26", "Not Listed Co"}
    assert data["other"][0] == {"symbol": "ESZ6", "name": "S&P500 Emini Fut Dec26", "weight": 0.3}   # by weight
    assert data["other_weight"] == pytest.approx(0.41) and data["count"] + len(data["other"]) == 18
    assert all(o["symbol"] not in {h["symbol"] for h in data["holdings"]} for o in data["other"])


def test_the_summary_measures_concentration_and_sectors():
    data = fund_service().holdings("SPY")
    company_weight = sum(h["weight"] for h in data["holdings"])
    assert sum(s["weight"] for s in data["sectors"]) == pytest.approx(company_weight, abs=0.05)
    assert sum(s["count"] for s in data["sectors"]) == data["count"]
    assert data["sectors"][0] == {"name": "Information Technology", "weight": 19.8, "count": 3}
    assert 1 < data["effective_holdings"] < data["count"]                # top-heavy: fewer than 15
    xlk = fund_service().holdings("XLK")
    assert xlk["effective_holdings"] == pytest.approx(2.99, abs=0.01) and len(xlk["sectors"]) == 1


# ---------------------------------------------------------------- sectors
class Files(FakeHoldingsSource):
    """The fake issuer with some funds' files replaced: {fund: [Holding]}."""

    def __init__(self, files):
        super().__init__()
        self.files = files

    def download(self, fund_symbol):
        if fund_symbol not in self.files:
            return super().download(fund_symbol)
        self.asked.append(fund_symbol)
        return HoldingsSnapshot(fund_symbol, "2026-12-03", self.name, "", self.files[fund_symbol])


def sectors_of(data: dict) -> dict:
    return {h["symbol"]: h["sector"] for h in data["holdings"]}


def test_holdings_take_their_sector_from_the_sector_fund_they_are_in():
    """State Street's files give no sectors today: each company's comes from SECTOR_FUNDS."""
    got = sectors_of(fund_service().holdings("SPY"))
    assert got["AAPL"] == got["NVDA"] == "Information Technology"                 # XLK
    assert (got["JPM"], got["XOM"], got["CAT"], got["TSLA"], got["META"]) == (
        "Financials", "Energy", "Industrials", "Consumer Discretionary", "Communication Services")
    assert got["IPO"] == config.OTHER_SECTOR                                     # in none of them


def test_the_issuers_own_sector_wins_over_the_lookup():
    given = Files({"SPY": [Holding("AAPL", "Apple Inc.", 7.0, "Technology Hardware"),
                           Holding("MSFT", "Microsoft Corp", 6.0)]})
    got = sectors_of(fund_service(given).holdings("SPY"))
    assert got == {"AAPL": "Technology Hardware", "MSFT": "Information Technology"}


def test_mid_caps_borrow_the_sector_mdys_own_file_gives():
    """SPTM's rows have no sectors; MDY's do, so its companies get theirs everywhere. A company
    in a sector fund too keeps the sector fund's name (first in order)."""
    files = Files({"MDY": [Holding("IPO", "Brand New Listing", 1.0, "Industrials"),
                           Holding("AAPL", "Apple Inc.", 1.0, "Something Else")],
                   "SPTM": [Holding("AAPL", "Apple Inc.", 6.0), Holding("IPO", "Brand New Listing", 0.1),
                            Holding("ROST", "Ross Stores", 0.1)]})
    got = sectors_of(fund_service(files).holdings("SPTM"))
    assert got == {"AAPL": "Information Technology", "IPO": "Industrials", "ROST": "Consumer Discretionary"}


def test_small_caps_stay_other_so_their_fund_shows_no_sector_buttons():
    """Accepted by the owner (2026-12-15): nothing free covers the S&P 600, so an SPSM-like fund
    has one sector, "Other", and funds.js shows no sector row (under 2 sectors)."""
    small = Files({"SPSM": [Holding("IPO", "Brand New Listing", 0.5), Holding("ZZZZ", "Not Listed Co", 0.4)]})
    data = fund_service(small).holdings("SPSM")
    assert data["sectors"] == [{"name": config.OTHER_SECTOR, "weight": 0.5, "count": 1}]


def test_a_sector_fund_that_fails_leaves_just_its_companies_other(caplog):
    source = FakeHoldingsSource()
    source.failing = {"XLF"}                                          # no copy kept either
    with caplog.at_level("WARNING"):
        data = fund_service(source).holdings("SPY")
    got = sectors_of(data)
    assert got["JPM"] == got["GS"] == config.OTHER_SECTOR and got["AAPL"] == "Information Technology"
    assert "Sectors from XLF unavailable" in caplog.text and data["count"] == 15


def test_each_sector_funds_sectors_are_cached_and_a_failed_one_is_asked_again():
    source = FakeHoldingsSource()
    source.failing = {"XLF"}
    service = fund_service(source)
    service.holdings("SPY")
    asked = list(source.asked)
    assert sorted(set(asked)) == sorted({"SPY", "XLF", *config.SECTOR_FUNDS, *config.SECTOR_GIVING_FUNDS})
    source.failing = set()
    service.holdings.cache_clear()
    again = service.holdings("SPY")
    assert source.asked[len(asked):] == ["XLF"]                       # only the failed one again
    assert sectors_of(again)["JPM"] == "Financials"


def test_the_sector_funds_load_at_once():
    """Every sector fund's download is in flight together: one slow one doesn't hold up the
    rest (each waits here until all of them have started)."""
    class AllAtOnce(FakeHoldingsSource):
        def __init__(self, count):
            super().__init__()
            self.together = threading.Barrier(count, timeout=5)

        def download(self, fund_symbol):
            self.together.wait()
            return super().download(fund_symbol)

    service = fund_service(AllAtOnce(len(config.SECTOR_FUNDS) + len(config.SECTOR_GIVING_FUNDS)))
    got = service.sector_lookup()
    assert got["AAPL"] == "Information Technology" and got["JPM"] == "Financials"


def test_the_precompute_loads_every_sector_fund():
    from backend.features.funds import feature
    assert feature.jobs == [funds.warm_sectors]
    source = FakeHoldingsSource()
    fund_service(source).warm_sectors()
    assert sorted(source.asked) == sorted({*config.SECTOR_FUNDS, *config.SECTOR_GIVING_FUNDS})


def test_a_failed_sector_fund_fails_the_precompute_after_the_others_load(caplog):
    """The precompute's exit code is its alarm: a sector fund that can't load fails the job,
    though every other one is still loaded (and kept) first."""
    source = FakeHoldingsSource()
    source.failing = {"XLF"}
    total = len(config.SECTOR_FUNDS) + len(config.SECTOR_GIVING_FUNDS)
    with caplog.at_level("WARNING"), pytest.raises(RuntimeError, match=f"^1 of {total} sector funds failed: XLF$"):
        fund_service(source).warm_sectors()
    assert set(source.asked) == {*config.SECTOR_FUNDS, *config.SECTOR_GIVING_FUNDS}
    assert "Sector fund XLF failed to load" in caplog.text


def test_a_fund_with_no_companies_has_no_largest():
    data = fund_service(CashOnlyHoldings()).holdings("SPY")
    assert (data["count"], data["largest"], data["effective_holdings"], data["sectors"]) == (0, None, None, [])


def test_top_n_follows_config():
    data = fund_service(TOP_N_SUMMARY=1).holdings("SPY")
    assert data["top_n"] == 1 and data["top_weight"] == data["holdings"][0]["weight"]


def test_holdings_are_kept_in_storage():
    source = FakeHoldingsSource()
    service = fund_service(source)
    service.holdings("XLK")
    service.holdings.cache_clear()
    service.holdings("XLK")                                           # read back from storage
    assert source.asked.count("XLK") == 1 and storage().read_text("funds/v2/XLK.json")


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
    assert detail == funds.unavailable_message(funds.resolve("QQQ"))
    assert "SPDR" in detail and "closest one available: QNDX (Nasdaq-100)" in detail
    assert "closest" not in client.get("/api/v1/funds/TQQQ/holdings").json()["detail"]   # no stand-in
    assert client.get("/api/v1/funds/XSD/holdings").status_code == 502   # source failed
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


# ---------------------------------------------------------------- pages: one URL per fund
def test_typed_text_that_cant_be_a_ticker_never_reaches_a_redirect(client):
    r = client.get("/funds?fund=a%20b%26c", follow_redirects=False)
    assert r.status_code == 404 and "location" not in r.headers


@pytest.mark.parametrize("url,status,location", [
    ("/funds?fund=dia", 301, "/funds?fund=DIA"),          # canonical spelling
    ("/funds/SPY", 301, "/funds?fund=SPY"),               # a toggle fund has one page: the toggle's
    ("/funds/spy", 301, "/funds?fund=SPY"),
    ("/funds/dia", 301, "/funds?fund=DIA"),
    ("/funds?fund=XLF", 303, "/funds/XLF"),               # off the bar: its own page
    ("/funds/xlf", 301, "/funds/XLF"),
    ("/funds/search?q=dow", 303, "/funds?fund=DIA"),      # search lands on the one URL
    ("/funds?fund=spy&sector=Energy", 301, "/funds?fund=SPY&sector=Energy"),   # the sector filter
    ("/funds/SPY?sector=Energy", 301, "/funds?fund=SPY&sector=Energy"),        # is kept
    ("/funds?fund=XLF&sector=Real+Estate", 303, "/funds/XLF?sector=Real+Estate"),
    ("/funds/xlf?sector=Energy", 301, "/funds/XLF?sector=Energy"),
])
def test_every_fund_has_one_url(client, url, status, location):
    r = client.get(url, follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (status, location)


def test_only_a_chosen_fund_is_canonical(client):
    """/funds shows DEFAULT_FUND, but its URL is /funds?fund=<DEFAULT_FUND> (funds.js writes it)."""
    assert 'rel="canonical"' not in client.get("/funds").text
    assert 'rel="canonical"' in client.get(f"/funds?fund={config.DEFAULT_FUND}").text
    assert 'rel="canonical"' in client.get("/funds/XLF").text


def test_pages_that_render(client):
    assert client.get("/funds/ZZZZ").status_code == 404 and client.get("/funds?fund=ZZZZ").status_code == 404
    r = client.get("/funds/search?q=qqqqzzzzxxxx")
    assert r.status_code == 404 and "No fund matched" in r.text
    r = client.get("/funds/search?q=")
    assert r.status_code == 200 and "Type a fund name" in r.text and "data-funds" not in r.text
    assert f"<h1 class=\"page-header__title\">{config.SEARCH_TITLE}</h1>" in r.text


def test_the_toggle_page(client):
    page = client.get("/funds?fund=XLK").text
    assert 'data-selected="XLK"' in page and 'aria-selected="true"' in page and "data-funds-toggle" in page
    assert 'data-movers-api="/api/v1/funds/{symbol}/movers"' in page and "data-fund-table" in page
    assert f'data-movers-seconds="{config.MOVERS_CACHE_SECONDS}"' in page   # how often the card refreshes
    for symbol in config.FUNDS:                                            # each toggle fund's links,
        assert f'data-fund-links="{symbol}"' in page                       # all but XLK's hidden
    assert 'data-fund-links="XLK">' in page and 'data-fund-links="SPY" hidden>' in page
    assert config.OTHER_LABEL in page and config.HOLDINGS_TEXTS["loading"] in page
    assert data_texts(page) == {"holdings": config.HOLDINGS_TEXTS, "movers": config.MOVERS_TEXTS}   # funds.js's words

def test_the_holdings_panel_words_come_from_config(client):
    page = client.get("/funds?fund=XLK").text
    texts = config.HOLDINGS_TEXTS
    assert f'aria-label="{config.TOGGLE_LABEL}"' in page
    assert f'placeholder="{texts["filter"]}"' in page and texts["filter_label"] in page
    assert f'aria-label="{texts["sectors_label"]}"' in page
    assert f"<dt>{config.MOVERS_TEXTS['up']}</dt>" in page and f"<dt>{config.MOVERS_TEXTS['down']}</dt>" in page
    headers = re.findall(r'<th scope="col" class="funds__col-(\w+)">([^<]*)</th>', page)
    assert headers == list(config.HOLDINGS_COLUMNS.items())               # every column, in order
    assert f"data-columns='{json.dumps(list(config.HOLDINGS_COLUMNS))}'" in page   # funds.js fills them in this order


def test_the_holdings_columns_follow_config(client, monkeypatch):
    monkeypatch.setattr(config, "HOLDINGS_COLUMNS", {"weight": "Weight", "symbol": "Ticker"})
    page = client.get("/funds?fund=XLK").text
    headers = re.findall(r'<th scope="col" class="funds__col-(\w+)">([^<]*)</th>', page)
    assert headers == [("weight", "Weight"), ("symbol", "Ticker")]
    assert """data-columns='["weight", "symbol"]'""" in page


def test_a_fund_off_the_bar(client):
    page = client.get("/funds/XLF").text
    assert "Financial Select Sector SPDR Fund" in page and "data-funds-toggle" not in page
    assert f'href="/algorithms/{DEFAULT_ALGORITHM}?fund=XLF"' in page and "data-fund-links" not in page
    assert f"← {config.BACK_LABEL}" in page and "data-fund-table" in page


def test_a_fund_without_a_source_shows_why_and_its_stand_in(client):
    page = client.get("/funds/QQQ").text
    assert "No holdings data source is set up for QQQ yet" in page
    see = escape(config.STAND_IN_LINK.format(symbol="QNDX", label=config.FUND_LABELS["QNDX"]))
    assert f'<a href="/funds?fund=QNDX">{see}</a>' in page
    assert "data-fund-table" not in page and "data-holdings-api" not in page    # no API request
    assert f'href="/algorithms/{DEFAULT_ALGORITHM}?fund=QQQ"' not in page                   # nothing to run on
    assert "closest" not in client.get("/funds/TQQQ").text and "See " not in main_html(client.get("/funds/TQQQ").text)


def test_other_pages_link_to_a_funds_one_url(app):
    request = types.SimpleNamespace(app=app)
    assert views.link(request, "dia") == ("/funds?fund=DIA", "See what's in DIA")
    assert views.link(request, "XLF") == ("/funds/XLF", "See what's in XLF")
    assert views.link(request, "AAPL") is None


def test_with_no_toggle_funds_the_page_is_empty_not_broken(app):
    bare = FundViewService(funds=fund_service(FUNDS=[]), cfg=copy_config(config, FUNDS=[]))
    page = bare.funds_page(types.SimpleNamespace(app=app), "")
    assert page.context["fund"] is None and page.context["toggle"] == [] and not page.context["message"]


# ---------------------------------------------------------------- today's move
def snapshots(changes, traded_on=None):
    """Snapshots as MarketData.snapshots returns them: {symbol: {change_pct, price_time, ...}}."""
    when = f"{traded_on or clock.market_today().isoformat()}T10:30:00-05:00"
    return {s: {"change_pct": change, "price_time": when} for s, change in changes.items()}


class Prices:
    """A fake MarketData for movers: the snapshots it's given, and what it was asked for; and the
    market's clock: open, or closed since `closed_at` until `next_open` (New York, ISO)."""
    def __init__(self, rows, delayed=True, is_open=True, closed_at="2026-11-27T13:00:00-05:00",
                 next_open="2026-11-30T09:30:00-05:00"):
        self.rows, self.delayed, self.asked = rows, delayed, []
        self.delay_minutes = 15 if delayed else 0
        self.is_open, self.closed_at, self.next_open = is_open, closed_at, next_open

    def snapshots(self, symbols, max_age):
        self.asked.append((symbols, max_age))
        return {s: self.rows[s] for s in symbols if s in self.rows}

    def clock(self):
        return {"is_open": self.is_open, "next_open": self.next_open, "next_close": ""}

    def last_close(self):
        return datetime.fromisoformat(self.closed_at)


def mover_service(prices, scope, **changes):
    service = MoversService(funds=fund_service(scope=scope), market=prices, cfg=copy_config(config, **changes))
    service.cache_scope = scope
    return service


def test_movers_add_up_each_holdings_weight_times_its_move():
    prices = Prices(snapshots({"NVDA": 3.0, "MSFT": -1.0, "AAPL": None}))
    data = mover_service(prices, "xlk").movers("XLK")
    assert prices.asked == [(["NVDA", "AAPL", "MSFT"], config.MOVERS_CACHE_SECONDS)]   # the largest, at once
    assert data["up"] == [{"symbol": "NVDA", "name": "NVIDIA Corporation", "weight": 14.0,
                           "change_pct": 3.0, "points": 0.42}]
    assert [d["symbol"] for d in data["down"]] == ["MSFT"] and data["down"][0]["points"] == -0.12
    assert data["move_pct"] == 0.3 and data["covered_weight"] == 26.0       # AAPL's move unknown: left out
    assert data["session"] == "today" and data["delayed"] is True and data["fund"]["symbol"] == "XLK"


def test_movers_settings_and_sessions():
    prices = Prices(snapshots({s: 1.0 for s in ("AAPL", "MSFT", "NVDA", "AMZN")}, traded_on="2020-01-02"),
                    delayed=False)
    data = mover_service(prices, "spy", MOVERS_HOLDINGS=4, MOVERS_SHOWN=2).movers("SPY")
    assert prices.asked[0][0] == ["AAPL", "MSFT", "NVDA", "AMZN"]           # MOVERS_HOLDINGS largest
    assert [u["symbol"] for u in data["up"]] == ["AAPL", "MSFT"] and data["down"] == []   # MOVERS_SHOWN
    assert data["session"] == "last" and data["delayed"] is False           # no trade today: closed


def test_movers_are_reused_for_a_minute():
    prices = Prices(snapshots({"NVDA": 1.0}))
    service = mover_service(prices, "cached")
    assert service.movers("XLK") == service.movers("XLK") and len(prices.asked) == 1


def test_movers_with_no_prices_or_no_companies():
    data = mover_service(Prices(snapshots({})), "none").movers("XLK")
    assert (data["up"], data["down"], data["move_pct"], data["session"]) == ([], [], 0, "last")

    prices = Prices(snapshots({}))
    empty = MoversService(funds=fund_service(CashOnlyHoldings(), scope="cash"), market=prices)
    empty.cache_scope = "cash"
    data = empty.movers("SPY")
    assert prices.asked == []                                               # nothing to ask for
    assert {k: data[k] for k in ("session", "covered_weight", "move_pct", "up", "down")} == {
        "session": "last", "covered_weight": 0, "move_pct": 0, "up": [], "down": []}


def test_indexes_are_the_index_funds_moves_in_order():
    """INDEX_FUNDS' moves in order, named by FUND_LABELS; a fund without a previous close is left
    out; asked for at once and reused for every visitor."""
    prices = Prices(snapshots({"QQQ": -0.5, "DIA": 0.3, "SPY": None}))      # SPY: no previous close
    service = mover_service(prices, "indexes")
    data = service.indexes()
    assert data["quotes"] == [{"symbol": "DIA", "name": config.FUND_LABELS["DIA"], "change_pct": 0.3},
                              {"symbol": "QQQ", "name": config.FUND_LABELS["QQQ"], "change_pct": -0.5}]
    assert data["session"] == "today" and data["delayed"] is True
    assert prices.asked == [(config.INDEX_FUNDS, config.INDEX_REFRESH_SECONDS)]   # at once
    service.indexes()
    assert len(prices.asked) == 1                                           # reused for every visitor


def test_indexes_say_when_the_market_is_closed():
    prices = Prices(snapshots({"DIA": 0.3, "SPY": 0.1}, traded_on="2020-01-02"), delayed=False)
    data = mover_service(prices, "closed").indexes()
    assert data["session"] == "last" and data["delayed"] is False           # no trade today: closed


# After Friday's early close (1 pm, Thanksgiving week), the next open is Monday 9:30.
@pytest.mark.parametrize("now,delayed,refresh_in", [
    ("2026-11-27 13:10", True, None),                 # free plan: closing prices still arriving
    ("2026-11-27 13:19", True, None),                 # ...until the 15-minute delay + the margin
    ("2026-11-27 13:30", True, 68 * 3600),            # settled: wait for Monday's open
    ("2026-11-27 13:04", False, None),                # paid plan: no delay, just the margin
    ("2026-11-27 13:06", False, 68 * 3600 + 24 * 60),
    ("2026-11-30 09:30:30", True, None),              # the cached clock is behind the open: keep asking
])
def test_answers_say_when_asking_again_is_worth_it(monkeypatch, now, delayed, refresh_in):
    freeze_market_time(monkeypatch, now)
    prices = Prices(snapshots({"DIA": 0.3, "NVDA": 1.0}), delayed=delayed, is_open=False)
    service = mover_service(prices, f"refresh-{now}-{delayed}")
    assert service.indexes()["refresh_in"] == refresh_in
    assert service.movers("XLK")["refresh_in"] == refresh_in


def test_while_the_market_is_open_pages_keep_asking():
    assert mover_service(Prices(snapshots({"DIA": 0.3})), "open").indexes()["refresh_in"] is None


def test_the_settle_margin_follows_config(monkeypatch):
    freeze_market_time(monkeypatch, "2026-11-27 13:30")
    prices = Prices(snapshots({"DIA": 0.3}), is_open=False)
    assert mover_service(prices, "margin", CLOSE_SETTLE_MARGIN_MINUTES=20).indexes()["refresh_in"] is None


def test_the_wait_runs_to_the_next_open_whatever_it_is(monkeypatch):
    freeze_market_time(monkeypatch, "2026-11-25 16:30")                    # Thursday is a holiday
    prices = Prices(snapshots({"DIA": 0.3}), is_open=False, closed_at="2026-11-25T16:00:00-05:00",
                    next_open="2026-11-27T09:30:00-05:00")
    assert mover_service(prices, "holiday").indexes()["refresh_in"] == 41 * 3600


def test_without_the_market_clock_pages_keep_asking(caplog):
    class NoClock(Prices):
        def clock(self):
            raise UpstreamError("Market data provider error")
    data = mover_service(NoClock(snapshots({"DIA": 0.3})), "no-clock").indexes()
    assert data["refresh_in"] is None and data["quotes"]                      # the moves still show
    assert "Market clock unavailable" in caplog.text


def test_indexes_api(client):
    data = client.get("/api/v1/funds/indexes").json()
    assert [q["symbol"] for q in data["quotes"]] == config.INDEX_FUNDS
    assert [q["name"] for q in data["quotes"]] == [config.FUND_LABELS[s] for s in config.INDEX_FUNDS]
    assert all(isinstance(q["change_pct"], float) for q in data["quotes"])
    assert data["session"] in ("today", "last") and isinstance(data["delayed"], bool)
    assert data["refresh_in"] is None or data["refresh_in"] > 0


def test_indexes_api_is_502_when_alpaca_fails(client, monkeypatch):
    class Down:
        """A market whose prices fail, as sources/market.py reports it (test_market.py)."""
        delayed = True

        def snapshots(self, symbols, max_age):
            raise UpstreamError("Market data provider error")

    monkeypatch.setattr(movers, "market", Down())
    assert client.get("/api/v1/funds/indexes").status_code == 502


def test_home_page_shows_the_index_row(client):
    """The home page's section asks the API every INDEX_REFRESH_SECONDS (core js/quotes.js), with
    its words for the row and its note."""
    home = client.get("/").text
    row = home.split('<div class="quotes"')[1].split("</div>")[0]
    assert 'data-quotes="/api/v1/funds/indexes"' in row
    assert f'data-quotes-seconds="{config.INDEX_REFRESH_SECONDS}"' in row
    assert data_texts(row, "data-texts") == config.INDEX_TEXTS
    assert f'aria-label="{escape(config.INDEX_TEXTS["label"])}"' in row
    assert '<p class="quotes__note" data-quotes-note hidden></p>' in row
    scripts = re.findall(r'<script src="/static/js/([\w-]+)\.js', home)
    assert scripts.index("market-refresh") < scripts.index("quotes")         # quotes.js uses it


def test_movers_api(client):
    data = client.get("/api/v1/funds/DIA/movers").json()
    assert data["fund"]["symbol"] == "DIA"
    assert {"up", "down", "move_pct", "session", "delayed", "refresh_in"} <= set(data)
    assert client.get("/api/v1/funds/QQQ/movers").status_code == 503       # the holdings' errors
    assert client.get("/api/v1/funds/AAPL/movers").status_code == 404
