"""
Algorithms feature settings: the one file to edit to change what this feature does.

Plain values only. The algorithms themselves live in algorithms/ (one file each);
this file holds the knobs they run with. ./run.sh reloads after you save.
"""
from __future__ import annotations

# ---------------------------------------------------------------- what to run on
DEFAULT_ALGORITHM = "fibonacci"   # /algorithms opens this one (a key in algorithms/ALGORITHMS);
                                  # other pages link to it with a fund or stock already chosen
DEFAULT_FUND = "SPY"              # fund whose companies are checked when the page opens (its
                                  # results show; the SEARCH_TAB is the tab shown)
MAX_TICKERS = 1600                # cap: check at most this many companies per run (the fund's
                                  # largest holdings by weight). 1600 covers every fund below in
                                  # full. Time for a first run (then cached): ~15s for 500
                                  # companies, ~70s for SPTM's 1,500 (Alpaca allows 200 calls/min).

# The fund buttons: one "Run on" tab per group, in this order (plus the SEARCH_TAB, at
# SEARCH_TAB_POSITION). Each button shows the fund's label from the Funds feature (its
# FUND_LABELS). Every fund here must have a holdings source (the Funds feature's ISSUER_SOURCES;
# today State Street, for every SPDR fund). Popular funds without one (VOO, QQQ, SOXX, ...) are
# covered by the Funds feature's STAND_INS: searching one suggests the button that tracks the
# same companies, and each button's tooltip lists them.
SCAN_FUNDS = {
    "Funds": ["SPTM", "SPY", "QNDX", "DIA", "SPYG", "MDY"],      # the total market, then the big three
    "Sectors": ["XSD", "XLK", "XLC", "XLY", "XLF", "XLV", "XBI", "XLI", "XLE", "XLP", "XLU",
                "XLB", "XLRE"],                                    # industries and sectors
}


# ---------------------------------------------------------------- running (cost and speed)
RESULTS_CACHE_SECONDS = 1800      # reuse a run's results this long (prices are daily). Kept in
                                  # storage too, so every server copy and the scheduled
                                  # precompute share them; if a re-run fails, the last results
                                  # are shown, marked as not refreshed. Keep it comfortably
                                  # longer than the precompute's schedule (every ~15 minutes),
                                  # so results never expire before the next precompute redoes them.
RESULTS_MEMORY_SECONDS = 60       # ...and in each server's memory this long, between storage reads
BARS_CACHE_SECONDS = 900          # reuse today's prices this long, across algorithms, ratios
                                  # and funds (SPY's companies are inside SPTM). Earlier days'
                                  # prices are kept in storage (S3 on AWS), shared by every
                                  # server copy and the precompute, and extended day by day.
PRICES_APPEND_MAX_DAYS = 10       # a stored price history is downloaded again in full at least
                                  # every this many days (and after any split or dividend since
                                  # its last full download), however often it's extended in
                                  # between: bounds drift, e.g. a correction or an action Alpaca
                                  # recorded late. Keep it under the S3 lifecycle rule's expiry
                                  # (cloud/README.md step 4)
BARS_CACHE_MAX_SYMBOLS = 2000     # memory cap: companies' price series kept, each at the length
                                  # asked for (~62 KB for 5 years of daily prices and volume:
                                  # ~125 MB at the cap)
RUN_WAIT_SECONDS = 2              # the API answers within this; a longer run answers 202 and
                                  # the page checks back (static/algorithms.js). Short: the
                                  # request holds a server thread while it waits.
RUN_TIMEOUT_SECONDS = 300         # another server already running the same scan is waited on
                                  # this long before starting it here too
NEW_RUNS_PER_MINUTE = 20          # per visitor: runs that start new work (finished ones are free)
BUSY_TEXT = "Too many new runs in a short time. Try again in {seconds} seconds."   # over that limit
PRECOMPUTE_FUNDS = None           # the scheduled precompute (`python -m server.warm`) runs every
                                  # algorithm and setting choice on these funds; None = every
                                  # SCAN_FUNDS button
