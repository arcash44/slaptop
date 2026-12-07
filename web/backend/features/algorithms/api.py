"""
Algorithms JSON API (mounted under /api/v1). One route runs every algorithm.

    /api/v1/algorithms                                  the available algorithms
    /api/v1/algorithms/<algo>?fund=SPY[&<param>=]       run one over a fund's companies, e.g.
                                                        /api/v1/algorithms/fibonacci?fund=SPY&ratio=0.618
    /api/v1/algorithms/<algo>?stock=AAPL[&<param>=]     run one on a single company

A run that isn't finished within RUN_WAIT_SECONDS keeps going in the background (core/jobs.py)
and the answer is 202 {"status": "running", "elapsed": seconds} with a Retry-After header: ask
again with the same URL (static/algorithms.js does). Starting new work counts against a
per-visitor limit (NEW_RUNS_PER_MINUTE); finished results are free.

Errors (core/errors.py): 404 unknown algorithm, fund or stock, 422 a param that isn't one of
its choices, 429 too many new runs, 503 no holdings source for the fund, 502 a source failed.
"""
from __future__ import annotations

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from ...core import jobs
from ...core.throttle import PerClientLimit, client_ip
from . import config, service

router = APIRouter(prefix="/algorithms", tags=["algorithms"])
new_runs = PerClientLimit("algorithm-runs", config.NEW_RUNS_PER_MINUTE, 60)
RETRY_AFTER_SECONDS = 2


@router.get("")
def api_algorithms():
    return {"algorithms": service.list_algorithms(), "default": config.DEFAULT_ALGORITHM}


@router.get("/{algo_key}")
def api_run(request: Request, algo_key: str, fund: str = Query(config.DEFAULT_FUND, max_length=12),
            stock: str = Query("", max_length=12)):
    """Run an algorithm on a fund, or on one stock (stock= wins). Page-adjustable settings
    (see `params` in /api/v1/algorithms) go in the query."""
    algo = service.get_algorithm(algo_key)
    params = service.read_params(algo, request.query_params)
    on = {"stock": stock} if stock else {"fund_symbol": fund}
    found, results = service.peek(algo.key, **on, **params)
    if found:
        return results
    job = jobs.submit(f"algorithms:{service.run_key(algo.key, **on, **params)}",
                      lambda: service.run(algo.key, **on, **params),
                      wait=config.RUN_WAIT_SECONDS,
                      before_start=lambda: new_runs.check(client_ip(request)))
    if job.done:
        return job.result()
    return JSONResponse({"status": "running", "elapsed": job.elapsed}, status_code=202,
                        headers={"Retry-After": str(RETRY_AFTER_SECONDS)})
