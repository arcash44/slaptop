"""
Stocks JSON API (mounted under /api/v1).

    /api/v1/stocks/<TICKER>/quote             price header data
    /api/v1/stocks/<TICKER>/chart?range=5d    chart series + daily summary
    /api/v1/stocks/chart-ranges               ranges the chart supports

Errors (core/errors.py): 404 unknown ticker, 400 unknown range, 502 market data failed.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Query

from ...core.errors import BadRequest, NotFound
from . import config, service

router = APIRouter(prefix="/stocks", tags=["stocks"])


def _valid_symbol(symbol: str) -> str:
    company = service.find_company(symbol)
    if not company:
        raise NotFound(f"Unknown symbol {symbol.upper()!r}")
    return company["symbol"]


@router.get("/{symbol}/quote")
def api_quote(symbol: str):
    sym = _valid_symbol(symbol)
    with service.market_data():
        return service.get_quote_summary(sym)


@router.get("/{symbol}/chart")
def api_chart(symbol: str, range_: Optional[str] = Query(None, alias="range", max_length=12)):
    sym = _valid_symbol(symbol)
    key = range_ or config.DEFAULT_RANGE
    if key not in service.RANGES:
        raise BadRequest(f"Unknown range {key!r}. Options: {', '.join(service.RANGES)}")
    with service.market_data():
        return service.get_chart(sym, key)


@router.get("/chart-ranges")
def api_chart_ranges():
    return {"ranges": service.available_ranges()}