RATINGS_KEEP_DAYS = 400           # saved 1-5 ratings (algorithm_ratings) older than this are
                                  # deleted once per precompute run (not on every save): up to
                                  # ~1,600 stocks x (4 Fibonacci ratios + P/E + RSI(2) + Trend
                                  # Template) a day add up (~11,200 rows a day, ~4.5M rows kept)


# ---------------------------------------------------------------- how settings are named
# Each algorithm below has its own section, named by its prefix (algorithms/__init__.py).
# Every field of its Settings (the check) and Report (the result lists) is read from
# <PREFIX>_<FIELD>, or, if that isn't here, from the shared <FIELD> under "results". Every algorithm also has:
#   <PREFIX>_LOOKBACK_DAYS   calendar days of daily prices loaded per stock
#   <PREFIX>_CHART_RANGE     company links open the stock chart on this range
# A setting visitors can change on the page (a Param, e.g. FIB_RATIO) also has
# <PREFIX>_<NAME>_CHOICES: its buttons, and the only values the page and API accept.
# This file is the only place these values are set (the dataclasses have no defaults): a
# missing one, or a <PREFIX>_ name that matches none of these, stops the app at startup
# (catalog_service.check()).


# ---------------------------------------------------------------- results (every algorithm)
# An algorithm shows one list, best rating first. Every stock rated ALWAYS_SHOW_RATING or
# more is shown, however many; lower-rated stocks fill the list only while it's shorter than
# MAX_SHOWN. An algorithm can set its own (<PREFIX>_ALWAYS_SHOW_RATING, <PREFIX>_MAX_SHOWN).
ALWAYS_SHOW_RATING = 3            # 3 = every 3, 4 and 5 star setup is always on the page
MAX_SHOWN = 30                    # the list's length, unless there are more 3+ star setups than this


# ---------------------------------------------------------------- Fibonacci golden ratio
# How the check works, step by step: algorithms/fibonacci.py (top of the file).
FIB_LOOKBACK_DAYS = 5 * 365 + 2   # 5 years: the latest big rally is looked for in this window.
                                  # Alpaca's free plan goes back to 2016.
FIB_CHART_RANGE = "5y"            # matches the lookback: you see the same rally the check measured
FIB_RATIO = 0.618                 # the retracement level to test (visitors can switch: ?ratio=)
FIB_RATIO_CHOICES = [0.382, 0.5, 0.618, 0.786]   # buttons on the page; the only ?ratio= values
                                                 # accepted (each one is a separate scan)
FIB_LOG_SCALE = True              # measure the rally on a log scale, as on a log chart (False =
                                  # straight-line). Matters a lot for 100%+ rallies

# The pattern. A stock failing any of these is left out: no retracement is looked for.
FIB_MIN_GAIN_PCT = 100.0          # the latest rally (low to the high not exceeded since) must be
                                  # at least this big (100 = doubled)
FIB_SWING_FALL_PCT = 20.0         # the rally starts at the latest low that came after a fall of at
                                  # least this % (ZigZag), not at the 5-year window's first days
FIB_MAX_RALLY_DIP = 0.5           # ...and one clean move: no drop inside it deeper than this
                                  # share of the whole rally (0.5 = half). None = don't check
FIB_MIN_RETRACE = 0.382           # today's price must have given back at least this share of the
                                  # rally (0.382 = the first Fibonacci level). None = off
FIB_MAX_TIME_RATIO = 1.0          # the pullback may last at most this many times as long as the
                                  # rally did (trading days). None = off

# Where the price is. "At the level" = within a zone measured in ATRs (average true range),
# so a jumpy stock and a calm one get the same treatment.
FIB_ATR_DAYS = 14                 # ATR length (Wilder: 14)
FIB_TOLERANCE_ATR = 1.0           # the zone: the level +- this many ATRs
FIB_TOUCH_DAYS = 5                # the touch: the lowest low of this many days, inside the zone;
                                  # a later close above that day's high = bouncing off the level
