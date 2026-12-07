"""
Credits settings: everything the /credits page lists. Plain values only.

Keep this in step with what the site actually uses. Open-source licenses (MIT, BSD,
Apache-2.0) let us use and ship this software freely; what they ask in return is that
we keep their copyright and license notices and credit them, which this page does.
"""
from __future__ import annotations

from dataclasses import dataclass

from ...core import config as site          # the site-wide notices (also in the page footer)


@dataclass(frozen=True)
class Credit:
    name: str
    use: str            # what the site uses it for
    license: str = ""   # SPDX id, e.g. "MIT"; "" for data sources and methods
    url: str = ""       # project / source home page
    notice: str = ""    # extra attribution the license or terms ask for, shown with it
    package: str = ""   # its name in a requirements file (tests check every one is listed)


# ---------------------------------------------------------------- the feature
SHOW_TILE = False         # linked from every page's footer, not a home-page bubble
ORDER = 1000              # last in any list of features

PAGE_TITLE = "Credits & licenses"
PAGE_INTRO = ("This site is built on open-source software and outside data. "
              "Thank you to everyone who makes these available.")

# Each license's full text, linked from the license name.
LICENSE_URLS = {
    "MIT": "https://opensource.org/license/mit",
    "BSD-2-Clause": "https://opensource.org/license/bsd-2-clause",
    "BSD-3-Clause": "https://opensource.org/license/bsd-3-clause",
    "Apache-2.0": "https://www.apache.org/licenses/LICENSE-2.0",
    "LGPL-3.0": "https://www.gnu.org/licenses/lgpl-3.0.html",
}

# ---------------------------------------------------------------- in the browser
# Files shipped to visitors. Their license headers are kept in the files themselves.
BROWSER = [
    Credit("TradingView Lightweight Charts", "Stock price charts", "Apache-2.0",
           "https://www.tradingview.com/lightweight-charts/",
           notice="TradingView Lightweight Charts™, Copyright (c) 2025 TradingView, Inc. "
                  "https://www.tradingview.com/. The TradingView logo on each chart is kept on "
                  "as the license's attribution."),
]

# ---------------------------------------------------------------- on the server
# Python packages (web/requirements.txt, server/requirements.txt, alpaca/pyproject.toml).
SERVER = [
    Credit("TA-Lib", "Technical indicators: moving averages, RSI, rate of change, slope",
           "BSD-2-Clause", "https://github.com/ta-lib/ta-lib-python",
           notice="Python wrapper by John Benediktsson. Includes the TA-Lib C library "
                  "(BSD-3-Clause, https://ta-lib.org) by Mario Fortier.", package="TA-Lib"),
    Credit("pandas", "Price tables and rankings", "BSD-3-Clause", "https://pandas.pydata.org", package="pandas"),
    Credit("NumPy", "Number crunching", "BSD-3-Clause", "https://numpy.org", package="numpy"),
    Credit("alpaca-py", "Talks to Alpaca's market data API", "Apache-2.0",
           "https://github.com/alpacahq/alpaca-py", package="alpaca-py"),
    Credit("FastAPI", "Web framework", "MIT", "https://fastapi.tiangolo.com", package="fastapi"),
    Credit("Starlette", "Web toolkit under FastAPI", "BSD-3-Clause", "https://www.starlette.io"),
    Credit("Pydantic", "Data validation", "MIT", "https://docs.pydantic.dev"),
    Credit("Jinja", "Page templates", "BSD-3-Clause", "https://jinja.palletsprojects.com", package="jinja2"),
    Credit("Uvicorn", "Web server", "BSD-3-Clause", "https://www.uvicorn.org", package="uvicorn"),
    Credit("SQLAlchemy", "Database", "MIT", "https://www.sqlalchemy.org", package="sqlalchemy"),
    Credit("Requests", "Downloads fund holdings", "Apache-2.0", "https://requests.readthedocs.io", package="requests"),
    Credit("openpyxl", "Reads fund holdings spreadsheets", "MIT", "https://openpyxl.readthedocs.io", package="openpyxl"),
    Credit("python-dotenv", "Local settings", "BSD-3-Clause",
           "https://github.com/theskumar/python-dotenv", package="python-dotenv"),
]

# AWS deployment only (cloud/requirements.txt); not used by ./run.sh.
CLOUD = [
    Credit("redis-py", "Shared cache on AWS (ElastiCache)", "MIT",
           "https://github.com/redis/redis-py", package="redis"),
    Credit("Boto3", "File storage on AWS (S3)", "Apache-2.0",
           "https://github.com/boto/boto3", package="boto3"),
    Credit("Psycopg", "Postgres database on AWS (RDS)", "LGPL-3.0", "https://www.psycopg.org",
           package="psycopg",
           notice="Used unmodified, as a separately installed library."),
]

# ---------------------------------------------------------------- data
DATA = [
    Credit("Alpaca", "Market data: prices, charts and the list of tradable companies",
           url="https://alpaca.markets",
           notice=site.DATA_NOTICE),
    Credit("State Street Global Advisors", "Daily holdings of SPDR funds",
           url="https://www.ssga.com"),
    Credit("U.S. Securities and Exchange Commission (EDGAR)",
           "Earnings per share from companies' 10-K and 10-Q filings (P/E ratios)",
           url="https://www.sec.gov/os/accessing-edgar-data",
           notice="U.S. government data, free to use."),
    Credit("Financial Modeling Prep", "Company logos", url="https://financialmodelingprep.com"),
]

# ---------------------------------------------------------------- methods
# Each algorithm also cites its own sources on its page (algorithms feature, METHOD_SOURCES).
METHODS = [
    Credit("Fibonacci retracements", "Algorithms: Fibonacci golden ratio",
           url="https://chartschool.stockcharts.com/table-of-contents/chart-analysis/"
               "chart-annotation-tools/fibonacci-retracements"),
    Credit("Mark Minervini, Trade Like a Stock Market Wizard (2013)", "Algorithms: Trend Template"),
    Credit("Larry Connors & Cesar Alvarez, Short Term Trading Strategies That Work (2008)",
           "Algorithms: RSI(2) pullback",
           url="https://chartschool.stockcharts.com/table-of-contents/trading-strategies-and-models/"
               "trading-strategies/rsi-2"),
    Credit("Price/earnings ratio on trailing-twelve-month earnings", "Algorithms: P/E ratio"),
]

DISCLAIMER = (f"{site.ADVICE_NOTICE} Algorithms flag patterns; they don't predict prices.")
