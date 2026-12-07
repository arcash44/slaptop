"""
Stocks HTML pages.

    /stock/<TICKER>             name, price, chart (default range)
    /stock/<TICKER>?range=1m    same page, chart opens on that range (any key in config.RANGES)

URLs are canonical, reached in one redirect: /stock/aapl?range=1M -> /stock/AAPL?range=1m
(known ranges only, lowercase, the default left out). Anything that isn't a ticker is treated
as a search: /stock/apple -> /stock/AAPL.
"""
from __future__ import annotations

import logging
from typing import Optional
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Query, Request
from fastapi.responses import RedirectResponse

from ...core import search
from ...core.errors import UpstreamError
from ...templating import page_renderer, render
from . import config, service

log = logging.getLogger(__name__)
router = APIRouter(include_in_schema=False)
render_page = page_renderer(__package__, "stock")


def stock_url(symbol: str, range_key: str = "") -> str:
    """The canonical page URL for a ticker and chart range."""
    keep = range_key if range_key in service.RANGES and range_key != config.DEFAULT_RANGE else ""
    return f"/stock/{quote(symbol, safe='')}" + ("?" + urlencode({"range": keep}) if keep else "")


@router.get("/stock/{symbol}")
def stock_page(request: Request, symbol: str, range_: Optional[str] = Query("", alias="range", max_length=12)):
    company = service.find_company(symbol)
    if not company:
        # Not a ticker: treat it as a search ("/stock/apple" -> /stock/AAPL)
        result = search.resolve(symbol)
        if result.found:
            return RedirectResponse(stock_url(result.symbol), status_code=303)
        return render(request, "home.html", {"page": "home", "search": result}, status_code=404)

    key = (range_ or "").lower()
    canonical = stock_url(company["symbol"], key)
    current = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    if canonical != current:
        return RedirectResponse(canonical, status_code=301)

    quote_, error = None, None
    try:
        with service.market_data():
            quote_ = service.get_quote_summary(company["symbol"])
    except UpstreamError:
        log.warning("Quote failed for %s", company["symbol"], exc_info=True)
        error = "Couldn't load the latest price. Try refreshing in a moment."

    return render_page(request, "stocks/stock.html", {
        "company": company,
        "quote": quote_,
        "error": error,
        "ranges": service.available_ranges(),
        "default_range": config.DEFAULT_RANGE,
        "selected_range": key or config.DEFAULT_RANGE,
        "canonical": True,
    })
