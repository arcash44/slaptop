"""
Algorithms JSON API (mounted under /api/v1). One route runs every algorithm.

    /api/v1/algorithms                                  the available algorithms
    /api/v1/algorithms/<algo>?fund=SPY[&<param>=]       run one over a fund's companies, e.g.
                                                        /api/v1/algorithms/fibonacci?fund=SPY&ratio=0.618
    /api/v1/algorithms/<algo>?stock=AAPL[&<param>=]     run one on a single company
"""
from __future__ import annotations

from fastapi import APIRouter, Query, Request

from ...core import replies
from ...core.throttle import client_ip
from . import config
from .catalog_service import catalog
from .service import runs

router = APIRouter(prefix="/algorithms", tags=["algorithms"])


@router.get("")
def api_algorithms():
    return {"algorithms": [a.to_dict() for a in catalog.all()], "default": config.DEFAULT_ALGORITHM}


@router.get("/{algo_key}")
def api_run(request: Request, algo_key: str, fund: str = Query("", max_length=12),
            stock: str = Query("", max_length=12)):
    """
    Run an algorithm on a fund (default: DEFAULT_FUND), or on one stock (stock= wins).
    Page-adjustable settings (see `params` in /api/v1/algorithms) go in the query.

    A run that isn't finished within RUN_WAIT_SECONDS keeps going in the background
    (core/jobs.py) and the answer is 202 {"status": "running", "elapsed": seconds} with a
    Retry-After header: ask again with the same URL (static/algorithms.js does). Starting new
    work counts against a per-visitor limit (NEW_RUNS_PER_MINUTE); finished results are free.

    Errors (core/errors.py): 404 unknown algorithm, fund or stock, 422 a param that isn't one of
    its choices, 429 too many new runs, 503 no holdings source for the fund, 502 a source failed.
    """
    run = runs.make(algo_key, fund, stock, request.query_params)
    return replies.job(runs.answer(run, client_ip(request)))
