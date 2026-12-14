"""
Health checks for load balancers and container platforms (AWS App Runner, ECS/ALB).

    /healthz    liveness: the process answers. Makes no outside calls, so a slow data
                provider never marks the server unhealthy (and restarts it for nothing).
    /readyz     readiness: the backend is ready for visitors (the symbol list search
                depends on is loaded). 503 until then; point a load balancer's health
                check here to keep traffic off a copy that's still starting. Also reports
                the call budgets (shared across copies or not, Alpaca calls this process made
                in the last minute, time spent waiting), for monitoring.
"""
from fastapi import APIRouter
from fastapi.responses import JSONResponse

from backend.core import budget, jobs, search
from backend.core import config as site
from backend.settings import get_settings

router = APIRouter(tags=["health"])


@router.get("/healthz")
async def healthz():
    return {"status": "ok", "app": site.APP_NAME, "environment": get_settings().environment}


@router.get("/readyz")
async def readyz():
    ready = search.ready()
    return JSONResponse({"status": "ready" if ready else "starting", "jobs_running": len(jobs.running()),
                         "rate_limits": budget.status()},
                        status_code=200 if ready else 503)
