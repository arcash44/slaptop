"""
Funds feature: the biggest ETFs and every company inside them, by weight.

    backend/features/funds/    config.py  <- SETTINGS: displayed funds, page text, table, sources
                               pages.py, api.py, service.py (holdings, fund search)
                               holdings come from backend/sources/ (ssga.py), per ISSUER_SOURCES
    frontend/features/funds/   templates/funds/*.html, static/ (funds.css, funds.js, icon.svg)
"""
from ...core.features import Feature
from . import config
from .api import router as api_router
from .pages import router as page_router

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
)
