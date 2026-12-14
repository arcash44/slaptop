"""
Stocks feature: the per-ticker page (price + chart). Reached from the search bar,
not from the banner or the home page.

    backend/features/stocks/   config.py  <- SETTINGS: chart ranges, default range, cache times
                               service.py (StocksService: quote, chart, the page)
                               pages.py, api.py: the routes, which only call `stocks`
    frontend/features/stocks/  templates/stocks/stock.html, static/ (stocks.css, stock-chart.js)
"""
from ...core.features import Feature
from . import config
from .api import router as api_router
from .pages import router as page_router
from .service import stocks

feature = Feature(
    key="stocks",
    title=config.TITLE,
    description=config.DESCRIPTION,
    page_router=page_router,
    api_router=api_router,
    styles=["stocks.css"],
    scripts=["stock-chart.js"],
    link_for=stocks.link,                     # other pages link to a ticker's price and chart
)
