"""data_stream.realtime: newest of IEX / delayed SIP, quotes, latest bars, snapshots."""
import pytest

import data_stream as ds
from data_stream import config, realtime
from data_stream_testing import Obj


def test_prices_pick_the_newest_feed():
    assert ds.get_price("aapl") > 0
    assert set(ds.get_prices(["AAPL", "MSFT", "NOPE"])) == {"AAPL", "MSFT"}
    trades = ds.get_last_trades("AAPL,MSFT")
    assert set(trades["source"]) == {"iex"}                         # IEX is newer than delayed SIP
    assert set(ds.get_last_trades("AAPL", source="delayed")["source"]) == {"delayed_sip"}
    assert ds.get_delayed_price("AAPL")["AAPL"] > 0


def test_unknown_symbol_says_so():
    with pytest.raises(KeyError, match="No data for 'NOPE'"):
        ds.get_price("nope")
    with pytest.raises(KeyError, match="No data"):
        ds.get_snapshot("NOPE")


def test_quotes_and_latest_bar():
    q = ds.get_quote("AAPL")
    assert q["ask"] > q["bid"] and q["mid"] == pytest.approx((q["bid"] + q["ask"]) / 2, abs=1e-4)
    assert q["spread"] == pytest.approx(0.02, abs=1e-4) and q["source"] == "iex"
    bar = ds.get_latest_bar("AAPL", source="iex")
    assert bar["close"] > 0 and "symbol" not in bar and bar["source"] == "iex"


def test_quote_without_both_sides(monkeypatch):
    t = realtime._latest("quote", "AAPL", "iex")["AAPL"][0].timestamp
    one_sided = {"AAPL": Obj(bid_price=0, ask_price=10.0, bid_size=0, ask_size=1, timestamp=t)}
    monkeypatch.setattr(config.stock_client(), "get_stock_latest_quote", lambda req: one_sided)
    q = ds.get_quote("AAPL", source="iex")
    assert q["mid"] is None and q["spread"] is None


def test_paid_plan_uses_sip_only(monkeypatch):
    monkeypatch.setattr(config, "IS_PAID", True)
    assert set(ds.get_last_trades("AAPL")["source"]) == {"sip"}
    snap = ds.get_snapshot("AAPL")
    assert snap["price_source"] == "sip" and snap["volume"] > 0


def test_snapshot_fields():
    snap = ds.get_snapshot("AAPL")
    assert snap["price_source"] == "iex" and snap["prev_close"] > 0
    assert snap["change"] == pytest.approx(snap["price"] - snap["prev_close"], abs=1e-3)
    table = ds.get_snapshots(["AAPL", "MSFT", "NOPE"])
    assert list(table.index) == ["AAPL", "MSFT"]


def test_snapshot_with_missing_pieces(monkeypatch):
    client = config.stock_client()
    real = client.get_stock_snapshot

    def partial(req):
        out = real(req)
        if req.feed.value == "iex":                               # live feed: no data at all
            return {}
        snap = out["AAPL"]
        snap.latest_trade = snap.latest_quote = snap.minute_bar = None
        snap.previous_daily_bar = None
        return out
    monkeypatch.setattr(client, "get_stock_snapshot", partial)
    snap = ds.get_snapshot("AAPL")
    assert snap["price"] is None and snap["change"] is None and snap["bid"] is None
    assert snap["minute_close"] is None and snap["price_source"] is None and snap["open"] > 0

    def no_day(req):
        out = real(req)
        for s in out.values():
            s.daily_bar = None
        return out
    monkeypatch.setattr(client, "get_stock_snapshot", no_day)
    assert ds.get_snapshot("AAPL")["open"] is None
