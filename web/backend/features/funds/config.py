"""
Funds feature settings: the one file to edit to change what this feature shows.

Everything here is plain values. The rest of the package reads them, so you
never need to touch service.py, the templates, or the JS for these changes.
After editing, the dev server (./run.sh) reloads by itself.
"""
from __future__ import annotations

from typing import Dict, Tuple

# ---------------------------------------------------------------- displayed funds
# The toggle bar, left to right. Each index is shown through an ETF that tracks it,
# because an index itself has no holdings file. Add, remove, or reorder freely.
#
# Every fund here needs a holdings source (ISSUER_SOURCES below); funds without one are
# shown through a stand-in (STAND_INS below).
# The indexes are shown through the SPDR funds that track them (docs/launch-readiness.md F5).
FUNDS = ["SPY", "DIA", "QNDX", "SPTM", "SPYG", "XLK", "XSD"]

DEFAULT_FUND = "SPY"   # selected when /funds opens (must be one of FUNDS)

# Each fund's short name, everywhere on the site: this toggle bar, the algorithms page's fund
# buttons, messages. A fund not listed here shows its full name.
NASDAQ_100_LABEL = "Nasdaq-100"   # QNDX and QQQ track the same index, so they share one name
FUND_LABELS: Dict[str, str] = {
    "SPTM": "Total US (S&P 1500)",        # 1,500 companies
    "SPY":  "S&P 500",                    # 500
    "QNDX": NASDAQ_100_LABEL,             # 100
    "QQQ":  NASDAQ_100_LABEL,             # the home page's index row (no holdings source: STAND_INS)
    "DIA":  "Dow Jones",                  # 30
    "SPYG": "Large-cap growth",
    "MDY":  "Mid caps (S&P 400)",         # 400
    "SPSM": "Small caps (S&P 600)",       # 600 (no button: its sectors are almost all "Other")
    "XSD":  "Semiconductors",
    "XLK":  "Technology",
    "XLC":  "Communication",
    "XLY":  "Consumer discretionary",
    "XLF":  "Financials",
    "XLV":  "Health care",
    "XBI":  "Biotech",
    "XLI":  "Industrials",
    "XLE":  "Energy",
    "XLP":  "Consumer staples",
    "XLU":  "Utilities",
    "XLB":  "Materials",
    "XLRE": "Real estate",
}


# ---------------------------------------------------------------- the feature
# Its banner tab and home-page panel (which features show: core/config.py BANNER_FEATURES, HOME_PANELS)
TITLE = "Funds"
DESCRIPTION = "What's inside the big indexes"
ACCENT = "--panel-accent-funds"   # its panel icon's color: a token in frontend/core/static/css/themes/


# ---------------------------------------------------------------- page text
PAGE_TITLE = "Funds"
PAGE_SUBTITLE = "The major indexes and every company inside them, by weight."
SEARCH_PLACEHOLDER = "Search another fund, e.g. XLK or Vanguard"
SEARCH_HINT = 'Try a ticker like XLK or DIA, or a name like "SPDR technology".'
SEARCH_EMPTY_MESSAGE = "Type a fund name or ticker."
SEARCH_NO_MATCH_MESSAGE = 'No fund matched "{query}".'
LINK_TEXT = "See what's in {symbol}"     # other pages' link to a fund's holdings
TOGGLE_LABEL = "Choose a fund"           # the bar of FUNDS, for screen readers
BACK_LABEL = "All funds"                 # a fund off the bar: the link back to /funds
SEARCH_TITLE = "Fund search"             # the page title over a search's message
STAND_IN_LINK = "See {symbol} ({label}) →"   # a fund we can't show: the link to its stand-in