FIB_TREND_DAYS = 5                # the toward/away trend that separates "approaching" from "above"
FIB_MIN_DAYS = 50                 # fewer trading days than this = "not enough data"

# Confluence: other support at the same price. YES = bouncing + at least FIB_MIN_CONFLUENCE.
FIB_MIN_CONFLUENCE = 1            # 0 = a bounce alone is a YES
FIB_CONFLUENCE_ATR = 2.0          # other support counts within this many ATRs of the level
FIB_SMA_DAYS = 200                # the long-term moving average
FIB_RSI_DAYS = 14                 # RSI length for the washout check
FIB_RSI_MAX = 40.0                # RSI at or below this during the touch = washed out (in uptrends
                                  # RSI tends to bottom near 40; Constance Brown)
FIB_PIVOT_BARS = 10               # swing highs/lows inside the rally: the extreme of this many
                                  # bars on each side (old highs, and the smaller swings below)
FIB_CLUSTER_SWINGS = 3            # Fibonacci levels of the latest N smaller swings are checked

# The 1-5 rating of each stock that fits the pattern (rules: algorithms/fibonacci.py, step 10).
# Each stock is rated on its own, never against the others. 4 = a YES; a 5 also needs:
FIB_RATING_MIN_SUPPORT = 2        # at least this many kinds of support at the level,
FIB_RATING_MAX_DIP = 0.25         # a rally with no dip deeper than this share of it,
FIB_RATING_MAX_ATR = 1.5          # the price still within this many ATRs of the level,
FIB_QUIET_PULLBACK_RATIO = 0.8    # average volume since the peak at most this share of the
                                  # rally's average volume (a quiet pullback; unknown: no 5),
FIB_RATING_TREND_DAYS = 21        # and the FIB_SMA_DAYS average higher than this many days ago


# ---------------------------------------------------------------- Trend Template (Minervini)
# Strong, established uptrends, rated 1-5 (the 8 rules and the rating: algorithms/trend_template.py,
# top of the file). Each stock is rated on its own; 4 = a YES (all 8 rules).
TT_LOOKBACK_DAYS = 460            # a year for the 52-week range, and the 200-day average's last
                                  # TT_LEADER_RISING_DAYS (~305 trading days)
TT_CHART_RANGE = "1y"
TT_MIN_ABOVE_LOW_PCT = 30.0       # price at least this % above its 52-week low (Minervini: 30)
TT_MAX_BELOW_HIGH_PCT = 25.0      # price within this % of its 52-week high (Minervini: 25)
TT_RISING_DAYS = 21               # 200-day average higher than this many trading days ago (1 month)
TT_MIN_RS = 70                    # RS rating (1-99, vs the RS_REFERENCE_FUND companies) at least this
TT_LEADER_RS = 85                 # 5 stars: RS at least this ...
TT_LEADER_MAX_BELOW_HIGH_PCT = 15.0   # ... within this % of the 52-week high ...
TT_LEADER_RISING_DAYS = 105       # ... 200-day higher than this many trading days ago (~5 months) ...
TT_MAX_EXTENDED_PCT = 25.0        # ... close at most this % above the 50-day (not extended) ...
TT_TIGHT_ATR_RATIO = 0.8          # ... ATR(10) / ATR(50) at most this (volatility contracting) ...
TT_DRY_VOLUME_RATIO = 0.9         # ... and 10-day / 50-day average volume at most this (drying up).
                                  # Both ratios are community conventions, not Minervini's numbers
# 3 stars: 7 of the 8 rules, the one missing being one of these.
TT_NEAR_MISS_RULES = ("near_52w_high", "relative_strength", "ma200_rising")
# The RS rating's reference (strength_service.py: not a Trend Template setting, so not TT_).
RS_REFERENCE_FUND = "SPY"         # RS ratings rank each stock against this fund's companies
                                  # (any fund with a holdings source; SPY = the S&P 500)
