# data_stream

Every way to get stock prices from Alpaca, behind simple functions.

```python
import data_stream as ds

ds.get_price("AAPL")                               # 231.45
ds.get_bars("AAPL", "1Day", start="1y")            # DataFrame of candles
ds.get_price_at("AAPL", "2025-11-03 10:30")        # price at a moment
ds.rsi(ds.get_daily("AAPL", 90)).iloc[-1]          # latest RSI
```

## Using it from anywhere

The package is installed (editable) into `alpaca/.venv`, so **any Python file in any
folder** can `import data_stream` as long as it runs with that Python:

```bash
~/bucket/slaptop/alpaca/.venv/bin/python my_script.py
```

In VS Code, pick that interpreter once: **Cmd+Shift+P → "Python: Select Interpreter"** →
`alpaca/.venv/bin/python`. Edits to these files take effect immediately; no reinstall needed.

Quick command line:
```bash
.venv/bin/python -m data_stream AAPL MSFT NVDA     # snapshot table
.venv/bin/python -m data_stream --stream AAPL      # live trades
```

## What's where

| File | What it does | Main functions |
|---|---|---|
| `realtime.py` | Price right now | `get_price(s)`, `get_last_trades`, `get_quote(s)`, `get_snapshot(s)`, `get_latest_bar`, `get_delayed_price` |
| `historical.py` | Prices in the past | `get_bars`, `get_daily`, `get_intraday`, `get_closes`, `get_price_at`, `get_prices_at`, `get_close_on`, `get_change`, `get_trades`, `get_quote_history` |
| `live.py` | WebSocket streaming | `PriceStream`, `stream_prices` |
| `market.py` | Market info | `is_market_open`, `get_clock`, `get_trading_days`, `get_asset`, `list_symbols`, `get_most_active`, `get_top_movers` |
| `events.py` | News and corporate actions | `get_news`, `get_dividends`, `get_splits`, `get_corporate_actions` |
| `analysis.py` | Math on prices (no API calls) | `returns`, `sma`, `ema`, `rsi`, `macd`, `bollinger`, `volatility`, `atr`, `drawdown`, `sharpe`, `trend`, `crossover`, `correlation`, `summary`, `add_indicators` |
| `config.py` | Keys, plan settings, API clients | |
| `_ratelimit.py` | Keeps all calls under 200/min automatically | `ds.rate_limit_status()` |
| `_utils.py` | Internal helpers (time parsing etc.) | |

Every function has a docstring. Hover over it in VS Code or run `help(ds.get_bars)`.

## Conventions

- **Symbols**: `"AAPL"`, `"AAPL,MSFT"`, or `["AAPL", "MSFT"]`.
- **Times**: datetime, date, `"2025-11-03 10:30"` (New York time), or relative:
  `"30m"`, `"2h"`, `"5d"`, `"3w"`, `"6mo"`, `"1y"`, `"now"`, `"today"`.
- **Timeframes**: `"1Min"`, `"5Min"`, `"15Min"`, `"1Hour"`, `"1Day"`, `"1Week"`, `"1Month"`.
- **Output**: timestamps are in New York time. One symbol gives a plain time index; several
  symbols give a `(symbol, timestamp)` index, so use `df.loc["AAPL"]` to pick one.
- Prices are split- and dividend-adjusted by default (`adjust="all"`), which is right for
  analysis. Use `adjust="raw"` to see the actual historical trade prices.

## What your plan (free "Basic") gives you, and how it's used

Two free feeds are combined so you always get the best available value:

| Feed | What it is | Used for |
|---|---|---|
| **IEX** | Real-time, but 1 exchange (~3% of volume), no after-hours trades | Live prices during market hours, streaming, last 15 min of history |
| **Delayed SIP** | All exchanges, 15 min behind | Prices after hours, day volume/OHLC/prev close in snapshots |
| **SIP history** | All exchanges, back to 2016, must be 15+ min old | All historical bars/trades/quotes |

- **Realtime functions** (`get_price`, `get_quote`, ...) ask both IEX and delayed SIP and return
  whichever is **newer**. The result says which (`source` / `price_source`). Force one with
  `source="iex"` or `source="delayed"`.
- **Historical functions** use SIP for everything older than 15 min and stitch IEX on for the
  rest. Each row has a `feed` column. IEX rows have accurate prices but low volume, so
  `df[df.feed == "sip"]` gives consistent volume.
- **Streaming** is IEX only: 30 symbols max, **one connection at a time** across everything
  you run. A second one is rejected with a clear error.
- **Rate limit**: 200 REST calls/min. Every call goes through a limiter that pauses when you
  get close instead of erroring, so loops are safe. Check with `ds.rate_limit_status()`.
  Most functions cost 1 call no matter how many symbols you pass, so batch symbols. A server
  can cap how long a quick call (outside `ds.bulk()`) waits with `ds.use_quick_wait_limit(5)`:
  past it the call raises `ds.RateLimitBusy` instead of pausing (the web app does this).

Not on the free plan: real-time full-market data (Algo Trader Plus, about $99/mo). If you
upgrade, add `ALPACA_PLAN=plus` to `alpaca/.env` and everything switches to real-time SIP.
Also available for free but not wrapped here yet: crypto data and options (indicative feed).

## Adding features

- **New data function**: add it to the matching module, then add its name to the imports in
  `__init__.py` so `ds.your_function()` works.
- **New indicator**: add to `analysis.py`. Take `prices` and call `_close(prices)` so it
  accepts both Series and bars DataFrames.
- **New area** (options, crypto, orders): create a new module (e.g. `news.py`), get a
  client from `config.py` (add one there if needed), and import it in `__init__.py`.
- **Check nothing broke**: from the project root, `alpaca/.venv/bin/python -m pytest alpaca/tests` runs offline (a fake Alpaca, see `testing.py`); `pytest -m live` checks the real API (about 40 calls).
- API reference: https://docs.alpaca.markets/reference and the `alpaca-py` SDK docs.
