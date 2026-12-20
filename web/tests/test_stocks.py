"""
Stocks feature: the /stock/<TICKER> page, its quote + chart API, and its service (page, quote,
chart). Unit tests build a StocksService with a fake market or settings (stock_service()); the
end-to-end tests go through the app client.
"""
import importlib
import json
import math
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
from markupsafe import escape

import data_stream as ds

from backend.core import clock
from backend.core import config as site
from backend.core.errors import BadRequest, MarketNotSetUp, TooManyRequests, UpstreamError
from backend.features.algorithms.config import DEFAULT_ALGORITHM
from backend.features.stocks import config
from backend.features.stocks.pages import render_page
from backend.features.funds.movers_service import MoversService
from backend.features.stocks.service import StocksService, price_session, stocks
from backend.sources import Company, MarketData, market
from fakes import copy_config, data_texts, filled, main_html, page_request

market_module = importlib.import_module("backend.sources.market")   # `sources.market` is the instance
ET = ZoneInfo("America/New_York")
VISITOR = "203.0.113.7"          # the visitor's address, for the per-visitor lookup limit


class Market:
    """The fake Alpaca's market, with its bars() replaced (by default: the same bars)."""

    def __init__(self, bars=market.bars):
        self.bars = bars

    def __getattr__(self, name):
        return getattr(market, name)


class Down(Market):
    """A market whose quotes fail, as sources/market.py reports it (test_market.py)."""

    def snapshots(self, symbols, max_age):
        raise UpstreamError("Market data provider error")


class NotSetUp(Market):
    """A market on a copy with no Alpaca keys yet, as core/budget.py alpaca_call reports it."""

    def snapshots(self, symbols, max_age):
        raise MarketNotSetUp(site.MARKET_TEXTS["no_keys"])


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


def test_stock_page_words_come_from_config(client):
    page = client.get("/stock/AAPL").text
    texts = config.PAGE_TEXTS
    description = texts["description"].format(name="Apple Inc.", symbol="AAPL")
    assert f'<meta name="description" content="{description}">' in page
    assert f'>{texts["today"]}</span>' in page and f'aria-label="{texts["ranges"]}"' in page
    assert f'{texts["chart"]}<span class="chart-card__range-change"' in page
    assert re.findall(r"<dt>([^<]*)</dt>", page) == [*config.QUOTE_STATS.values(), config.VOLUME_LABEL]
    assert f"<summary>{texts['table']}</summary>" in page
    assert re.findall(r"<th>([^<]*)</th>", page) == list(config.TABLE_COLUMNS.values())
    assert f"data-columns='{json.dumps(list(config.TABLE_COLUMNS))}'" in page        # stock-chart.js fills them in this order


def test_the_day_by_day_columns_follow_config(client, monkeypatch):
    monkeypatch.setattr(config, "TABLE_COLUMNS", {"close": "Close", "date": "Date"})
    page = client.get("/stock/AAPL").text
    assert re.findall(r"<th>([^<]*)</th>", page) == ["Close", "Date"]
    assert """data-columns='["close", "date"]'""" in page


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


def test_stock_page_says_market_data_isnt_connected_without_logging_a_fault(app, caplog):
    page = stock_service(NotSetUp()).page(page_request(app, "/stock/MSFT"), "MSFT", "")
    assert page.context["quote"] is None and page.context["error"] == site.MARKET_TEXTS["no_keys"]
    assert "Quote failed" not in caplog.text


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


def test_the_page_over_the_lookup_limit_shows_without_a_price(app):
    service = stock_service(NEW_LOOKUPS_PER_MINUTE=1)
    request = page_request(app, "/stock/MSFT")                 # no address: client_ip says "unknown"
    service.quote("AAPL", "unknown")                           # the visitor's one new lookup
    page = service.page(request, "MSFT", "")
    assert page.context["quote"] is None and filled(config.BUSY_TEXT, page.context["error"])
    html = render_page(request, page)
    assert html.status_code == 200 and str(escape(page.context["error"])) in html.body.decode()


# ---------------------------------------------------------------- per-visitor limit
def test_new_stock_lookups_per_visitor_are_limited_but_cached_ones_are_free(client, monkeypatch):
    monkeypatch.setattr(config, "NEW_LOOKUPS_PER_MINUTE", 2)
    assert client.get("/api/v1/stocks/AAPL/quote").status_code == 200              # new: 1
    assert client.get("/api/v1/stocks/AAPL/quote").status_code == 200              # cached: free
    assert client.get("/api/v1/stocks/AAPL/chart?range=1y").status_code == 200     # new: 2
    assert client.get("/api/v1/stocks/AAPL/chart?range=1y").status_code == 200     # cached: free
    for over in ("/api/v1/stocks/MSFT/quote", "/api/v1/stocks/AAPL/chart?range=5y"):
        r = client.get(over)
        assert r.status_code == 429 and filled(config.BUSY_TEXT, r.json()["detail"]), over
        assert 0 < int(r.headers["retry-after"]) <= 61, over        # when the visitor may come back


