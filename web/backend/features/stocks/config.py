"""
Stocks feature settings: the one file to edit to change the stock page.

Plain values only; the page, API, and chart buttons all read from here.
./run.sh reloads after you save.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ChartRange:
    key: str                  # used in URLs: /stock/AAPL?range=1m, /api/v1/stocks/AAPL/chart?range=1m
    label: str                # button text
    timeframe: str            # bar size: "1Min", "5Min", "30Min", "1Hour", "1Day"
    sessions: int = 0         # intraday ranges: how many recent trading sessions to show
    start: str = ""           # daily ranges: "ytd" (since Jan 1) or "<N>y" (N years ago: "1y", "5y")

    @property
    def intraday(self) -> bool:
        return self.sessions > 0


# ---------------------------------------------------------------- the feature
TITLE = "Stocks"
LINK_TEXT = "{symbol} price and chart"   # other pages' link to a ticker's stock page
QUOTE_ERROR = "Couldn't load the latest price. Try refreshing in a moment."   # the page shows without it
# What the chart says while it loads, for a range with no prices, and when it fails (before the
# reason). stock-chart.js reads them from the chart's data-texts.
CHART_TEXTS = {"loading": "Loading chart…", "empty": "No price data for this period.",
               "failed": "Couldn't load the chart."}
# The page's own words (stock.html): the meta description, the header, the chart card and the
# day-by-day table under it.
PAGE_TEXTS = {
    "description": "{name} ({symbol}): latest price, daily change and price chart.",
    "today": "today",                       # after the day's change
    "chart": "Price",                       # the chart card's title
    "ranges": "Chart range",                # the range buttons, for screen readers
    "table": "View data by day",
}
# The day's numbers under the chart: each quote field, and its label.
QUOTE_STATS = {"open": "Open", "high": "Day high", "low": "Day low", "prev_close": "Prev close",
               "volume": "Volume"}
TABLE_COLUMNS = ["Date", "Open", "High", "Low", "Close", "Volume"]   # the day-by-day table (stock-chart.js fills it)
# How current the price is, under it ("After hours · delayed 15 min"): the session, then the feed.
STATUS_TEXTS = {
    "open": "Live", "after": "After hours", "before": "Pre-market", "closed": "At close",
    "delayed_sip": "delayed 15 min",        # Alpaca's free plan: the consolidated feed, 15 minutes late
    "iex": "IEX",                           # one exchange's prices only
    "joiner": " · ",
}


# ---------------------------------------------------------------- chart ranges
# The buttons above the chart, left to right. Add, remove, reorder, or change bar sizes.
RANGES = [
    ChartRange("1d",  "1D",  "1Min",  sessions=1),
    ChartRange("5d",  "5D",  "5Min",  sessions=5),
    ChartRange("1m",  "1M",  "30Min", sessions=21),
    ChartRange("ytd", "YTD", "1Day",  start="ytd"),
    ChartRange("1y",  "1Y",  "1Day",  start="1y"),
    ChartRange("5y",  "5Y",  "1Day",  start="5y"),    # Alpaca's free plan has daily history back to 2016
]
DEFAULT_RANGE = "5d"          # selected when the page opens (its URL has no ?range=)


# ---------------------------------------------------------------- freshness (seconds)
# Protects the Alpaca free plan's 200 calls/minute.
QUOTE_CACHE_SECONDS = 15      # price header
CHART_CACHE_SECONDS = 60      # chart data per symbol + range (the trading calendar: sources/market.py)


# ---------------------------------------------------------------- per-visitor limit
NEW_LOOKUPS_PER_MINUTE = 30   # per visitor: stock quotes and charts not already cached (each costs
                              # Alpaca calls); cached ones are free
# What the page header, the chart and the API say over that limit.
BUSY_TEXT = "Too many new stock lookups in a short time. Try again in {seconds} seconds."
