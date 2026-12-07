"""Stocks feature: the /stock/<TICKER> page, its quote + chart API, and its service (quote, chart)."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from backend.features.stocks import config
from backend.features.stocks import service

ET = ZoneInfo("America/New_York")


# ---------------------------------------------------------------- page
def test_stock_page(client):
    page = client.get("/stock/AAPL")
    assert page.status_code == 200 and "Apple Inc." in page.text and 'data-range="5d"' in page.text
    assert 'href="/funds/' not in page.text.split("<main>")[1]           # not a fund: no fund links


def test_fund_stock_page_links_to_holdings_and_algorithms(client):
    page = client.get("/stock/SPY").text
    assert 'href="/funds/SPY"' in page and 'href="/algorithms/pe_ratio?fund=SPY"' in page


def test_stock_page_treats_a_name_as_a_search(client):
    r = client.get("/stock/apple", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/stock/AAPL"
    r = client.get("/stock/qqqqzzzzxxxx")
    assert r.status_code == 404 and "No stock matched" in r.text


def test_stock_page_shows_an_error_when_the_quote_fails(client, monkeypatch):
    def down(symbol):
        raise RuntimeError("provider down")
    monkeypatch.setattr(service, "get_quote_summary", down)
    page = client.get("/stock/MSFT")
    assert page.status_code == 200 and "load the latest price" in page.text


# ---------------------------------------------------------------- API
def test_quote_api(client, monkeypatch):
    q = client.get("/api/v1/stocks/aapl/quote").json()
    assert q["symbol"] == "AAPL" and q["price"] > 0 and q["status"]
    assert client.get("/api/v1/stocks/ZZZZZZ/quote").status_code == 404
    monkeypatch.setattr(service, "get_quote_summary", lambda s: 1 / 0)
    assert client.get("/api/v1/stocks/AAPL/quote").status_code == 502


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
    one, five = (service.get_chart("AAPL", k)["points"] for k in ("1y", "5y"))
    span = lambda pts: (pts[-1]["time"] - pts[0]["time"]) / 86400 / 365.25
    assert 0.95 < span(one) <= 1.0 and 4.95 < span(five) <= 5.0
    assert len(five) > 4.5 * len(one)


def test_chart_api_errors(client, monkeypatch):
    assert client.get("/api/v1/stocks/AAPL/chart?range=10y").status_code == 400
    assert client.get("/api/v1/stocks/ZZZZZZ/chart").status_code == 404
    monkeypatch.setattr(service, "get_chart", lambda s, k: 1 / 0)
    assert client.get("/api/v1/stocks/AAPL/chart?range=1d").status_code == 502


# ---------------------------------------------------------------- chart service
def test_intraday_chart_keeps_session_bars_and_ends_on_the_official_close():
    data = service.get_chart("MSFT", "1d")
    session = service.recent_sessions(1)[0]
    if session["close"] <= pd.Timestamp.now(tz=ET).tz_localize(None):    # session finished
        last = datetime.fromtimestamp(data["points"][-1]["time"], timezone.utc)
        assert (last.hour, last.minute) == (16, 0)
        assert data["points"][-1]["value"] == data["days"][-1]["close"]
    for p in data["points"]:
        t = datetime.fromtimestamp(p["time"], timezone.utc)
        assert (9, 30) <= (t.hour, t.minute) <= (16, 0)                  # no pre/after-market bars


def test_change_is_measured_from_the_close_before_the_range():
    data = service.get_chart("NVDA", "5d")
    s = data["summary"]
    assert s["start"] != data["days"][0]["open"]                           # prior close, not first open
    assert s["change"] == pytest.approx(s["end"] - s["start"], abs=1e-3)


def test_chart_edge_cases_return_an_empty_chart(monkeypatch):
    empty = lambda *a, **k: pd.DataFrame()
    assert service.get_chart("ZZZZ", "1y")["points"] == []                 # unknown: no daily bars

    monkeypatch.setitem(service.RANGES, "odd", config.ChartRange("odd", "Odd", "1Day", start="ten years"))
    assert service.get_chart("AAPL", "odd")["summary"] is None              # unknown start rule

    monkeypatch.setattr(service, "recent_sessions", lambda n: [])
    assert service.get_chart("AAPL", "1d")["points"] == []                   # no sessions yet


def test_chart_with_no_intraday_bars(monkeypatch):
    old = service.ds.get_bars
    monkeypatch.setattr(service.ds, "get_bars",
                        lambda s, tf, start, end: old(s, tf, start, end) if tf == "1Day" else pd.DataFrame())
    assert service.get_chart("AAPL", "1d")["points"] == []                  # no intraday bars


def test_intraday_bars_all_outside_sessions(monkeypatch):
    old = service.ds.get_bars

    def after_hours_only(s, tf, start, end):
        df = old(s, tf, start, end)
        if tf == "1Day":
            return df
        t = df.index.tz_localize(None)
        return df[(t.hour >= 16) | (t.hour < 9)]
    monkeypatch.setattr(service.ds, "get_bars", after_hours_only)
    assert service.get_chart("AAPL", "5d")["points"] == []


def test_inside_range_empty(monkeypatch):
    old = service.ds.get_bars
    stale = lambda s, tf, start, end: old(s, tf, start, end).iloc[:1]     # one bar, before the range
    monkeypatch.setattr(service.ds, "get_bars", stale)
    assert service.get_chart("AAPL", "1m")["points"] == []


def test_recent_sessions_are_started_trading_days():
    sessions = service.recent_sessions(3)
    assert len(sessions) == 3
    assert all(s["open"] <= pd.Timestamp.now(tz=ET).tz_localize(None) for s in sessions)


# ---------------------------------------------------------------- quote service
@pytest.mark.parametrize("hour,minute,is_open,source,expected", [
    (11, 0, True, "iex", "Live · IEX"),
    (17, 0, False, "delayed_sip", "After hours · delayed 15 min"),
    (8, 0, False, None, "Pre-market"),
    (12, 0, False, "sip", "At close"),
])
def test_price_status(hour, minute, is_open, source, expected):
    assert service.price_status(datetime(2026, 1, 5, hour, minute, tzinfo=ET), source, is_open) == expected


def test_price_status_without_a_time_and_number_cleanup():
    assert service.price_status(None, "iex", True) == ""
    assert service._num(None) is None and service._num(float("nan")) is None
    assert service._num("abc") is None and service._num("2.5") == 2.5


def test_quote_summary_handles_missing_time_and_unknown_company(monkeypatch):
    snap = {"price": 10.0, "change": None, "price_time": pd.NaT, "price_source": "iex"}
    monkeypatch.setattr(service.ds, "get_snapshot", lambda s: snap)
    monkeypatch.setattr(service.ds, "get_company", lambda s: None)
    q = service.get_quote_summary("NEWCO")
    assert q["name"] == "NEWCO" and q["price_time"] is None and q["status"] == ""
    assert service.market_clock()["next_open"]
