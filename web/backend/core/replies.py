"""
API answers every feature shares (the route side of core/jobs.py).

    return replies.job(runs.answer(run, client))
"""
from __future__ import annotations

from fastapi.responses import JSONResponse

from .jobs import Job

RETRY_AFTER_SECONDS = 2         # a "still running" answer asks the page to check back this soon


def job(job: Job):
    """A background job's result when done (or the work's own error), else 202
    {"status": "running", "elapsed": seconds} with Retry-After, and the page asks again
    (e.g. static/algorithms.js)."""
    if job.done:
        return job.result()
    return JSONResponse({"status": "running", "elapsed": job.elapsed}, status_code=202,
                        headers={"Retry-After": str(RETRY_AFTER_SECONDS)})
