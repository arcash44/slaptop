"""
Real-time prices: "what is it trading at right now?"

Free plan: two free feeds are combined automatically.
  IEX          real-time, but one exchange (~3% of volume), no after-hours trades
  delayed SIP  all exchanges, 15 minutes behind
For each value, the newer of the two is returned (IEX during market hours,
delayed SIP after hours). Day volume/OHLC/prev close always come from the full
market. Each result says which feed it came from, so nothing is hidden.

source= lets you force one: "best" (default), "iex", or "delayed".
On a paid plan everything is real-time SIP and `source` is ignored.

Each function costs 1 API call per feed used (2 on "best"), no matter how many
symbols you pass, so batch symbols into one call where you can.
"""
from __future__ import annotations

from typing import Dict, List

import pandas as pd
from alpaca.data.enums import DataFeed
from alpaca.data.requests import (
    StockLatestBarRequest,
    StockLatestQuoteRequest,
    StockLatestTradeRequest,
    StockSnapshotRequest,
)

from . import config
from ._utils import ET, Symbols, as_list, model_to_dict
from .config import stock_client

_SOURCE_NAME = {DataFeed.IEX: "iex", DataFeed.DELAYED_SIP: "delayed_sip", DataFeed.SIP: "sip"}


def _feeds(source: str) -> List[DataFeed]:
    if config.IS_PAID:
        return [DataFeed.SIP]
    return {"best": [DataFeed.IEX, DataFeed.DELAYED_SIP], "iex": [DataFeed.IEX],
            "delayed": [DataFeed.DELAYED_SIP]}[source]


def _latest(kind: str, symbols: Symbols, source: str) -> Dict[str, tuple]:
    """For each symbol, the newest (object, feed) across the feeds for `source`."""
    req_cls, method = {
        "trade": (StockLatestTradeRequest, stock_client().get_stock_latest_trade),
        "quote": (StockLatestQuoteRequest, stock_client().get_stock_latest_quote),
        "bar": (StockLatestBarRequest, stock_client().get_stock_latest_bar),
    }[kind]
    best: Dict[str, tuple] = {}
    for feed in _feeds(source):
        for sym, obj in method(req_cls(symbol_or_symbols=as_list(symbols), feed=feed)).items():
            if obj is not None and (sym not in best or obj.timestamp > best[sym][0].timestamp):
                best[sym] = (obj, feed)
    return best


def _one(result: dict, symbol: str):
    try:
        return result[symbol.upper()]
    except KeyError:
        raise KeyError(f"No data for {symbol.upper()!r}. Check the symbol is a valid US stock/ETF.") from None


# ---------------------------------------------------------------- prices
def get_price(symbol: str, source: str = "best") -> float:
    """Last traded price of one stock.  get_price("AAPL") -> 231.45"""
    return _one(get_prices(symbol, source), symbol)


def get_prices(symbols: Symbols, source: str = "best") -> Dict[str, float]:
    """Last traded price for several stocks.  -> {"AAPL": 231.45, "MSFT": 410.2}"""
    return {sym: t.price for sym, (t, _) in _latest("trade", symbols, source).items()}


def get_last_trades(symbols: Symbols, source: str = "best") -> pd.DataFrame:
    """Last trade per symbol with details: price, size, exchange, timestamp, source."""
    rows = {sym: {"price": t.price, "size": t.size, "exchange": t.exchange,
                  "timestamp": t.timestamp.astimezone(ET), "source": _SOURCE_NAME[f]}
            for sym, (t, f) in _latest("trade", symbols, source).items()}
    return pd.DataFrame.from_dict(rows, orient="index")


# ---------------------------------------------------------------- quotes / bars
def get_quote(symbol: str, source: str = "best") -> dict:
    """
    Current bid/ask for one stock.
    -> {"bid", "ask", "bid_size", "ask_size", "mid", "spread", "timestamp", "source"}
    """
    return _one(get_quotes(symbol, source), symbol)


