"""
Stocks HTML pages.

    /stock/<TICKER>             name, price, chart (default range)
    /stock/<TICKER>?range=1m    same page, chart opens on that range (any key in config.RANGES)

URLs are canonical, reached in one redirect: /stock/aapl?range=1M -> /stock/AAPL?range=1m
(known ranges only, lowercase, the default left out). Anything that isn't a ticker is treated
as a search, the same as the main search bar: /stock/apple -> /stock/AAPL.
"""
from __future__ import annotations

from fastapi import APIRouter, Query, Request

from ...core.pages import search_or_home
from ...templating import page_renderer
from . import config
from .service import stocks

router = APIRouter(include_in_schema=False)
render_page = page_renderer(__package__, "stock", cfg=config)


@router.get("/stock/{symbol}")
def stock_page(request: Request, symbol: str, range_: str = Query("", alias="range", max_length=12)):
    page = stocks.page(request, symbol, range_)
    return render_page(request, page) if page else search_or_home(request, symbol)