RS_REFERENCE_SECONDS = 3600       # rebuild the reference this often (kept in storage, shared)


# ---------------------------------------------------------------- RSI(2) pullback (Connors)
# A short, sharp dip inside a long-term uptrend, rated 1-5 (rules: algorithms/rsi2_pullback.py,
# top of the file). Each stock is rated on its own; 4 = a YES.
RSI2_LOOKBACK_DAYS = 400          # enough for the 200-day average and 21 days of its slope
RSI2_CHART_RANGE = "1m"           # the dip is days old: a month shows it best
RSI2_RSI_PERIOD = 2               # RSI length in days (Connors: 2)
RSI2_TREND_SMA = 200              # fits the pattern: close above this moving average
RSI2_EXIT_SMA = 5                 # the usual exit (a close back above it)
RSI2_MAX_RSI = 10.0               # 4 stars: RSI at or below this
RSI2_DEEP_RSI = 5.0               # 5 stars: Connors' own cut-off ...
RSI2_DEEP_CUM_RSI = 35.0          # ... and RSI(2) of the last 2 days adding up to at most this
RSI2_TREND_RISING_DAYS = 21       # ... and the 200-day average higher than this many days ago
RSI2_DIP_RSI = 25.0               # 3 stars: dipping toward oversold
RSI2_WATCH_RSI = 50.0             # 2 stars: below the 5-day average and RSI at most this
RSI2_RECENT_DAYS = 3              # 2 stars also: oversold this recently and already bounced
RSI2_MIN_PRICE = 5.0              # below this: low_price (left out). Our convention, not Connors'
RSI2_MIN_DOLLAR_VOLUME = 20e6     # 20-day average close x volume below this: thin_trading
RSI2_VOLUME_DAYS = 20             # days averaged for the dollar volume


# ---------------------------------------------------------------- P/E ratio
# Price / trailing-twelve-month EPS, rated against the stock's own last HISTORY_YEARS of P/Es
# (rules: algorithms/pe_ratio.py, top of the file). How old "latest earnings" may be:
# EARNINGS_MAX_AGE_DAYS below (or set PE_EARNINGS_MAX_AGE_DAYS).
PE_LOOKBACK_DAYS = 10             # daily closes for today's P/E (10 days covers holidays)
PE_CHART_RANGE = "5y"             # company links open the chart on the history the rating uses
PE_MIN_HISTORY_WEEKS = 104        # fewer weekly P/Es = a young company: rated on P/E alone, capped
PE_QUARTER_REPORT_LAG_DAYS = 45   # a quarter's earnings count from period end + this (10-Q deadline) ...
PE_ANNUAL_REPORT_LAG_DAYS = 90    # ... a fiscal year's from period end + this (10-K deadline),
                                  # or from its filing date, if known and sooner
PE_CHEAP_PCT = 25.0               # YES: P/E at or below this percentile of its own history ...
PE_FAIR_PCT = 50.0                # 3 stars: at or below its own median
PE_DEAR_PCT = 75.0                # 2 stars: at or below this; above = 1
PE_STRONG_GROWTH_PCT = 10.0       # 5 stars: twelve-month EPS up at least this % ...
PE_STRONG_MAX_PEG = 1.0           # ... P/E / growth at most this ...
PE_STRONG_MAX_PE = 25.0           # ... and a P/E at most this
PE_TRAP_DECLINE_PCT = -25.0       # EPS down more than this: 1 star (a likely value trap)
PE_MAX_MEANINGFUL = 100.0         # P/E above this: 1 star (earnings too small to mean much)
PE_MIN_PLAUSIBLE = 1.0            # P/E below this: suspect_earnings (left out)
PE_MAX_TTM_JUMP = 10.0            # TTM over this many times the year before (or under 1/this): suspect
PE_YOUNG_MAX_RATING = 3           # young companies: never rated above this (never a YES)
PE_YOUNG_CHEAP_PE = 15.0          # young: 3 stars at or below this P/E (and earnings not shrinking)
PE_YOUNG_FAIR_PE = 25.0           # young: 2 stars at or below this


