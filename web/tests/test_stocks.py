"""
Stocks feature: the /stock/<TICKER> page, its quote + chart API, and its service (page, quote,
chart). Unit tests build a StocksService with a fake market or settings (stock_service()); the
end-to-end tests go through the app client.
"""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
from markupsafe import escape

from backend.core import clock
from backend.core import config as site
from backend.core.errors import BadRequest, UpstreamError
from backend.features.algorithms.config import DEFAULT_ALGORITHM
from backend.features.stocks import config
from backend.features.stocks.pages import render_page
from backend.features.stocks.service import StocksService, _num, price_status, stocks
from backend.sources import Company, market
from fakes import copy_config, data_texts, main_html, page_request

ET = ZoneInfo("America/New_York")


class Market:
    """The fake Alpaca's market, with its bars() replaced (by default: the same bars)."""

    def __init__(self, bars=market.bars):
        self.bars = bars

    def __getattr__(self, name):
        return getattr(market, name)


class Down(Market):
    """A market whose quotes fail, as sources/market.py reports it (test_market.py)."""

    def snapshot(self, symbol):
        raise UpstreamError("Market data provider error")


def stock_service(market=None, **changes) -> StocksService:
    """A StocksService with a fake market and/or some settings changed, its cache its own."""
    service = StocksService(market=market or Market(), cfg=copy_config(config, **changes))
    service.cache_scope = "test"
    return service


# ---------------------------------------------------------------- page
def test_stock_page(client):
    page = client.get("/stock/AAPL")
    assert page.status_code == 200 and "Apple Inc." in page.text and 'data-range="5d"' in page.text
    assert 'href="/funds/' not in main_html(page.text)           # not a fund: no fund links
    assert data_texts(page.text) == config.CHART_TEXTS and config.CHART_TEXTS["loading"] in page.text


def test_fund_stock_page_links_to_holdings_and_algorithms(client):
    page = client.get("/stock/SPY").text
    assert 'href="/funds?fund=SPY"' in page and f'href="/algorithms/{DEFAULT_ALGORITHM}?fund=SPY"' in page


