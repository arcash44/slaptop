"""
Funds HTML pages.

    /funds?fund=SPY[&sector=]   main page: toggle bar of the configured funds + holdings
    /funds/search?q=...         fund search -> redirects to that fund's page
    /funds/<FUND>[?sector=]     a fund off the toggle bar, with a link back

One URL per fund: /funds?fund=dia -> ?fund=DIA, a fund that isn't on the toggle bar ->
/funds/<FUND>, /funds/SPY (on the bar) -> /funds?fund=SPY, an unknown one: a friendly 404.
Redirects keep the sector filter (?sector=Energy).
Typed text only goes into a redirect if it could be a ticker, and always URL-encoded. What each
page shows is decided in view_service.py; these routes only hand it over.
"""
from __future__ import annotations

from fastapi import APIRouter, Request

from ...templating import page_renderer
from . import config
from .view_service import views

router = APIRouter(include_in_schema=False)
render_page = page_renderer(__package__, "funds", cfg=config)


@router.get("/funds")
def funds_page(request: Request, fund: str = "", sector: str = ""):
    return render_page(request, views.funds_page(request, fund, sector))


@router.get("/funds/search")
def fund_search(request: Request, q: str = ""):
    return render_page(request, views.search_page(request, q))


@router.get("/funds/{symbol}")
def fund_page(request: Request, symbol: str, sector: str = ""):
    return render_page(request, views.fund_page(request, symbol, sector))
