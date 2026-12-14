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
DESCRIPTION = "Price and chart for any ticker"
SHOW_TILE = False             # reached from the search bar, not a home-page bubble
LINK_TEXT = "{symbol} price and chart"   # other pages' link to a ticker's stock page
QUOTE_ERROR = "Couldn't load the latest price. Try refreshing in a moment."   # the page shows without it
# What the chart says while it loads, for a range with no prices, and when it fails (before the
# reason). stock-chart.js reads them from the chart's data-texts.
CHART_TEXTS = {"loading": "Loading chart…", "empty": "No price data for this period.",
               "failed": "Couldn't load the chart."}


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
CHART_CACHE_SECONDS = 60      # chart data per symbol + range
CLOCK_CACHE_SECONDS = 60      # market open/closed status
CALENDAR_CACHE_SECONDS = 3600 # trading-day calendar
