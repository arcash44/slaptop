"""
Funds HTML pages.

    /funds?fund=SPY        main page: toggle bar of the configured funds + holdings
    /funds/search?q=...    fund search -> redirects to that fund's page
    /funds/<FUND>          single-fund page (any fund), with a link back

URLs are canonical: /funds?fund=dia -> ?fund=DIA, a fund that isn't in the toggle bar ->
/funds/<FUND>, an unknown one -> /funds/<X> (friendly 404). Typed text only goes into a
redirect if it could be a ticker, and always URL-encoded. What each page shows is decided in
service.py; these routes only hand it over.
"""
from __future__ import annotations

from fastapi import APIRouter, Request

from ...templating import page_renderer
from . import config
from .service import funds

router = APIRouter(include_in_schema=False)
render_page = page_renderer(__package__, "funds", cfg=config)


@router.get("/funds")
def funds_page(request: Request, fund: str = ""):
    return render_page(request, funds.funds_page(request, fund))


@router.get("/funds/search")
def fund_search(request: Request, q: str = ""):
    return render_page(request, funds.search_page(request, q))


@router.get("/funds/{symbol}")
def fund_page(request: Request, symbol: str):
    return render_page(request, funds.fund_page(request, symbol))
