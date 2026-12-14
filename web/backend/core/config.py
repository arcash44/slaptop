"""
Core settings: the app's name, the site-wide text, the banner and the landing page. Plain
values only, like every feature's config.py. (Environment-driven settings live in
backend/settings.py.)
"""
from __future__ import annotations

# ---------------------------------------------------------------- the site
APP_NAME = "slaptop"            # the banner, page titles, link previews, the API docs, /healthz
TAGLINE = "Look up any US stock or ETF."
DESCRIPTION = ("Stock prices and charts, what's inside the big index funds, and signals "
               "like P/E and Fibonacci run across a whole fund.")   # search engines, link previews

# Shown under every page and on the credits page (features/credits/config.py uses these).
DATA_NOTICE = "Live prices come from IEX; full-market (SIP) data may be delayed 15 minutes."
ADVICE_NOTICE = "Not investment advice."
FOOTER = f"Market data from Alpaca. {DATA_NOTICE} {ADVICE_NOTICE}"

# What a page says when a request to the API fails and the answer has no message of its own
# (core/static/js/fetch.js reads them from <body data-request-messages>).
REQUEST_MESSAGES = {
    "busy": "Too many requests in a short time. Wait a moment and try again.",       # 429
    "unavailable": "A data source didn't answer. Try again in a moment.",           # 502, 503, not JSON
    "slow": "This is taking longer than usual. Try again in a minute.",             # 504, timed out
    "failed": "Something went wrong on our side. Try again in a moment.",          # other 5xx
    "rejected": "That request didn't work.",                                        # other 4xx
    "offline": "Couldn't reach the server. Check your connection and try again.",   # no answer
}

# ---------------------------------------------------------------- banner
# The feature pages linked from the banner at the top of every page, by feature key (its folder
# name in backend/features/), left to right. A turned-off feature (DISABLED_FEATURES) is left out.
BANNER_FEATURES = ["funds", "algorithms"]

# ---------------------------------------------------------------- landing page
# The panels stacked on the home page, by feature key, top to bottom: each shows the feature's
# icon, TITLE and DESCRIPTION (its config.py) and links to its page. A turned-off feature is
# left out.
HOME_PANELS = ["funds", "algorithms"]

# "Try ..." links under the search box. A ticker (all caps) opens its page directly; anything
# else goes through search, as if typed.
HOME_EXAMPLES = ["AAPL", "NVDA", "SPY", "tesla"]

# ---------------------------------------------------------------- search engines
ROBOTS = "User-agent: *\nDisallow: /api/\nDisallow: /search\n"     # served at /robots.txt
