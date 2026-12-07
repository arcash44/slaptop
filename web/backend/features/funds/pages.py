"""
Funds HTML pages.

    /funds?fund=SPY        main page: toggle bar of the configured funds + holdings
    /funds/search?q=...    fund search -> redirects to that fund's page
    /funds/<FUND>          single-fund page (any fund), with a link back

URLs are canonical: /funds?fund=dia -> ?fund=DIA, a fund that isn't in the toggle bar ->
/funds/<FUND>, an unknown one -> /funds/<X> (friendly 404). Typed text only goes into a
redirect if it could be a ticker, and always URL-encoded.
"""
from __future__ import annotations

from urllib.parse import quote, urlencode

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

from ...core.search import clean_query, looks_like_ticker
from ...templating import page_renderer
from . import config, service

router = APIRouter(include_in_schema=False)
render_page = page_renderer(__package__, "funds", cfg=config)


def fund_path(symbol: str) -> str:
    return f"/funds/{quote(symbol.upper(), safe='')}"


def _not_a_fund(request: Request, typed: str):
    return render_page(request, "funds/fund.html", {
        "fund": None, "query": typed, "message": str(service.not_a_fund(typed)),
    }, status_code=404)


@router.get("/funds")
def funds_page(request: Request, fund: str = ""):
    if fund:
        if not looks_like_ticker(fund):
            return _not_a_fund(request, fund)
        tab = service.get_fund(fund)
        if tab is None:                                   # not a toggle fund: its own page
            return RedirectResponse(fund_path(fund), status_code=303)
        if tab.symbol != fund:                            # canonical spelling
            return RedirectResponse("/funds?" + urlencode({"fund": tab.symbol}), status_code=301)
    funds = service.list_funds()
    selected = service.get_fund(fund) if fund else service.default_fund()
    symbol = selected.symbol if selected else ""
    return render_page(request, "funds/funds.html", {
        "funds": funds,
        "selected": symbol,
        "selected_index": next((i for i, f in enumerate(funds) if f["symbol"] == symbol), 0),
        "canonical": True,
    })


@router.get("/funds/search")
def fund_search(request: Request, q: str = ""):
    query = clean_query(q)
    symbol = service.best_fund(query) if query else None
    if symbol:
        return RedirectResponse(fund_path(symbol), status_code=303)
    return render_page(request, "funds/fund.html", {
        "fund": None, "query": query,
        "message": f'No fund matched "{query}".' if query else "Type a fund name or ticker.",
    }, status_code=404 if query else 200)


@router.get("/funds/{symbol}")
def fund_page(request: Request, symbol: str):
    fund = service.resolve_fund(symbol) if looks_like_ticker(symbol) else None
    if fund is None:
        return _not_a_fund(request, symbol)
    if fund.symbol != symbol:
        return RedirectResponse(fund_path(fund.symbol), status_code=301)  # canonical URL
    return render_page(request, "funds/fund.html", {"fund": fund, "available": service.has_holdings(fund),
                                                    "canonical": True})