# ---------------------------------------------------------------- holdings table
SHOW_WEIGHT_BARS = True   # the bar next to each weight
MAX_ROWS = 0              # holdings listed per fund; 0 = all of them
TOP_N_SUMMARY = 10        # the "Top 10 = 36%" figure above the table
OTHER_SECTOR = "Other"    # sector name for companies with none (from the issuer or SECTOR_FUNDS)
OTHER_LABEL = "Cash and other holdings"   # heading above cash, futures and holdings not listed in the US
# The summary line above the table ("503 companies · Largest: NVDA 7.9% · Top 10 = 36.2% · ..."),
# the filters, and the line that replaces the table or sits above it. funds.js fills in each {name}.
HOLDINGS_TEXTS = {
    "filter": "Filter by company or ticker",                     # the text filter's placeholder
    "filter_label": "Filter holdings",                           # ...and its label, for screen readers
    "sectors_label": "Filter by sector",                         # the sector buttons, for screen readers
    "companies": {"one": "{n} company", "other": "{n} companies"},
    "largest": "Largest: {symbol} {weight}",
    "top": "Top {n} = {weight}",
    "behaves_like": "Behaves like {n} equal-weight stocks",
    "behaves_like_hint": ("How many equal-weight stocks the fund behaves like (1 / the sum of squared "
                          "weights). Far below the number of companies = concentrated."),   # on hover
    "as_of": "As of {date}",
    "stale": "Couldn't refresh today; showing the last copy",
    "source": "Source:",
    "loading": "Loading holdings…",
    "failed": "Couldn't load holdings.",
    "no_match": "No holdings match that filter.",
    "showing": "Showing {shown} of {total} companies",
}
# The table's columns, left to right: each key is a column funds.js knows how to fill (rank,
# company, symbol, weight; funds.css .funds__col-<key>), with its header. Reorder or remove freely.
HOLDINGS_COLUMNS = {"rank": "#", "company": "Company", "symbol": "Ticker", "weight": "Weight"}


# ---------------------------------------------------------------- today's move
# The card above the table: the fund's approximate move today, and the holdings that moved it
# most. Prices come in one snapshot request (2 Alpaca calls on the free plan) for the ones no
# other fund asked about within MOVERS_CACHE_SECONDS: each stock's price is shared by every fund.
MOVERS_HOLDINGS = 100     # checked over this many largest companies (most of any fund's weight)
MOVERS_SHOWN = 5          # holdings listed as pushing up, and as pulling down
MOVERS_CACHE_SECONDS = 60   # reuse each stock's price, and each fund's card, this long (every visitor and copy)
# The card's words ("Today · SPY about +0.84%", "NVDA +0.42 pts (+3.0%)", ...); funds.js fills
# in each {name}. "today" and "last" are named after the movers' session (movers_service.py).
MOVERS_TEXTS = {
    "today": "Today",
    "up": "Pushing up",                                         # the holdings lifting the fund most
    "down": "Pulling down",
    "last": "Last session",                                     # the market is closed today
    "title": "{when} · {fund} about {move}%",
    "mover": "{symbol} {points} pts ({change}%)",
    "covered": "From its largest companies, {weight} of the fund.",
    "delayed": "Prices may be delayed up to 15 minutes.",       # on Alpaca's free plan
}


# ---------------------------------------------------------------- the big indexes
# Today's move of the big US indexes in percent, on the home page under the date
# (templates/funds/_indexes.html), through the funds that track them (Alpaca has no index prices),
# each shown by its FUND_LABELS name. Left to right.
INDEX_FUNDS = ["DIA", "SPY", "QQQ"]
# The row's words (core js/quotes.js). "last" and "delayed" show in a note under it.
INDEX_TEXTS = {
    "label": "Today's markets",                 # what the row is, for screen readers
    "last": "At the last close.",               # the market is closed today
    "delayed": MOVERS_TEXTS["delayed"],         # on Alpaca's free plan
}
INDEX_REFRESH_SECONDS = 15   # how often the home page asks again; each answer is reused this long
                             # (every visitor and copy): 2 Alpaca calls per this many seconds at most
# The index row and the movers card stop asking after the close and start again at the next open.
# After the close they keep asking for the plan's price delay (15 minutes free, 0 paid) plus this
# margin, so the closing moves arrive first.
CLOSE_SETTLE_MARGIN_MINUTES = 5


