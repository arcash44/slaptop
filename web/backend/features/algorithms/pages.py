"""
Algorithms HTML pages. One route serves every algorithm (algorithms/ALGORITHMS).

    /algorithms?fund=SPY                      -> the default algorithm (config.py) on that fund
    /algorithms/<algo>                        runs on config.DEFAULT_FUND, Search tab shown
    /algorithms/<algo>?fund=SPY[&<param>=]    an algorithm over a fund's companies; params are
                                              its page-adjustable settings (fibonacci: ratio)
    /algorithms/<algo>?stock=AAPL[&<param>=]  the same algorithm on one company
    /algorithms/<algo>/search?q=...           the "run on" search: any fund or stock, by ticker
                                              or name -> that algorithm on it
    /algorithms/<algo>/info[?fund=&<param>=]  the column guides: what each results column means
    /algorithms/<algo>/info/<column>          one column's guide, every signal it can show
                                              (config.COLUMN_GUIDES; templates/algorithms/guides/)

The page loads instantly with a spinner; static/algorithms.js fetches the results from the API.
URLs are canonical (?fund=dia -> ?fund=DIA, ?stock=SPY -> ?fund=SPY, ?fund=AAPL -> ?stock=AAPL,
a default param is left out, one that isn't a choice dropped); an unknown ticker or a search
with no match shows a message (404) instead of quietly showing another fund. What each page
shows is decided in view_service.py; these routes only hand it over.

Other pages link here through Feature.link_for (views.link): the canonical URL straight away.
"""
from __future__ import annotations

from fastapi import APIRouter, Request

from ...templating import page_renderer
from . import config
from .catalog_service import catalog
from .view_service import views

router = APIRouter(include_in_schema=False)
render_page = page_renderer(__package__, "algorithms", cfg=config, algorithms=catalog.all())


@router.get("/algorithms")
def algorithms_home(request: Request, fund: str = "", stock: str = ""):
    return render_page(request, views.home_page(request, fund, stock))


@router.get("/algorithms/{algo_key}/info")
def column_guides_page(request: Request, algo_key: str, fund: str = "", stock: str = ""):
    return render_page(request, views.guides_page(request, algo_key, None, fund, stock))


@router.get("/algorithms/{algo_key}/info/{column}")
def column_guide_page(request: Request, algo_key: str, column: str, fund: str = "", stock: str = ""):
    return render_page(request, views.guides_page(request, algo_key, column, fund, stock))


@router.get("/algorithms/{algo_key}/search")
def algorithm_search(request: Request, algo_key: str, q: str = ""):
    return render_page(request, views.search_page(request, algo_key, q))


@router.get("/algorithms/{algo_key}")
def algorithm_page(request: Request, algo_key: str, fund: str = "", stock: str = ""):
    return render_page(request, views.algorithm_page(request, algo_key, fund, stock))