def get_quotes(symbols: Symbols, source: str = "best") -> Dict[str, dict]:
    """Current bid/ask for several stocks, keyed by symbol."""
    out = {}
    for sym, (q, feed) in _latest("quote", symbols, source).items():
        bid, ask = q.bid_price, q.ask_price
        out[sym] = {
            "bid": bid, "ask": ask, "bid_size": q.bid_size, "ask_size": q.ask_size,
            "mid": round((bid + ask) / 2, 4) if bid and ask else None,
            "spread": round(ask - bid, 4) if bid and ask else None,
            "timestamp": q.timestamp.astimezone(ET), "source": _SOURCE_NAME[feed],
        }
    return out


def get_latest_bar(symbol: str, source: str = "best") -> dict:
    """Most recent 1-minute bar: open, high, low, close, volume, vwap, trade_count, timestamp, source."""
    bar, feed = _one(_latest("bar", symbol, source), symbol)
    d = model_to_dict(bar)
    d.pop("symbol", None)
    d["source"] = _SOURCE_NAME[feed]
    return d


# ---------------------------------------------------------------- snapshots
def get_snapshot(symbol: str) -> dict:
    """
    Everything about a stock right now, in one dict:
      price (+ time and source), bid/ask, today's open/high/low/close/volume/vwap,
      prev_close, change and change_pct vs previous close, latest minute bar.
    """
    df = get_snapshots(symbol)
    if symbol.upper() not in df.index:
        raise KeyError(f"No data for {symbol.upper()!r}. Check the symbol is a valid US stock/ETF.")
    return df.loc[symbol.upper()].to_dict()


def get_snapshots(symbols: Symbols) -> pd.DataFrame:
    """
    Snapshot table, one row per symbol. Good for watchlists:
        get_snapshots(["AAPL", "MSFT", "NVDA"])[["price", "change_pct", "volume"]]

    Free plan: price/bid/ask = newest of IEX (live) and delayed SIP;
    open/high/low/volume/vwap/prev_close = full market (up to 15 min old).
    Costs 2 API calls total (1 on a paid plan).
    """
    syms = as_list(symbols)
    full_feed = DataFeed.SIP if config.IS_PAID else DataFeed.DELAYED_SIP
    full = stock_client().get_stock_snapshot(StockSnapshotRequest(symbol_or_symbols=syms, feed=full_feed))
    live = {} if config.IS_PAID else stock_client().get_stock_snapshot(
        StockSnapshotRequest(symbol_or_symbols=syms, feed=DataFeed.IEX))

    def newest(a, b):
        cands = [(x, f) for x, f in ((a, DataFeed.IEX), (b, full_feed)) if x is not None]
        return max(cands, key=lambda c: c[0].timestamp) if cands else (None, None)

    rows = {}
    for sym in syms:
        f, l = full.get(sym), live.get(sym)
        if f is None and l is None:
            continue
        g = lambda snap, attr: getattr(snap, attr, None) if snap is not None else None
        trade, tfeed = newest(g(l, "latest_trade"), g(f, "latest_trade"))
        quote, _ = newest(g(l, "latest_quote"), g(f, "latest_quote"))
        minute, _ = newest(g(l, "minute_bar"), g(f, "minute_bar"))
        day = g(f, "daily_bar") or g(l, "daily_bar")
        prev = g(f, "previous_daily_bar") or g(l, "previous_daily_bar")
        price = trade.price if trade else None
        prev_close = prev.close if prev else None
        rows[sym] = {
            "price": price,
            "change": round(price - prev_close, 4) if price and prev_close else None,
            "change_pct": round((price / prev_close - 1) * 100, 3) if price and prev_close else None,
            "bid": quote.bid_price if quote else None,
            "ask": quote.ask_price if quote else None,
            "open": day.open if day else None,
            "high": day.high if day else None,
            "low": day.low if day else None,
            "close": day.close if day else None,
            "volume": day.volume if day else None,
            "vwap": day.vwap if day else None,
            "prev_close": prev_close,
            "minute_close": minute.close if minute else None,
            "minute_volume": minute.volume if minute else None,
            "price_time": trade.timestamp.astimezone(ET) if trade else None,
            "price_source": _SOURCE_NAME.get(tfeed),
        }
    return pd.DataFrame.from_dict(rows, orient="index")


def get_delayed_price(symbols: Symbols) -> Dict[str, float]:
    """Full-market (all exchanges) last price, 15 min delayed on the free plan. Same as source="delayed"."""
    return get_prices(symbols, source="delayed")