# ---------------------------------------------------------------- fund search
SEARCH_SUGGESTIONS = 8    # suggestions in the dropdown
FEATURED_BOOST = 3        # score bonus so ties go to the funds in FUNDS
SEARCH_CACHE_SECONDS = 300   # reuse the suggestions for a query this long
SEARCH_POOL = 200         # matches ranked before the top ones are picked (wide, so FEATURED_BOOST
                          # can lift the toggle-bar funds)


# ---------------------------------------------------------------- data sources
# Which holdings source (a name in backend/sources/SOURCES) covers which issuer, matched
# against the fund's name. Add a line when you add a source, e.g. ("iShares", "ishares").
ISSUER_SOURCES = [
    ("SPDR", "ssga"),     # State Street: every SPDR ETF (SPY, DIA, XLK, ...)
]

# Issuer names recognized in fund names (shown under the fund title).
KNOWN_ISSUERS = ["SPDR", "iShares", "Vanguard", "Invesco", "Schwab", "ProShares", "Direxion",
                 "First Trust", "VanEck", "WisdomTree", "Global X", "JPMorgan", "Fidelity", "ARK"]

# Stand-ins: popular funds we CAN'T get holdings for, by the fund that tracks the same
# companies and that we can. Vanguard (VOO, VTI), Invesco (QQQ), iShares (SOXX, IWM) and
# Fidelity (ONEQ) block automated downloads. Looking one of them up (on any page: Funds,
# Algorithms) suggests its stand-in. One table for the whole site.
STAND_INS: Dict[str, Tuple[str, ...]] = {
    "SPY":  ("VOO", "IVV", "SPLG"),                # the same S&P 500 index
    "SPTM": ("VTI", "ITOT", "SCHB"),               # total US market
    "QNDX": ("QQQ", "QQQM"),                       # the same Nasdaq-100 index
    "SPYG": ("ONEQ", "VUG"),                       # no SPDR tracks the Nasdaq Composite;
                                                   # S&P 500 Growth holds the same leaders
    "MDY":  ("IJH", "VO"),                         # mid caps (S&P 400)
    "SPSM": ("IJR", "IWM", "VB"),                  # small caps (S&P 600)
    "XSD":  ("SOXX", "SMH"),
    "XLK":  ("VGT",),
    "XLC":  ("VOX",),
    "XLY":  ("VCR",),
    "XLF":  ("VFH",),
    "XLV":  ("VHT",),
    "XBI":  ("IBB",),
    "XLI":  ("VIS",),
    "XLE":  ("VDE",),
    "XLP":  ("VDC",),
    "XLU":  ("VPU",),
    "XLB":  ("VAW",),
    "XLRE": ("VNQ",),
}

# Each company's sector when the issuer gives none (State Street's files list "-" in their Sector
# column for almost every fund): the Select Sector SPDR fund it's in. Together they hold the
# S&P 500, split by GICS sector. Small caps (S&P 600) are in none of them, so they show as
# OTHER_SECTOR. Loaded like any fund's holdings (ISSUER_SOURCES), so each needs a source.
SECTOR_FUNDS: Dict[str, str] = {
    "XLB":  "Materials",
    "XLC":  "Communication Services",
    "XLE":  "Energy",
    "XLF":  "Financials",
    "XLI":  "Industrials",
    "XLK":  "Information Technology",
    "XLP":  "Consumer Staples",
    "XLRE": "Real Estate",
    "XLU":  "Utilities",
    "XLV":  "Health Care",
    "XLY":  "Consumer Discretionary",
}
# Funds whose own file still lists sectors (the same GICS names): their companies' sectors are
# used for the same companies in other funds (SPTM's mid caps), after SECTOR_FUNDS.
SECTOR_GIVING_FUNDS = ["MDY"]
SECTOR_FUNDS_CACHE_SECONDS = 24 * 3600   # rebuild each of those funds' sectors after this long
                                         # (membership changes only at index rebalances)

HOLDINGS_REFRESH_HOURS = 12      # re-download a fund's holdings after this long (issuers publish
                                 # daily); if a download fails, the last copy is shown, marked
                                 # as not refreshed
HOLDINGS_CACHE_SECONDS = 600     # keep the sorted holdings in memory this long
