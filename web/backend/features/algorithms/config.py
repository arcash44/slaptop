"""
Algorithms feature settings: the one file to edit to change what this feature does.

Plain values only. The algorithms themselves live in algorithms/ (one file each);
this file holds the knobs they run with. ./run.sh reloads after you save.
"""
from __future__ import annotations

from dataclasses import dataclass

# ---------------------------------------------------------------- what to run on
DEFAULT_ALGORITHM = "pe_ratio"    # /algorithms opens this one (a key in algorithms/ALGORITHMS);
                                  # other pages link to it with a fund or stock already chosen
DEFAULT_FUND = "SPY"              # fund whose companies are checked when the page opens
MAX_TICKERS = 1600                # cap: check at most this many companies per run (the fund's
                                  # largest holdings by weight). 1600 covers every fund below in
                                  # full. Time for a first run (then cached): ~15s for 500
                                  # companies, ~70s for SPTM's 1,500 (Alpaca allows 200 calls/min).


@dataclass(frozen=True)
class ScanFund:
    """One fund button on the algorithms page, under its tab."""
    symbol: str                        # the ETF whose holdings are scanned
    label: str                         # button text
    group: str = "Funds"               # the tab it's under; tabs appear in order of first use


# The fund buttons, one "Run on" tab per group (then the STOCKS_TAB search). Every fund here
# must have a holdings source (the Funds feature's ISSUER_SOURCES; today State Street, for every
# SPDR fund). Popular funds without one (VOO, QQQ, SOXX, ...) are covered by the Funds feature's
# STAND_INS: searching one suggests the button that tracks the same companies, and each
# button's tooltip lists them.
SCAN_FUNDS = [
    # Broad indexes, from the most companies down
    ScanFund("SPTM", "Total US (S&P 1500)"),          # 1,500 companies
    ScanFund("SPY",  "S&P 500"),                      # 500
    ScanFund("DIA",  "Dow Jones"),                    # 30
    ScanFund("SPYG", "Large-cap growth"),
    ScanFund("MDY",  "Mid caps (S&P 400)"),           # 400
    ScanFund("SPSM", "Small caps (S&P 600)"),         # 600
    # Industries and sectors
    ScanFund("XSD",  "Semiconductors",         "Sectors"),
    ScanFund("XLK",  "Technology",             "Sectors"),
    ScanFund("XLC",  "Communication",          "Sectors"),
    ScanFund("XLY",  "Consumer discretionary", "Sectors"),
    ScanFund("XLF",  "Financials",             "Sectors"),
    ScanFund("XLV",  "Health care",            "Sectors"),
    ScanFund("XBI",  "Biotech",                "Sectors"),
    ScanFund("XLI",  "Industrials",            "Sectors"),
    ScanFund("XLE",  "Energy",                 "Sectors"),
    ScanFund("XLP",  "Consumer staples",       "Sectors"),
    ScanFund("XLU",  "Utilities",              "Sectors"),
    ScanFund("XLB",  "Materials",              "Sectors"),
    ScanFund("XLRE", "Real estate",            "Sectors"),
]


# ---------------------------------------------------------------- running (cost and speed)
RESULTS_CACHE_SECONDS = 900       # reuse a run's results this long (prices are daily). Kept in
                                  # storage too, so every server copy and the scheduled
                                  # precompute share them; if a re-run fails, the last results
                                  # are shown, marked as not refreshed.
RESULTS_MEMORY_SECONDS = 60       # ...and in each server's memory this long, between storage reads
BARS_CACHE_SECONDS = 900          # reuse downloaded daily prices this long, across algorithms,
                                  # ratios and funds (SPY's companies are inside SPTM)
BARS_CACHE_MAX_SYMBOLS = 2000     # memory cap: companies whose prices are kept (~50 KB each for
                                  # 5 years of prices: ~100 MB at the cap)
RUN_WAIT_SECONDS = 8              # the API answers within this; a longer run answers 202 and
                                  # the page checks back (static/algorithms.js)
RUN_TIMEOUT_SECONDS = 300         # another server already running the same scan is waited on
                                  # this long before starting it here too
NEW_RUNS_PER_MINUTE = 20          # per visitor: runs that start new work (finished ones are free)
PRECOMPUTE_FUNDS = None           # the scheduled precompute (`python -m server.warm`) runs every
                                  # algorithm and setting choice on these funds; None = every
                                  # SCAN_FUNDS button


