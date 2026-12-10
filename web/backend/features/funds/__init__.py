"""
Funds feature: the biggest ETFs and every company inside them, by weight.

    backend/features/funds/    config.py  <- SETTINGS: displayed funds, fund labels, page text, table, sources
                               service.py (FundsService: funds, fund search, holdings, the pages)
                               pages.py, api.py: the routes, which only call `funds`
                               holdings come from backend/sources/ (ssga.py), per ISSUER_SOURCES
    frontend/features/funds/   templates/funds/*.html, static/ (funds.css, funds.js, icon.svg)
"""
from ...core.features import Feature
from . import config
from .api import router as api_router
from .pages import router as page_router
from .service import funds

feature = Feature(
    key="funds",
    title=config.TILE_TITLE,
    description=config.TILE_DESCRIPTION,
    page_router=page_router,
    api_router=api_router,
    order=config.TILE_ORDER,
    styles=["funds.css"],
    scripts=["funds.js"],
    accent=config.TILE_ACCENT,
    link_for=funds.link,                      # other pages link to a fund's holdings
)