def test_stock_page_treats_a_name_as_a_search(client):
    r = client.get("/stock/apple", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/stock/AAPL"
    r = client.get("/stock/qqqqzzzzxxxx")
    none = site.NO_MATCH_TEXTS["none"].format(query="qqqqzzzzxxxx")
    assert r.status_code == 404 and str(escape(none)) in r.text


def test_stock_page_shows_an_error_when_the_quote_fails(app):
    request = page_request(app, "/stock/MSFT")
    page = stock_service(Down()).page(request, "MSFT", "")
    assert page.context["quote"] is None and page.context["error"] == config.QUOTE_ERROR
    html = render_page(request, page)
    assert html.status_code == 200 and str(escape(config.QUOTE_ERROR)) in html.body.decode()


def test_stock_page_decides_spelling_and_range(app):
    service = stock_service()
    assert service.page(page_request(app, "/stock/apple"), "apple", "") is None       # not a ticker
    odd = service.page(page_request(app, "/stock/aapl", "range=1M"), "aapl", "1M")
    assert odd.redirect.status_code == 301 and odd.redirect.headers["location"] == "/stock/AAPL?range=1m"
    page = service.page(page_request(app, "/stock/AAPL", "range=1y"), "AAPL", "1y")
    assert page.template == "stocks/stock.html" and page.context["selected_range"] == "1y"
    assert page.context["quote"]["symbol"] == "AAPL"
    default = stock_service(DEFAULT_RANGE="1y").page(page_request(app, "/stock/AAPL", "range=1y"), "AAPL", "1y")
    assert default.redirect.headers["location"] == "/stock/AAPL"                      # default left out


def test_other_pages_link_to_a_tickers_chart(app):
    request = page_request(app, "/")
    assert stocks.link(request, "brk.b") == ("/stock/BRK.B", config.LINK_TEXT.format(symbol="BRK.B"))
    assert stocks.link(request, "ZZZZZZ") is None


# ---------------------------------------------------------------- API
def test_quote_api(client):
    q = client.get("/api/v1/stocks/aapl/quote").json()
    assert q["symbol"] == "AAPL" and q["price"] > 0 and q["status"]
    r = client.get("/api/v1/stocks/ZZZZZZ/quote")
    assert r.status_code == 404 and r.json()["detail"] == "ZZZZZZ isn't a stock or fund we recognize."


def test_a_failed_quote_is_an_upstream_error():
    with pytest.raises(UpstreamError):
        stock_service(Down()).quote("MSFT")


def test_chart_api_every_range(client):
    keys = [r["key"] for r in client.get("/api/v1/stocks/chart-ranges").json()["ranges"]]
    assert keys == ["1d", "5d", "1m", "ytd", "1y", "5y"]
    for key in keys:
        data = client.get(f"/api/v1/stocks/AAPL/chart?range={key}").json()
        assert data["points"] and data["summary"], key
        times = [p["time"] for p in data["points"]]
        assert times == sorted(times) and len(set(times)) == len(times), key
        assert data["range"]["intraday"] == (key in ("1d", "5d", "1m"))
        assert data["summary"]["end"] == data["days"][-1]["close"]
    assert client.get("/api/v1/stocks/AAPL/chart").json()["range"]["key"] == "5d"   # default range


def test_year_ranges_reach_back_n_years():
    one, five = (stocks.chart("AAPL", k)["points"] for k in ("1y", "5y"))
    span = lambda pts: (pts[-1]["time"] - pts[0]["time"]) / 86400 / 365.25
    assert 0.95 < span(one) <= 1.0 and 4.95 < span(five) <= 5.0
    assert len(five) > 4.5 * len(one)


def test_chart_api_errors(client):
    r = client.get("/api/v1/stocks/AAPL/chart?range=10y")
    assert r.status_code == 400 and "Options: 1d, 5d, 1m, ytd, 1y, 5y" in r.json()["detail"]
    assert client.get("/api/v1/stocks/ZZZZZZ/chart").status_code == 404


def test_a_failed_chart_download_is_an_upstream_error():
    def down(*a, **k):
        raise UpstreamError("Market data provider error")
    with pytest.raises(UpstreamError):
        stock_service(Market(down)).chart("AAPL", "1d")


def test_ranges_and_their_canonical_spelling():
    assert stocks.range(None).key == config.DEFAULT_RANGE and stocks.range("1y").label == "1Y"
    with pytest.raises(BadRequest):
        stocks.range("10y")
    assert stocks.canonical_range("1m") == "1m"
    assert stocks.canonical_range(config.DEFAULT_RANGE) == "" and stocks.canonical_range("10y") == ""


# ---------------------------------------------------------------- chart service
def test_intraday_chart_keeps_session_bars_and_ends_on_the_official_close():
    data = stocks.chart("MSFT", "1d")
    session = stocks._recent_sessions(1)[0]
    if session["close"] <= clock.market_wall_clock():                    # session finished
        last = datetime.fromtimestamp(data["points"][-1]["time"], timezone.utc)
        assert (last.hour, last.minute) == (16, 0)
        assert data["points"][-1]["value"] == data["days"][-1]["close"]
    for p in data["points"]:
        t = datetime.fromtimestamp(p["time"], timezone.utc)
        assert (9, 30) <= (t.hour, t.minute) <= (16, 0)                  # no pre/after-market bars


def test_change_is_measured_from_the_close_before_the_range():
    data = stocks.chart("NVDA", "5d")
    s = data["summary"]
    assert s["start"] != data["days"][0]["open"]                           # prior close, not first open
    assert s["change"] == pytest.approx(s["end"] - s["start"], abs=1e-3)


def test_chart_edge_cases_return_an_empty_chart():
    assert stocks._chart("ZZZZ", "1y")["points"] == []                     # unlisted: no daily bars

    odd = stock_service(RANGES=config.RANGES + [config.ChartRange("odd", "Odd", "1Day", start="ten years")])
    assert odd.chart("AAPL", "odd")["summary"] is None                      # unknown start rule

    class BeforeTheFirstSession(StocksService):
        def _recent_sessions(self, n):
            return []
    assert BeforeTheFirstSession(cfg=copy_config(config))._chart("AAPL", "1d")["points"] == []   # no sessions yet


def test_chart_with_no_intraday_bars():
    daily_only = Market(lambda s, tf, start, end=None: market.bars(s, tf, start, end) if tf == "1Day" else pd.DataFrame())
    assert stock_service(daily_only)._chart("AAPL", "1d")["points"] == []


def test_intraday_bars_all_outside_sessions():
    def after_hours_only(s, tf, start, end=None):
        df = market.bars(s, tf, start, end)
        if tf == "1Day":
            return df
        t = df.index.tz_localize(None)
        return df[(t.hour >= 16) | (t.hour < 9)]
    assert stock_service(Market(after_hours_only))._chart("AAPL", "5d")["points"] == []


def test_inside_range_empty():
    stale = Market(lambda s, tf, start, end=None: market.bars(s, tf, start, end).iloc[:1])   # one bar, before the range
    assert stock_service(stale)._chart("AAPL", "1m")["points"] == []


def test_recent_sessions_are_started_trading_days():
    sessions = stocks._recent_sessions(3)
    assert len(sessions) == 3
    assert all(s["open"] <= clock.market_wall_clock() for s in sessions)


# ---------------------------------------------------------------- quote service
@pytest.mark.parametrize("hour,minute,is_open,source,expected", [
    (11, 0, True, "iex", "Live · IEX"),
    (17, 0, False, "delayed_sip", "After hours · delayed 15 min"),
    (8, 0, False, None, "Pre-market"),
    (12, 0, False, "sip", "At close"),
])
def test_price_status(hour, minute, is_open, source, expected):
    assert price_status(datetime(2026, 1, 5, hour, minute, tzinfo=ET), source, is_open) == expected


def test_price_status_without_a_time_and_number_cleanup():
    assert price_status(None, "iex", True) == ""
    assert _num(None) is None and _num(float("nan")) is None
    assert _num("abc") is None and _num("2.5") == 2.5


def test_quote_handles_a_missing_price_time():
    class NoTime(Market):
        def snapshot(self, symbol):
            return {"price": 10.0, "change": None, "price_time": pd.NaT, "price_source": "iex"}
    newco = Company("NEWCO", "New Co", "New Co Common Stock", None, False)
    q = stock_service(NoTime())._quote(newco)
    assert (q["symbol"], q["name"], q["exchange"]) == ("NEWCO", "New Co", None)
    assert q["price"] == 10.0 and q["price_time"] is None and q["status"] == ""
    assert stocks._clock()["next_open"]
