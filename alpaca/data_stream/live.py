"""
Live streaming over WebSocket: prices pushed to you the instant they trade,
with no polling and no rate limits.

Free plan: IEX feed, up to 30 symbols, ONE connection at a time (so use a
single PriceStream for everything). Quiet outside market hours.

Two ways to use it:

1) Background + read whenever (best for apps):
       ps = PriceStream(["AAPL", "MSFT"])
       ps.start()                 # runs in a background thread
       ps.price("AAPL")           # latest price, any time
       ps.history("AAPL")         # recent trades as a pandas Series, ready for analysis
       ps.stop()

2) React to every trade (callbacks):
       ps = PriceStream(["AAPL"])
       @ps.on_trade
       def handle(trade):
           print(trade["symbol"], trade["price"])
       ps.run()                   # blocks until Ctrl+C
"""
from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict, deque
from typing import Callable, Dict, List, Optional

import pandas as pd

from . import config
from ._utils import ET, Symbols, as_list

log = logging.getLogger(__name__)

# Errors that retrying won't fix. The SDK would otherwise retry these forever.
_FATAL = ("connection limit", "auth failed", "not authenticated", "insufficient subscription",
          "forbidden", "invalid key")


class PriceStream:
    def __init__(self, symbols: Symbols, trades: bool = True, quotes: bool = False,
                 bars: bool = False, history_size: int = 5000):
        """
        symbols:      what to watch
        trades:       every trade (price + size). This is what price() uses.
        quotes:       every bid/ask change (very chatty)
        bars:         1-minute OHLCV bars as each minute closes
        history_size: how many recent trades/quotes/bars to keep per symbol in memory
        """
        self.symbols = as_list(symbols)
        if config.MAX_STREAM_SYMBOLS and len(self.symbols) > config.MAX_STREAM_SYMBOLS:
            raise ValueError(f"Free plan streams at most {config.MAX_STREAM_SYMBOLS} symbols "
                             f"(got {len(self.symbols)}).")
        self._want = {"trades": trades, "quotes": quotes, "bars": bars}
        self._latest: Dict[str, dict] = {}
        self._latest_quote: Dict[str, dict] = {}
        self._trades = defaultdict(lambda: deque(maxlen=history_size))
        self._quotes = defaultdict(lambda: deque(maxlen=history_size))
        self._bars = defaultdict(lambda: deque(maxlen=history_size))
        self._callbacks: Dict[str, List[Callable]] = {"trade": [], "quote": [], "bar": []}
        self._lock = threading.Lock()
        self._stream = None
        self._thread: Optional[threading.Thread] = None
        self.error: Optional[str] = None  # set if the connection was rejected

    # ------------------------------------------------------------ callbacks
    def on_trade(self, fn: Callable[[dict], None]):
        """Register fn(trade_dict). Usable as a decorator. Keys: symbol, price, size, timestamp."""
        self._callbacks["trade"].append(fn)
        return fn

    def on_quote(self, fn: Callable[[dict], None]):
        """Register fn(quote_dict). Keys: symbol, bid, ask, bid_size, ask_size, timestamp."""
        self._callbacks["quote"].append(fn)
        self._want["quotes"] = True
        return fn

    def on_bar(self, fn: Callable[[dict], None]):
        """Register fn(bar_dict) for each 1-minute bar. Keys: symbol, open, high, low, close, volume, vwap, timestamp."""
        self._callbacks["bar"].append(fn)
        self._want["bars"] = True
        return fn

    # ------------------------------------------------------------ handlers
    async def _handle_trade(self, t):
        d = {"symbol": t.symbol, "price": t.price, "size": t.size, "timestamp": t.timestamp.astimezone(ET)}
        with self._lock:
            self._latest[t.symbol] = d
            self._trades[t.symbol].append(d)
        self._dispatch("trade", d)

    async def _handle_quote(self, q):
        d = {"symbol": q.symbol, "bid": q.bid_price, "ask": q.ask_price, "bid_size": q.bid_size,
             "ask_size": q.ask_size, "timestamp": q.timestamp.astimezone(ET)}
        with self._lock:
            self._latest_quote[q.symbol] = d
            self._quotes[q.symbol].append(d)
        self._dispatch("quote", d)

    async def _handle_bar(self, b):
        d = {"symbol": b.symbol, "open": b.open, "high": b.high, "low": b.low, "close": b.close,
             "volume": b.volume, "vwap": b.vwap, "timestamp": b.timestamp.astimezone(ET)}
        with self._lock:
            self._bars[b.symbol].append(d)
        self._dispatch("bar", d)

    def _dispatch(self, kind: str, data: dict):
        # A bug in your callback shouldn't kill the stream: log it and keep going.
        for fn in self._callbacks[kind]:
            try:
                fn(data)
            except Exception:
                log.exception("Error in your on_%s callback %s", kind, getattr(fn, "__name__", fn))

    def _build(self):
        self.error = None
        self._stream = config.new_stream()
        self._guard_fatal_errors()
        if self._want["trades"] or self._callbacks["trade"]:
            self._stream.subscribe_trades(self._handle_trade, *self.symbols)
        if self._want["quotes"]:
            self._stream.subscribe_quotes(self._handle_quote, *self.symbols)
        if self._want["bars"]:
            self._stream.subscribe_bars(self._handle_bar, *self.symbols)

    def _guard_fatal_errors(self):
        """Stop (instead of retrying forever) when Alpaca rejects the connection."""
        stream, original = self._stream, self._stream._start_ws

        async def guarded_start():
            try:
                await original()
            except ValueError as e:
                if any(k in str(e).lower() for k in _FATAL):
                    self.error = str(e)
                    stream._should_run = False
                    if "connection limit" in self.error:
                        self.error += (" (free plan allows ONE stream at a time; close any other"
                                       " script/terminal that is streaming, then try again)")
                    log.error("Alpaca stream rejected: %s", self.error)
                raise

        stream._start_ws = guarded_start

    def _raise_if_error(self):
        if self.error:
            raise RuntimeError(f"Alpaca stream rejected: {self.error}")

    # ------------------------------------------------------------ run / stop
    def run(self):
        """Stream in the foreground (blocks). Ctrl+C to stop."""
        self._build()
        try:
            self._stream.run()
        except KeyboardInterrupt:
            pass
        self._raise_if_error()

    def start(self, wait: float = 10) -> "PriceStream":
        """
        Stream in a background thread and return. Waits up to `wait` seconds for the
        connection, raising RuntimeError if Alpaca rejects it. wait=0 returns immediately.
        """
        if self._thread and self._thread.is_alive():
            return self
        self._build()
        self._thread = threading.Thread(target=self._stream.run, daemon=True, name="PriceStream")
        self._thread.start()
        deadline = time.time() + wait
        while time.time() < deadline and not self.connected and self._thread.is_alive():
            time.sleep(0.1)
        self._raise_if_error()
        return self

    def stop(self):
        if self._stream:
            try:
                self._stream.stop()
            except Exception:
                pass  # already stopped
        if self._thread:
            self._thread.join(timeout=5)

    @property
    def connected(self) -> bool:
        """True once the WebSocket is authenticated and subscribed."""
        return bool(self._stream and getattr(self._stream, "_running", False))

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    # ------------------------------------------------------------ reading data
    def price(self, symbol: str) -> Optional[float]:
        """Latest streamed trade price (None until the first trade arrives)."""
        d = self._latest.get(symbol.upper())
        return d["price"] if d else None

    def prices(self) -> Dict[str, Optional[float]]:
        """Latest price for every watched symbol."""
        return {s: self.price(s) for s in self.symbols}

    def quote(self, symbol: str) -> Optional[dict]:
        """Latest streamed bid/ask (requires quotes=True)."""
        return self._latest_quote.get(symbol.upper())

    def history(self, symbol: str) -> pd.Series:
        """Recent streamed trade prices as a Series (index = time). Plug straight into analysis."""
        df = self.trades_df(symbol)
        return df["price"].rename(symbol.upper()) if not df.empty else pd.Series(dtype=float, name=symbol.upper())

    def trades_df(self, symbol: str) -> pd.DataFrame:
        with self._lock:
            rows = list(self._trades[symbol.upper()])
        return pd.DataFrame(rows).set_index("timestamp") if rows else pd.DataFrame()

    def quotes_df(self, symbol: str) -> pd.DataFrame:
        with self._lock:
            rows = list(self._quotes[symbol.upper()])
        return pd.DataFrame(rows).set_index("timestamp") if rows else pd.DataFrame()

    def bars_df(self, symbol: str) -> pd.DataFrame:
        with self._lock:
            rows = list(self._bars[symbol.upper()])
        return pd.DataFrame(rows).set_index("timestamp") if rows else pd.DataFrame()


def stream_prices(symbols: Symbols, callback: Optional[Callable[[dict], None]] = None):
    """
    Quickest way to watch prices: prints each trade (or calls `callback`). Blocks; Ctrl+C to stop.
        stream_prices(["AAPL", "TSLA"])
    """
    ps = PriceStream(symbols)
    ps.on_trade(callback or (lambda t: print(f"{t['timestamp']:%H:%M:%S}  {t['symbol']:6} ${t['price']}  x{t['size']}")))
    print(f"Streaming {', '.join(ps.symbols)} (Ctrl+C to stop)...")
    ps.run()
