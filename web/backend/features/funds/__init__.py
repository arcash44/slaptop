"""
Funds feature: the biggest ETFs and every company inside them, by weight.

    backend/features/funds/    config.py  <- SETTINGS: displayed funds, fund labels, page text, table, sources
                               service.py (FundsService -> funds: lookups, fund search, holdings)
                               stats.py (concentration, sectors, contributions: pure functions)
                               movers_service.py (MoversService -> movers: today's moves)
                               view_service.py (FundViewService -> views: URLs and the pages)
                               pages.py, api.py: the routes, which only call `views`, `funds`, `movers`
                               holdings come from backend/sources/ (ssga.py), per ISSUER_SOURCES
    frontend/features/funds/   templates/funds/ (page.html and its partials; _indexes.html, its
                               home-page section), static/ (funds.css, funds.js, icon.svg)
"""
from ...core.features import Feature
from . import config
from .api import router as api_router
from .pages import router as page_router
from .service import funds
from .view_service import views

feature = Feature(
    key="funds",
    title=config.TITLE,
    description=config.DESCRIPTION,
    page_router=page_router,
    api_router=api_router,
    styles=["funds.css"],
    scripts=["funds.js"],
    accent=config.ACCENT,
    home_section="funds/_indexes.html",       # the big indexes' move today
    jobs=[funds.sector_lookup],               # python -m server.warm: sector funds kept in storage
    link_for=views.link,                      # other pages link to a fund's holdings
)
