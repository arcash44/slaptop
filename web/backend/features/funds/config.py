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
FUNDS = ["SPY", "DIA", "SPTM", "SPYG", "XLK", "XSD", "SPSM"]

DEFAULT_FUND = "SPY"   # selected when /funds opens (must be one of FUNDS)

# Each fund's short name, everywhere on the site: this toggle bar, the algorithms page's fund
# buttons, messages. A fund not listed here shows its full name.
FUND_LABELS: Dict[str, str] = {
    "SPTM": "Total US (S&P 1500)",        # 1,500 companies
    "SPY":  "S&P 500",                    # 500
    "DIA":  "Dow Jones",                  # 30
    "SPYG": "Large-cap growth",
    "MDY":  "Mid caps (S&P 400)",         # 400
    "SPSM": "Small caps (S&P 600)",       # 600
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


# ---------------------------------------------------------------- home-page tile
TILE_TITLE = "Funds"
TILE_DESCRIPTION = "What's inside the big indexes"
TILE_ORDER = 10                        # position among tiles (lower = first)
TILE_ACCENT = "--tile-accent-funds"    # color token, set in frontend/core/static/css/themes/


# ---------------------------------------------------------------- page text
PAGE_TITLE = "Funds"
PAGE_SUBTITLE = "The major indexes and every company inside them, by weight."
SEARCH_PLACEHOLDER = "Search another fund, e.g. XLK or Vanguard"
SEARCH_HINT = 'Try a ticker like XLK or DIA, or a name like "SPDR technology".'
SEARCH_EMPTY_MESSAGE = "Type a fund name or ticker."
SEARCH_NO_MATCH_MESSAGE = 'No fund matched "{query}".'
LINK_TEXT = "See what's in {symbol}"     # other pages' link to a fund's holdings


# ---------------------------------------------------------------- holdings table
SHOW_WEIGHT_BARS = True   # the bar next to each weight
MAX_ROWS = 0              # holdings listed per fund; 0 = all of them
TOP_N_SUMMARY = 10        # the "Top 10 = 36%" figure above the table
OTHER_SECTOR = "Other"    # sector name for companies the issuer gives none
OTHER_LABEL = "Cash and other holdings"   # heading above cash, futures and holdings not listed in the US
CONCENTRATION_HINT = ("How many equal-weight stocks the fund behaves like (1 / the sum of "
                      "squared weights). Far below the number of companies = concentrated.")


# ---------------------------------------------------------------- today's move
# The card above the table: the fund's approximate move today, and the holdings that moved it
# most. Prices for all of them come in one snapshot request (2 Alpaca calls on the free plan).
MOVERS_HOLDINGS = 100     # checked over this many largest companies (most of any fund's weight)
MOVERS_SHOWN = 5          # holdings listed as pushing up, and as pulling down
MOVERS_CACHE_SECONDS = 60   # reuse a fund's prices this long, for every visitor and copy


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
    "SPYG": ("QQQ", "QQQM", "ONEQ", "VUG"),        # no SPDR tracks the Nasdaq or Nasdaq-100;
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

HOLDINGS_REFRESH_HOURS = 12      # re-download a fund's holdings after this long (issuers publish
                                 # daily); if a download fails, the last copy is shown, marked
                                 # as not refreshed
HOLDINGS_CACHE_SECONDS = 600     # keep the sorted holdings in memory this long
