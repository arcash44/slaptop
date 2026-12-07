"""
Algorithms feature: run signals (Fibonacci, Trend Template, RSI(2), P/E) across a fund's companies.

    backend/features/algorithms/
        algorithms/   <- THE ALGORITHMS: one pure-logic file each (fibonacci.py, ...), all with
                         the same contract (algorithms/__init__.py); indicators via TA-Lib
        config.py     <- SETTINGS: fund buttons, each algorithm's <PREFIX>_* knobs,
                         METHOD_SOURCES (cited on each page), result sizes
        service.py    run(): loads holdings, prices and NEEDS, runs any algorithm, shapes the result
                      (earnings come from backend/sources/sec_edgar.py, per EARNINGS_SOURCE);
                      prices kept in memory, results in storage; precompute() for the schedule
        pages.py      one HTML route        api.py   one JSON route (/api/v1/algorithms/<key>),
                                                     run in the background (202 while running)
    frontend/features/algorithms/
        templates/algorithms/page.html     the page for every algorithm, which includes
            methods/<key>.html             its explanation (+ a screen's table columns)
            layouts/<layout>.html          its result tables
        static/ algorithms.js (shared), <layout>.js (fibonacci.js, screen.js, ranking.js),
                algorithms.css, icon.svg

Uses the Funds feature's service for funds, stand-ins, holdings and fund search.
"""
from ...core.features import Feature
from . import config, service
from .api import router as api_router
from .pages import router as page_router

service.check_config()          # a misspelled setting stops the app here, not silently later

feature = Feature(
    key="algorithms",
    title=config.TILE_TITLE,
    description=config.TILE_DESCRIPTION,
    page_router=page_router,
    api_router=api_router,
    order=config.TILE_ORDER,
    styles=["algorithms.css"],
    scripts=["algorithms.js", "fibonacci.js", "screen.js", "ranking.js"],   # shared helpers first, then one per layout
    accent=config.TILE_ACCENT,
    img_sources=[config.LOGO_URL] if config.LOGO_URL else [],   # company logos (page CSP)
    jobs=[service.precompute],                                  # python -m server.warm
)