# ---------------------------------------------------------------- data besides prices (NEEDS)
# Earnings per share, from companies' 10-K/10-Q filings at the SEC. Needs CONTACT_USER_AGENT set
# (see .env.example). Stock splits (from Alpaca) put the filed EPS in today's shares.
HISTORY_YEARS = 5                 # years of weekly prices (split-adjusted) loaded for histories
EARNINGS_SOURCE = "sec_edgar"     # a name in backend/sources/SOURCES (sources/sec_edgar.py)
EARNINGS_CONCEPTS = (             # SEC XBRL tags, in order of preference for each period
    "EarningsPerShareDiluted",            # the standard for P/E
    "EarningsPerShareBasicAndDiluted",    # companies with no dilution report one figure
    "EarningsPerShareBasic",
)
EARNINGS_REFRESH_HOURS = 24       # re-download SEC data after this long (filings come quarterly)
EARNINGS_OLD_FRAME_REFRESH_DAYS = 30   # SEC frames for periods that ended 2+ years ago
EARNINGS_MAX_AGE_DAYS = 200       # twelve-month EPS whose latest period ended longer ago than
                                  # this before the price date is out of date (10-Qs are due
                                  # 40-45 days after a quarter)
SPLITS_LOOKBACK_DAYS = 7 * 365    # splits this recent are applied to filed EPS (covers every
                                  # filing a HISTORY_YEARS history can come from)
SPLITS_REFRESH_HOURS = 6          # re-check Alpaca for new splits after this long


# ---------------------------------------------------------------- column guides (info pages)
# One page per results column, explaining every signal it can show:
#   /algorithms/<algo>/info            the list of them
#   /algorithms/<algo>/info/<column>   templates/algorithms/guides/<algo>/<column>.html
# Each column's header in the results table links to its page. (column, title, one line)
# An algorithm not listed here has no guides.
COLUMN_GUIDES = {
    "fibonacci": [
        ("rating", "Rating", "How strong the setup is, from 1 to 5 stars."),
        ("distance", "Distance", "How far today's price is from the Fibonacci level."),
        ("level", "Price → Level", "Today's price, the level, and the zone around it."),
        ("rally", "Rally", "The rally the level is measured on, and how much of it is retraced."),
        ("stage", "Stage", "Where the price is against the zone: bouncing, at the level, and so on."),
        ("support", "Support", "Other reasons the price might hold at the level."),
        ("signal", "Signal", "YES or NO, and every reason a stock gets a NO."),
    ],
    "rsi2_pullback": [
        ("rating", "Rating", "How deep and how ready to bounce the dip is, from 1 to 5 stars."),
        ("rsi", "RSI(2)", "How hard the stock has sold off over the last two days, from 0 to 100."),
        ("cum_rsi", "2-day RSI", "Today's RSI(2) plus yesterday's: two days of selling, not one bad day."),
        ("exit", "Exit at", "The 5-day average a bounce usually reaches, and the price against it."),
        ("signal", "Signal", "YES or NO, and every reason a stock gets a NO or is left out."),
    ],
    "trend_template": [
        ("rating", "Rating",
         "How strong the uptrend is, and whether it's a leader in a tight base, from 1 to 5 stars."),
        ("rs", "RS", "12-month strength, ranked 1-99 against one fixed set of stocks."),
        ("base", "Base", "Whether the latest days are tight and quiet: volatility contracting, volume drying up."),
        ("rules", "Rules", "How many of Minervini's eight rules the stock passes, and which it fails."),
        ("signal", "Signal", "YES or NO, and every reason a stock gets a NO or is left out."),
    ],
    "pe_ratio": [
        ("rating", "Rating", "How cheap the stock is for itself, from 1 to 5 stars."),
        ("pe", "P/E", "Today's price over the last twelve months' earnings per share."),
        ("pe_range", "vs own 5y", "Where today's P/E falls among the stock's own last five years."),
        ("growth", "EPS growth", "Twelve-month earnings now against a year ago, and the PEG."),
        ("signal", "Signal", "YES or NO, and every reason a stock gets a NO or is left out."),
    ],
}


