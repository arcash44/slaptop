"""
Credits feature: the open-source software and data sources the site uses, with their
licenses (each algorithm cites its methods on its own page). Linked from every page's footer; no home-page tile.

    backend/features/credits/    config.py  <- SETTINGS: everything the page lists, in SECTIONS
                                 pages.py
    frontend/features/credits/   templates/credits/credits.html, static/credits.css

Adding a dependency (web/requirements.txt, alpaca/pyproject.toml, a vendored file) or an
outside data source? Add it to config.py here too. tests/test_credits.py checks that every
package in the requirements files is listed.
"""
from ...core.features import Feature
from . import config
from .pages import router as page_router

feature = Feature(
    key="credits",
    title=config.PAGE_TITLE,
    page_router=page_router,
    show_tile=config.SHOW_TILE,
    order=config.ORDER,
    styles=["credits.css"],
)