def test_each_visitor_has_their_own_lookup_count():
    service = stock_service(NEW_LOOKUPS_PER_MINUTE=1)
    service.quote("AAPL", "visitor-a")
    with pytest.raises(TooManyRequests):
        service.quote("MSFT", "visitor-a")
    assert service.quote("MSFT", "visitor-b")["symbol"] == "MSFT"
    assert service.quote("AAPL", "visitor-b")["symbol"] == "AAPL"      # cached by visitor-a: free


class Busy:
    """data_stream with no room left in the Alpaca budget for quick calls."""

    def get_snapshots(self, symbols):
        raise ds.RateLimitBusy("no room")

    def __getattr__(self, name):
        return getattr(ds, name)


def test_a_busy_market_budget_is_503_on_the_api_and_the_page_still_shows(client, monkeypatch, caplog):
    monkeypatch.setattr(market, "ds", Busy())
    r = client.get("/api/v1/stocks/AAPL/quote")
    assert r.status_code == 503 and r.json()["detail"] == site.MARKET_TEXTS["busy"]
    assert r.headers["retry-after"] == str(site.ALPACA_QUICK_MAX_WAIT_SECONDS)
    page = client.get("/stock/AAPL")
    assert page.status_code == 200 and str(escape(site.MARKET_TEXTS["busy"])) in page.text
    assert str(escape(config.QUOTE_ERROR)) not in page.text
    assert "MarketBusy" not in caplog.text and "Quote failed" not in caplog.text   # expected under load


# ---------------------------------------------------------------- API
def test_quote_api(client):
    q = client.get("/api/v1/stocks/aapl/quote").json()
    assert q["symbol"] == "AAPL" and q["price"] > 0 and q["status"]
    r = client.get("/api/v1/stocks/ZZZZZZ/quote")
    assert r.status_code == 404 and r.json()["detail"] == "ZZZZZZ isn't a stock or fund we recognize."


def test_a_failed_quote_is_an_upstream_error():
    with pytest.raises(UpstreamError):
        stock_service(Down()).quote("MSFT", VISITOR)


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
    one, five = (stocks.chart("AAPL", k, VISITOR)["points"] for k in ("1y", "5y"))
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
        stock_service(Market(down)).chart("AAPL", "1d", VISITOR)


def test_ranges_and_their_canonical_spelling():
    assert stocks.range(None).key == config.DEFAULT_RANGE and stocks.range("1y").label == "1Y"
    with pytest.raises(BadRequest):
        stocks.range("10y")
    assert stocks.canonical_range("1m") == "1m"
    assert stocks.canonical_range(config.DEFAULT_RANGE) == "" and stocks.canonical_range("10y") == ""


# ---------------------------------------------------------------- chart service
def test_intraday_chart_keeps_session_bars_and_ends_on_the_official_close():
    data = stocks.chart("MSFT", "1d", VISITOR)
    session = stocks._recent_sessions(1)[0]
    if session["close"] <= clock.market_wall_clock():                    # session finished
        last = datetime.fromtimestamp(data["points"][-1]["time"], timezone.utc)
        assert (last.hour, last.minute) == (16, 0)
        assert data["points"][-1]["value"] == data["days"][-1]["close"]
    for p in data["points"]:
        t = datetime.fromtimestamp(p["time"], timezone.utc)
        assert (9, 30) <= (t.hour, t.minute) <= (16, 0)                  # no pre/after-market bars


def test_change_is_measured_from_the_close_before_the_range():
    data = stocks.chart("NVDA", "5d", VISITOR)
    s = data["summary"]
    assert s["start"] != data["days"][0]["open"]                           # prior close, not first open
    assert s["change"] == pytest.approx(s["end"] - s["start"], abs=1e-3)


def test_chart_edge_cases_return_an_empty_chart():
    assert stocks._chart("ZZZZ", "1y")["points"] == []                     # unlisted: no daily bars

    odd = stock_service(RANGES=config.RANGES + [config.ChartRange("odd", "Odd", "1Day", start="ten years")])
    assert odd.chart("AAPL", "odd", VISITOR)["summary"] is None                      # unknown start rule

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


def test_the_calendar_lookback_covers_every_intraday_range():
    """The shared calendar (sources/market.py) reaches back SESSIONS_LOOKBACK_DAYS: enough for
    the longest intraday range's sessions as calendar days (5 a week), plus room for holidays.
    A longer range needs a longer lookback, or its chart would quietly draw fewer sessions."""
    holidays = 10
    longest = max(r.sessions for r in config.RANGES if r.intraday)
    assert math.ceil(longest * 7 / 5) + holidays <= market_module.SESSIONS_LOOKBACK_DAYS


def test_recent_sessions_are_started_trading_days():
    longest = max(r.sessions for r in config.RANGES)
    assert len(stocks._recent_sessions(longest)) == longest               # the shared calendar reaches back far enough
    sessions = stocks._recent_sessions(3)
    assert len(sessions) == 3
    assert all(s["open"] <= clock.market_wall_clock() for s in sessions)


