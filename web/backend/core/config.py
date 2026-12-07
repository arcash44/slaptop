"""
Core settings: the site-wide text and the landing page. Plain values only, like every
feature's config.py. (Environment-driven settings live in backend/settings.py.)
"""
from __future__ import annotations

# ---------------------------------------------------------------- the site
TAGLINE = "Look up any US stock or ETF."
DESCRIPTION = ("Stock prices and charts, what's inside the big index funds, and signals "
               "like P/E and Fibonacci run across a whole fund.")   # search engines, link previews

# Shown under every page and on the credits page (features/credits/config.py uses these).
DATA_NOTICE = "Live prices come from IEX; full-market (SIP) data may be delayed 15 minutes."
ADVICE_NOTICE = "Not investment advice."
FOOTER = f"Market data from Alpaca. {DATA_NOTICE} {ADVICE_NOTICE}"

# ---------------------------------------------------------------- landing page
# "Try ..." links under the search box. A ticker (all caps) opens its page directly; anything
# else goes through search, as if typed.
HOME_EXAMPLES = ["AAPL", "NVDA", "SPY", "tesla"]

# ---------------------------------------------------------------- search engines
ROBOTS = "User-agent: *\nDisallow: /api/\nDisallow: /search\n"     # served at /robots.txt