# ---------------------------------------------------------------- where each method comes from
# Shown under each algorithm's explanation ("Method: ..."). (text, link); link "" = no link.
METHOD_SOURCES = {
    "fibonacci": [
        ("Fibonacci Retracements, StockCharts ChartSchool",
         "https://chartschool.stockcharts.com/table-of-contents/chart-analysis/chart-annotation-tools/fibonacci-retracements"),
        ("ZigZag (finding the swing a retracement is measured on), StockCharts ChartSchool",
         "https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-overlays/zigzag"),
        ("Average True Range (the zone around the level), StockCharts ChartSchool",
         "https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-indicators/average-true-range-atr-and-average-true-range-percent-atrp"),
        ("Carolyn Boroden, Fibonacci Trading (McGraw-Hill, 2008): confirmation and Fibonacci clusters", ""),
        ("Constance Brown, Technical Analysis for the Trading Professional (1999): RSI ranges in uptrends", ""),
    ],
    "trend_template": [
        ("Mark Minervini, Trade Like a Stock Market Wizard (McGraw-Hill, 2013), chapter 5", ""),
        (f"The RS rating here is an open stand-in for IBD's proprietary one: weighted 3-, 6-, 9- and "
         f"12-month performance, ranked against the {RS_REFERENCE_FUND} companies", ""),
        ("IBD-style RS rating (a percentile against a whole market, not one fund), TradingView",
         "https://www.tradingview.com/script/SHE1xOMC-Relative-Strength-IBD-Style"),
        ("The base: volatility contracting and volume drying up (community definitions of Minervini's "
         "VCP, not his own numbers), TradingView",
         "https://www.tradingview.com/script/22JWROvE-Mark-Minervini-s-Trend-Template"),
    ],
    "rsi2_pullback": [
        ("Larry Connors & Cesar Alvarez, Short Term Trading Strategies That Work (2008)", ""),
        ("RSI(2), StockCharts ChartSchool",
         "https://chartschool.stockcharts.com/table-of-contents/trading-strategies-and-models/trading-strategies/rsi-2"),
        ("Cumulative RSI (two days of selling, not one bad day), Autochartist",
         "https://trader.autochartist.com/?p=66427"),
        ("ConnorsRSI (the down streak), StockCharts ChartSchool",
         "https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-indicators/connorsrsi"),
    ],
    "pe_ratio": [
        ("Earnings per share from company 10-K and 10-Q filings, SEC EDGAR XBRL data",
         "https://www.sec.gov/os/accessing-edgar-data"),
        ("Trailing twelve months = last fiscal year + this year-to-date - last year's same "
         "year-to-date (or the last four quarters)", ""),
        ("P/E relative: today's P/E against the company's own five-year range, AAII",
         "https://www.aaii.com/stockideas/article/87473-pe-relative-screening-approach"),
        ("Value traps: cheap stocks whose earnings keep falling, Stockopedia",
         "https://www.stockopedia.com/academy/articles/value-traps-how-to-avoid-bargain-stocks-that-might-never-recover"),
    ],
}


# ---------------------------------------------------------------- display
# Company logos in the result tables, "{symbol}" filled in; "" = initials only. Initials only by the
# owner's decision (2026-12-15): logos need a licensed source served from our own origin
# (docs/launch-readiness.md L2). Never set this to a third party's hotlink: every visitor's
# browser would contact it. Missing logos fall back to initials automatically.
LOGO_URL = ""


# ---------------------------------------------------------------- the feature
# Its banner tab and home-page panel (which features show: core/config.py BANNER_FEATURES, HOME_PANELS)
TITLE = "Algorithms"
DESCRIPTION = "Run signals across a whole fund"
ACCENT = "--panel-accent-algorithms"   # its panel icon's color: a token in frontend/core/static/css/themes/


