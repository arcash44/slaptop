"""
Core settings: the app's name, the site-wide text, the banner, the footer, the landing page,
search and the error page. Plain values only, like every feature's config.py.
(Environment-driven settings live in backend/settings.py.)
"""
from __future__ import annotations

# ---------------------------------------------------------------- the site
APP_NAME = "slaptop"            # the banner, page titles, link previews, the API docs, /healthz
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
BANNER_LABEL = "Sections"       # the banner's links, for screen readers
THEME_TOGGLE_LABEL = "Toggle dark mode"   # the light/dark switch at its right edge (and on hover)

# ---------------------------------------------------------------- footer
# The feature pages linked in every page's footer, after FOOTER, by feature key, left to right.
FOOTER_FEATURES = ["credits"]

# ---------------------------------------------------------------- links between features
# The features whose page for a ticker other pages link to (Feature.link_for), in this order:
# a stock's page lists its fund holdings, then its algorithms.
TICKER_LINKS = ["funds", "algorithms", "stocks"]

# ---------------------------------------------------------------- landing page
# The page, top to bottom: the greeting and today's date, each HOME_SECTIONS feature's section,
# then the HOME_PANELS.

# The greeting, by the visitor's own clock (js/greeting.js): each starts at its hour (0-23) and
# lasts until the next one; before the first, the last one still holds (late night is evening).
GREETINGS = [[5, "Good morning"], [12, "Good afternoon"], [17, "Good evening"]]
GREETING_DEFAULT = "Welcome"    # the heading until the visitor's clock picks one of GREETINGS
                                # (and without JavaScript)
# Today's date under it, in the visitor's time zone (Intl.DateTimeFormat options):
# "Tuesday, December 15, 2026".
DATE_FORMAT = {"weekday": "long", "month": "long", "day": "numeric", "year": "numeric"}

# The features whose own section (their Feature.home_section) shows under the date, by feature
# key, top to bottom. A turned-off feature is left out.
HOME_SECTIONS = ["funds"]

# The panels stacked on the home page, by feature key, top to bottom: each shows the feature's
# icon, TITLE and DESCRIPTION (its config.py) and links to its page. A turned-off feature is
# left out.
HOME_PANELS = ["funds", "algorithms"]
HOME_PANELS_LABEL = "Explore"   # the panels, for screen readers

# A search that found nothing (the home page, under the greeting; core/search.py).
NO_MATCH_TEXTS = {
    "empty": "Type a ticker or company name.",                                  # nothing typed
    "none": 'No stock matched "{query}". Try a ticker like AAPL or a company name.',
    "suggestions": "Did you mean:",                     # before the list of close matches
}
NO_MATCH_SUGGESTIONS = 5        # close matches listed

# ---------------------------------------------------------------- search
MAX_QUERY_LENGTH = 64           # longest search text accepted, in every search box and search API
SEARCH_LABEL = "Search stocks"  # the banner's search box, for screen readers
SEARCH_PLACEHOLDER = "Search ticker or company"   # shown in it while it's empty

# ---------------------------------------------------------------- dialogs
DIALOG_CLOSE_LABEL = "Close"    # every popup's × button (partials/dialog.html), for screen readers

# ---------------------------------------------------------------- error page
ERROR_TEXTS = {
    "not_found": "Page not found.",       # under "404"
    "home": "Go to the home page",        # its button
}

# ---------------------------------------------------------------- search engines
# Served at /robots.txt. Stock pages are closed to crawlers too: each one calls Alpaca on a
# cache miss, and Alpaca's data may not be republished (docs/launch-readiness.md L1).
ROBOTS = "User-agent: *\nDisallow: /api/\nDisallow: /search\nDisallow: /stock/\n"

# ---------------------------------------------------------------- outside calls
ALPACA_QUICK_MAX_WAIT_SECONDS = 5   # a visitor's request waits at most this long for room in the
                                    # Alpaca budget, then gets MARKET_TEXTS["busy"]
# What a visitor reads when Alpaca fails ("failed", HTTP 502), its budget had no room in time
# ("busy", HTTP 503) or there are no Alpaca keys yet ("no_keys", HTTP 503), on any page or API
# answer that needed market data (sources/market.py).
MARKET_TEXTS = {
    "failed": "Market data provider error. Try again shortly.",
    "busy": "Lots of people are looking right now. Try again in a few seconds.",
    "no_keys": "Market data isn't connected yet: this copy of the site has no Alpaca keys.",
}