# ---------------------------------------------------------------- how settings are named
# Each algorithm below has its own section, named by its prefix (algorithms/__init__.py).
# Every field of its Settings (the check) and Report (the result lists) is read from
# <PREFIX>_<FIELD>, or, if that isn't here, from the shared <FIELD> under "results"; a new
# field is picked up automatically. Every algorithm also has:
#   <PREFIX>_LOOKBACK_DAYS   calendar days of daily prices loaded per stock
#   <PREFIX>_CHART_RANGE     company links open the stock chart on this range
# A setting visitors can change on the page (a Param, e.g. FIB_RATIO) also has
# <PREFIX>_<NAME>_CHOICES: its buttons, and the only values the page and API accept.
# A <PREFIX>_ name that matches none of these stops the app at startup (a typo would otherwise
# be silently ignored): service.check_config().


# ---------------------------------------------------------------- results (every algorithm)
CLOSEST_COUNT = 10                # below the hits: the N closest to qualifying


# ---------------------------------------------------------------- Fibonacci golden ratio
# How the check works, step by step: algorithms/fibonacci.py (top of the file).
FIB_LOOKBACK_DAYS = 5 * 365 + 2   # 5 years. The rally is the biggest swing in this window, so a
                                  # longer window finds bigger moves. Alpaca's free plan goes to 2016.
FIB_CHART_RANGE = "5y"            # matches the lookback: you see the same rally the check measured
FIB_RATIO = 0.618                 # the retracement level to test (visitors can switch: ?ratio=)
FIB_RATIO_CHOICES = [0.382, 0.5, 0.618, 0.786]   # buttons on the page; the only ?ratio= values
                                                 # accepted (each one is a separate scan)

# The pattern. A stock failing any of these is left out: no retracement is looked for.
FIB_MIN_GAIN_PCT = 100.0          # the rally, from the window's absolute low up to its absolute
                                  # high (low first), must be at least this big (100 = doubled)
FIB_MAX_RALLY_DIP = 0.5           # ...and one clean move: no drop inside it deeper than this
                                  # share of the whole rally (0.5 = half). None = don't check
FIB_INVALIDATION_RATIO = None     # a close below this retracement since the peak breaks the
                                  # pattern. None = the next level past FIB_RATIO (0.786 for 0.618)
FIB_MIN_RETRACE = 0.382           # today's price must have given back at least this share of the
                                  # whole rally (0.382 = the first Fibonacci level). None = off

# The signal, for stocks that fit the pattern.
FIB_TOLERANCE_PCT = 2.0           # YES needs the price within this % of the level
FIB_TREND_DAYS = 5                # trading days used to judge "moving toward the level"
FIB_MIN_DAYS = 50                 # fewer trading days than this = "not enough data"

# The result lists.
FIB_NEAR_PCT = 3.0                # list 1: every company within this % of its level
FIB_CLOSEST_PCT = None            # list 2: every other company within this %
                                  #   (None = the next CLOSEST_COUNT closest instead)


# ---------------------------------------------------------------- Trend Template (Minervini)
# Strong, established uptrends. The 8 rules: algorithms/trend_template.py (top of the file).
TT_LOOKBACK_DAYS = 400            # a year of trading days plus the 200-day average's warm-up
TT_CHART_RANGE = "1y"
TT_MIN_ABOVE_LOW_PCT = 30.0       # price at least this % above its 52-week low (Minervini: 30)
TT_MAX_BELOW_HIGH_PCT = 25.0      # price within this % of its 52-week high (Minervini: 25)
TT_RISING_DAYS = 21               # 200-day average higher than this many trading days ago (1 month)
TT_MIN_RS = 70                    # RS rating (1-99, vs the fund's other companies) at least this


# ---------------------------------------------------------------- RSI(2) pullback (Connors)
# A short, sharp dip inside a long-term uptrend: algorithms/rsi2_pullback.py.
RSI2_LOOKBACK_DAYS = 400          # enough for the 200-day average
RSI2_CHART_RANGE = "1m"           # the dip is days old: a month shows it best
RSI2_RSI_PERIOD = 2               # RSI length in days (Connors: 2)
RSI2_MAX_RSI = 10.0               # oversold at or below this (Connors: 5; 10 finds more)
RSI2_TREND_SMA = 200              # long-term uptrend: price above this moving average
RSI2_EXIT_SMA = 5                 # not bounced yet: price still below this moving average


