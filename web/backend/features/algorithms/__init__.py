"""
Algorithms feature: run signals (Fibonacci, Trend Template, RSI(2), P/E) across a fund's companies.

    backend/features/algorithms/
        algorithms/         <- THE ALGORITHMS: one pure-logic file each (fibonacci.py, ...), all
                               with the same contract (algorithms/__init__.py); indicators via TA-Lib
        config.py           <- SETTINGS: fund buttons, each algorithm's <PREFIX>_* knobs,
                               METHOD_SOURCES (cited on each page), result sizes, page text
        run.py              Run: one scan, as plain values (algorithm, target, params)
        service.py          runs: RunService, the feature's main door. Puts a run together
                            from the services below; results kept in storage; answers
                            visitors (background job, per-visitor limit); precompute() for
                            the schedule
        catalog_service.py  catalog: which algorithms exist, and their settings
        target_service.py   targets: what a run checks (a fund's companies or one stock)
        price_service.py    prices: daily and weekly prices (Alpaca), cleaned once, kept in
                            memory and storage
        input_service.py    inputs: anything else an algorithm NEEDS (earnings from
                            backend/sources/sec_edgar.py, per EARNINGS_SOURCE)
        rating_service.py   ratings: each scan's 1-5 ratings, saved to the database (models.py)
        view_service.py     views: the pages' URLs and what each page shows
        pages.py, api.py    the routes, which only call `views` and `runs`: HTML pages
                            (results, column guides) and one JSON route (/api/v1/algorithms/<key>)
    frontend/features/algorithms/
        templates/algorithms/page.html     the page for every algorithm, which includes
            methods/<key>.html             its explanation and table columns
            layouts/<layout>.html          its result tables
        templates/algorithms/guides/       the column guides: one info page per results column
            _layout.html, _sketches.html   their shared frame (breadcrumb, tabs, prev/next) and pictures
            index.html, <key>/<column>.html   the list, and each page (config.COLUMN_GUIDES)
        static/ algorithms.js (shared), <layout>.js (rated.js, screen.js), an algorithm's
                own cell renderers (fibonacci.js, pe_ratio.js, rsi2_pullback.js), algorithms.css,
                icon.svg

Uses the Funds feature's service for funds, labels, stand-ins and holdings.
"""
from ...core.features import Feature
from . import config
from .api import router as api_router
from .pages import router as page_router
from .service import runs
from .view_service import views

feature = Feature(
    key="algorithms",
    title=config.TILE_TITLE,
    description=config.TILE_DESCRIPTION,
    page_router=page_router,
    api_router=api_router,
    order=config.TILE_ORDER,
    styles=["algorithms.css"],
    scripts=["algorithms.js", "rated.js", "screen.js",     # shared helpers, one per layout,
             "fibonacci.js", "pe_ratio.js", "rsi2_pullback.js"],   # then each algorithm's own cells
    accent=config.TILE_ACCENT,
    img_sources=[config.LOGO_URL] if config.LOGO_URL else [],   # company logos (page CSP)
    jobs=[runs.precompute],                                     # python -m server.warm
    startup=runs.check,                                         # a settings mistake stops the app
    link_for=views.link,                                          # other pages link to a run on a ticker
)