# ---------------------------------------------------------------- quote service
REGULAR_DAY = {"date": "2026-01-05", "open": "2026-01-05T09:30:00-05:00", "close": "2026-01-05T16:00:00-05:00"}


@pytest.mark.parametrize("hour,minute,is_open,session,expected", [
    (11, 0, True, None, "open"),                     # open: whatever the calendar says
    (8, 0, False, REGULAR_DAY, "before"),
    (12, 0, False, REGULAR_DAY, "closed"),           # the day's last price, once it has ended
    (16, 0, False, REGULAR_DAY, "after"),            # from the close on
    (17, 0, False, REGULAR_DAY, "after"),
    (17, 0, False, None, "closed"),                  # a day with no session
])
def test_price_session(hour, minute, is_open, session, expected):
    assert price_session(datetime(2026, 1, 5, hour, minute, tzinfo=ET), is_open, session) == expected


class Calendar(Market):
    """The fake market on Black Friday 2026 (closes at 1 pm), on a plan `delay` minutes late."""

    def __init__(self, delay=15):
        super().__init__()
        self.delay = delay

    def sessions(self, day):
        return [{"date": "2026-11-27", "open": "2026-11-27T09:30:00-05:00", "close": "2026-11-27T13:00:00-05:00"}]

    @property
    def delay_minutes(self):
        return self.delay


@pytest.mark.parametrize("hour,minute,is_open,source,expected", [
    (11, 0, True, "iex", "Live · IEX"),
    (12, 0, False, "sip", "At close"),               # a feed with no words: the session's alone
    (14, 30, False, "delayed_sip", "After hours · delayed 15 min"),   # after the early close
    (8, 0, False, None, "Pre-market"),
])
def test_price_status_words(hour, minute, is_open, source, expected):
    status = stock_service(Calendar())._price_status(datetime(2026, 11, 27, hour, minute, tzinfo=ET), source, is_open)
    assert status == expected


def test_price_status_fills_in_the_plans_delay_and_needs_a_time():
    service = stock_service(Calendar(delay=20))
    assert service._price_status(datetime(2026, 11, 27, 17, 0, tzinfo=ET), "delayed_sip", False) == (
        "After hours · delayed 20 min")
    assert service._price_status(None, "iex", True) == ""


def test_quote_handles_a_missing_price_time():
    class NoTime(Market):
        def snapshots(self, symbols, max_age):
            row = market.snapshots(["AAPL"], max_age)["AAPL"]
            return {"NEWCO": {**row, "price": 10.0, "change": None, "price_time": None}}
    newco = Company("NEWCO", "New Co", "New Co Common Stock", None, False)
    q = stock_service(NoTime())._quote(newco)
    assert (q["symbol"], q["name"], q["exchange"]) == ("NEWCO", "New Co", None)
    assert q["price"] == 10.0 and q["change"] is None and q["price_time"] is None and q["status"] == ""


def test_a_listed_ticker_alpaca_has_no_price_for_is_an_upstream_error():
    class NoPrice(Market):
        def snapshots(self, symbols, max_age):
            return {}                                   # sources/market.py leaves unknown ones out
    with pytest.raises(UpstreamError, match=site.MARKET_TEXTS["failed"]):
        stock_service(NoPrice()).quote("AAPL", VISITOR)


class Counting(Market):
    """The fake Alpaca's market through a MarketData of its own, counting snapshot and clock calls."""

    def __init__(self):
        super().__init__()
        self.alpaca = CountingAlpaca()
        self.shared = MarketData(client=self.alpaca)

    def snapshots(self, symbols, max_age):
        return self.shared.snapshots(symbols, max_age)

    def clock(self):
        return self.shared.clock()

    def session_closed(self, day):
        return self.shared.session_closed(day)


class CountingAlpaca:
    """data_stream, counting the snapshot requests and clock calls that reach it."""

    def __init__(self):
        self.snapshot_calls, self.clock_calls = 0, 0

    def get_snapshots(self, symbols):
        self.snapshot_calls += 1
        return ds.get_snapshots(symbols)

    def get_clock(self):
        self.clock_calls += 1
        return ds.get_clock()

    def __getattr__(self, name):
        return getattr(ds, name)


def test_the_stock_page_and_the_movers_card_share_one_snapshot():
    alpaca = Counting()
    movers = MoversService(market=alpaca)
    movers.cache_scope = "test"
    movers.movers("XLK")                                       # holds AAPL
    quote = stock_service(alpaca).quote("AAPL", VISITOR)
    assert quote["price"] > 0 and alpaca.alpaca.snapshot_calls == 1


def test_one_market_clock_serves_the_quote_and_the_session():
    alpaca = Counting()
    stock_service(alpaca).quote("AAPL", VISITOR)
    alpaca.session_closed(clock.market_today())
    assert alpaca.alpaca.clock_calls == 1
