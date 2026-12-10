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

from .service import stocks

router = APIRouter(prefix="/stocks", tags=["stocks"])


@router.get("/{symbol}/quote")
def api_quote(symbol: str):
    return stocks.quote(symbol)


@router.get("/{symbol}/chart")
def api_chart(symbol: str, range_: Optional[str] = Query(None, alias="range", max_length=12)):
    return stocks.chart(symbol, range_)


@router.get("/chart-ranges")
def api_chart_ranges():
    return {"ranges": stocks.range_options()}