# ---------------------------------------------------------------- P/E ratio
# Price / trailing-twelve-month EPS, every company ranked: algorithms/pe_ratio.py.
PE_LOOKBACK_DAYS = 10             # only today's price is needed (10 days covers holidays)
PE_CHART_RANGE = "1y"
PE_LIMIT = None                   # ranked list: the first N companies (None = every company)
# How old "latest earnings" may be: EARNINGS_MAX_AGE_DAYS below (or set PE_EARNINGS_MAX_AGE_DAYS).


# ---------------------------------------------------------------- data besides prices (NEEDS)
# Earnings per share, from companies' 10-K/10-Q filings at the SEC. Needs SEC_USER_AGENT set
# (see .env.example). Stock splits (from Alpaca) put the filed EPS in today's shares.
EARNINGS_SOURCE = "sec_edgar"     # a name in backend/sources/SOURCES (sources/sec_edgar.py)
EARNINGS_CONCEPTS = (             # SEC XBRL tags, in order of preference for each period
    "EarningsPerShareDiluted",            # the standard for P/E
    "EarningsPerShareBasicAndDiluted",    # companies with no dilution report one figure
    "EarningsPerShareBasic",
)
EARNINGS_REFRESH_HOURS = 24       # re-download SEC data after this long (filings come quarterly)
EARNINGS_MAX_AGE_DAYS = 200       # twelve-month EPS whose latest period ended longer ago than
                                  # this before the price date is out of date (10-Qs are due
                                  # 40-45 days after a quarter)
SPLITS_LOOKBACK_DAYS = 4 * 365    # splits this recent are applied to filed EPS (covers every
                                  # filing the twelve months can come from)
SPLITS_REFRESH_HOURS = 6          # re-check Alpaca for new splits after this long


# ---------------------------------------------------------------- where each method comes from
# Shown under each algorithm's explanation ("Method: ..."). (text, link); link "" = no link.
METHOD_SOURCES = {
    "fibonacci": [
        ("Fibonacci Retracements, StockCharts ChartSchool",
         "https://chartschool.stockcharts.com/table-of-contents/chart-analysis/chart-annotation-tools/fibonacci-retracements"),
        ("ZigZag (finding the swing a retracement is measured on), StockCharts ChartSchool",
         "https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-overlays/zigzag"),
    ],
    "trend_template": [
        ("Mark Minervini, Trade Like a Stock Market Wizard (McGraw-Hill, 2013), chapter 5", ""),
        ("The RS rating here is an open stand-in for IBD's proprietary one: weighted 3-, 6-, 9- and "
         "12-month performance, ranked within the fund", ""),
    ],
    "rsi2_pullback": [
        ("Larry Connors & Cesar Alvarez, Short Term Trading Strategies That Work (2008)", ""),
        ("RSI(2), StockCharts ChartSchool",
         "https://chartschool.stockcharts.com/table-of-contents/trading-strategies-and-models/trading-strategies/rsi-2"),
    ],
    "pe_ratio": [
        ("Earnings per share from company 10-K and 10-Q filings, SEC EDGAR XBRL data",
         "https://www.sec.gov/os/accessing-edgar-data"),
        ("Trailing twelve months = last fiscal year + this year-to-date - last year's same "
         "year-to-date (or the last four quarters)", ""),
    ],
}


# ---------------------------------------------------------------- display
LOGO_URL = "https://financialmodelingprep.com/image-stock/{symbol}.png"
# Company logos (Alpaca's logo API isn't on the free plan). "" = show initials only.
# Missing logos fall back to initials automatically.


# ---------------------------------------------------------------- home-page tile
TILE_TITLE = "Algorithms"
TILE_DESCRIPTION = "Run signals across a whole fund"
TILE_ORDER = 20
TILE_ACCENT = "--tile-accent-algorithms"   # color token in frontend/core/static/css/themes/


# ---------------------------------------------------------------- page text
PAGE_TITLE = "Algorithms"
PAGE_SUBTITLE = "Run a signal across every company in a fund, or on one stock."
# The last "Run on" tab: search any stock (or any fund that isn't a button) by ticker or name.
STOCKS_TAB = "Stocks"
STOCKS_TAB_HINT = "Search any ticker"
SEARCH_PLACEHOLDER = "A stock or any fund, e.g. Apple, NVDA or SOXX"