# ---------------------------------------------------------------- page text
PAGE_TITLE = "Algorithms"
PAGE_SUBTITLE = "Run a signal across every company in a fund, or on one stock."
# The "Run on" search tab: any stock (or any fund that isn't a button) by ticker or name. The
# page opens on it (while DEFAULT_FUND runs). Position: 0 = first; 1 = between Funds and Sectors.
SEARCH_TAB = "Search"
SEARCH_TAB_HINT = "Any stock or fund"
SEARCH_TAB_POSITION = 1
SEARCH_PLACEHOLDER = "A stock or any fund, e.g. Apple, NVDA or SOXX"
LINK_TEXT = "Run algorithms on {symbol}"   # other pages' link to the default algorithm on a ticker
PICKER_LABEL = "Algorithms"       # the row of algorithm buttons, for screen readers
RUN_ON_LABEL = "Run on"           # the "Run on" tabs, for screen readers
STANDS_IN_TEXT = "{name} (in place of {funds})"   # a fund button's tooltip when it stands in for others
# "How it works", behind the info button at the end of the algorithm picker: what the run checks,
# then the algorithm's own explanation (frontend methods/<key>.html), then METHOD_SOURCES.
ABOUT_TEXTS = {
    "title": "How {title} works",
    "stock": "Checks {symbol} ({name}) on its own.",
    "fund": "Checks the largest holdings (up to {max}) of {symbol} ({name}).",
    "method": "Method:",
}
# The page's words around the results table (the table's own: RESULTS_TEXTS).
PAGE_TEXTS = {
    "running_stock": "Running on {symbol}…",
    "running_fund": "Running on up to {max} companies in {symbol}…",
    "stale": "These results couldn't be refreshed just now; they're from the last successful run.",
    "top": "Top setups",
    "column_guide": "What the {label} column means",   # a column header's link to its guide
}
# The results table's columns every algorithm has (each algorithm adds its own between rating
# and signal: frontend methods/<key>.html columns()).
COLUMN_LABELS = {"company": "Company", "rating": "Rating", "signal": "Signal"}
# Messages shown instead of results.
NO_DEFAULT_MESSAGE = "Pick a fund or search for a stock to run this on."   # DEFAULT_FUND not found
SEARCH_EMPTY_MESSAGE = "Type a fund or a stock."
SEARCH_NO_MATCH_MESSAGE = 'No fund or stock matched "{query}".'
NOTICE_TEXTS = {
    "hint": 'Pick a fund above, or search any fund or stock by ticker or name (e.g. XLK, "SPDR technology", Apple).',
    "unavailable": "{symbol} can't be run yet.",            # a fund with no holdings source
    "no_source": "There's no holdings data source for {name}, so its companies aren't known. {supported} work today.",
    "stand_in": "The closest fund that can be run:",
}
# The results' own words, around every algorithm's (its TEXTS): the summary line ("15 companies
# checked · 9 fit · 2 YES · showing 9"), how a rating changed, the note when no company fits,
# and the spinner and errors of a run. algorithms.js fills in each {name}.
RESULTS_TEXTS = {
    "companies": {"one": "{n} company", "other": "{n} companies"},
    "summary": {"checked": "{companies} checked", "fit": "{n} fit", "yes": "{n} YES", "shown": "showing {n}"},
    "stars": "Rated {n} of 5",                                    # the stars, for screen readers
    "change": {"new": "new", "up": "↑ from {n}", "down": "↓ from {n}"},
    "left_out": {"stock": "{symbol} doesn't fit this algorithm",
                 "fund": "None of the {companies} in {fund} fit this algorithm right now"},
    "running": "{seconds}s so far, first runs on big funds can take a minute",
    "gave_up": "This is taking much longer than usual. Try again in a few minutes.",
    "failed": "Couldn't run the algorithm.",
}
