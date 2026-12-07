"""
Tour of data_stream. Run:  .venv/bin/python examples.py
Each section is independent, so copy whichever you need into your own code.
"""
import warnings

warnings.filterwarnings("ignore")  # hides the harmless macOS OpenSSL warning

import data_stream as ds

print("Market open?", ds.is_market_open(), "| next open:", ds.get_clock()["next_open"])

# --- Right now -------------------------------------------------------------
print("\nAAPL price:", ds.get_price("AAPL"))
print("Where each price came from:\n", ds.get_last_trades(["AAPL", "MSFT"])[["price", "timestamp", "source"]])
print("Several:", ds.get_prices(["AAPL", "MSFT", "NVDA"]))
print("\nWatchlist:\n", ds.get_snapshots(["AAPL", "MSFT", "NVDA", "SPY"])[["price", "change_pct", "volume"]])

# --- Price at specific times -----------------------------------------------
print("\nAAPL at 2025-11-03 10:30 ET:", ds.get_price_at("AAPL", "2025-11-03 10:30"))
print("AAPL 1 week ago:", ds.get_price_at("AAPL", "7d"))
print("AAPL move over 30 days:", ds.get_change("AAPL", "30d"))

# --- Candles + indicators ---------------------------------------------------
daily = ds.get_bars("AAPL", "1Day", start="1y")
print("\n1y of daily bars:", daily.shape)
print(ds.add_indicators(daily)[["close", "sma20", "sma50", "rsi14", "macd"]].tail())
print("\nSummary:", ds.summary(daily))
print("30-day trend:", ds.trend(daily, 30))

crosses = ds.crossover(ds.sma(daily, 20), ds.sma(daily, 50))
print("Last 20/50 SMA crosses:\n", crosses[crosses != 0].tail(3))

# --- Comparing stocks -------------------------------------------------------
closes = ds.get_closes(["AAPL", "MSFT", "NVDA", "SPY"], start="6mo")
print("\nReturn correlation (6mo):\n", ds.correlation(closes).round(2))

# --- Intraday ---------------------------------------------------------------
five_min = ds.get_bars("SPY", "5Min", start="2d")
print("\nSPY 5-min bars, last 2 days:", five_min.shape, "| VWAP now:", round(ds.vwap(five_min).iloc[-1], 2))

# --- What's moving ----------------------------------------------------------
movers = ds.get_top_movers(5)
print("\nTop gainers:\n", movers["gainers"])

# --- News and corporate actions -------------------------------------------
print("\nLatest NVDA headlines:\n", ds.get_news("NVDA", limit=3)[["created_at", "headline"]])
print("\nAAPL dividends (last 2y):\n", ds.get_dividends("AAPL", "2y")[["ex_date", "rate"]])
print("\nSplits:\n", ds.get_splits(["AAPL", "NVDA"])[["symbol", "ex_date", "ratio"]])

print("\nAPI usage:", ds.rate_limit_status())

# --- Live streaming (uncomment; only during market hours) -------------------
# ps = ds.PriceStream(["AAPL", "SPY"]).start()
# import time; time.sleep(30)
# print(ps.prices(), ds.trend(ps.history("AAPL")))
# ps.stop()
