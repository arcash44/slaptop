"""
slaptop backend: create_app() assembles the core and every feature into one app.

It doesn't run anything itself: server/app.py calls create_app(), adds logging,
the health check and the cloud adapters, and is what uvicorn serves (./run.sh).

    web/backend/             THIS: Python, FastAPI
        settings.py            app-wide settings (environment variables)
        templating.py          finds and renders frontend templates
        core/                  the shell: landing page, search, feature registry, errors,
                               cache / storage / database / background-job seams,
                               static asset URLs, security headers
        features/<name>/       one package per feature (config.py, pages.py, api.py, service.py)
    web/frontend/            HTML, CSS, JS (mirrors the same core/ + features/<name>/ tree)
    alpaca/data_stream/      market data layer (no web code)
    server/, cloud/          how it runs / AWS adapters (never imported from here)

Every error ends in _error_response(): JSON for /api/..., a friendly page for browsers. That
includes bugs (a catch-all handler answers 500 without showing the exception).
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

import anyio.to_thread
from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from .core import api as core_api
from .core import assets, budget
from .core import config as site
from .core import pages as core_pages, search
from .core.db import init_db
from .core.errors import ServiceError
from .core.features import API_PREFIX, check_named, discover_features
from .core.security import SecurityHeaders, content_security_policy, inline_style_hashes
from .settings import get_settings
from .templating import add_template_dir, configure, render

log = logging.getLogger(__name__)

SERVER_ERROR = "Something went wrong on our side. Try again in a moment."
REQUEST_THREADS = 80    # sync routes run in a pool of this many threads (AnyIO's default: 40).
                        # A request may hold one for a few seconds: waiting up to RUN_WAIT_SECONDS
                        # for a scan, or for another copy computing the same cached value. The
                        # health checks are async (server/health.py), so a full pool never fails them.


@asynccontextmanager
async def lifespan(app: FastAPI):
    anyio.to_thread.current_default_thread_limiter().total_tokens = REQUEST_THREADS
    try:
        search.warm_up()
    except Exception:
        log.exception("Could not preload symbols (will retry on first search)")
    init_db(app.state.features)
    yield


class AssetFiles(StaticFiles):
    """Static files with Cache-Control: a year for the current ?v= version, else revalidate."""

    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = assets.cache_control(scope.get("query_string", b""))
        return response


def create_app() -> FastAPI:
    settings = get_settings()
    budget.install()                                     # Alpaca calls: one budget for every copy
    docs = settings.environment != "production"          # interactive API docs: not on the live site

    app = FastAPI(title=site.APP_NAME, lifespan=lifespan,
                  docs_url="/api/docs" if docs else None, redoc_url=None,
                  openapi_url="/api/openapi.json" if docs else None)

    # ---- core
    app.include_router(core_pages.router)
    app.include_router(core_api.router, prefix=API_PREFIX)

    # ---- features: backend routes + frontend templates/static, matched by name
    features = discover_features(disabled=settings.disabled_features)
    check_named(features, settings.disabled_features)
    for f in features:
        if f.startup:
            f.startup()
        if f.page_router:
            app.include_router(f.page_router)
        if f.api_router:
            app.include_router(f.api_router, prefix=API_PREFIX)
        add_template_dir(f.templates_dir)
        if f.static_dir.exists():
            app.mount(f.static_mount, AssetFiles(directory=f.static_dir), name=f"static-{f.key}")
    configure(features)
    app.state.features = features

    # ---- core static: the one-file core stylesheet, then the folder (after the feature mounts,
    # so /static/features/<name> matches first)
    @app.get(f"/static/{assets.CORE_CSS}", include_in_schema=False)
    def core_css(request: Request):
        return Response(assets.core_css(), media_type="text/css",
                        headers={"Cache-Control": assets.cache_control(request.scope["query_string"])})

    app.mount("/static", AssetFiles(directory=settings.core_static_dir), name="static")

    # ---- every response: compressed, with security headers
    csp = content_security_policy(settings.static_url, [src for f in features for src in f.img_sources],
                                  inline_style_hashes(settings.core_static_dir / "vendor"))
    app.add_middleware(GZipMiddleware, minimum_size=1024)   # big JSON (holdings, results) travels small
    app.add_middleware(SecurityHeaders, csp=csp, hsts=settings.environment == "production")

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        return _error_response(request, exc.status_code, exc.detail)

    @app.exception_handler(ServiceError)
    async def service_error(request: Request, exc: ServiceError):
        # Any feature's service errors (core/errors.py): the status code comes with the error.
        if exc.log_traceback:
            log.error("%s on %s: %s", type(exc).__name__, request.url.path, exc, exc_info=exc)
        response = _error_response(request, exc.status_code, str(exc))
        if exc.retry_after is not None:
            response.headers["Retry-After"] = str(exc.retry_after)
        return response

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception):
        # A bug. The server logs the traceback (Starlette re-raises after this answers);
        # the visitor gets the friendly page or JSON, never the exception text.
        return _error_response(request, 500, SERVER_ERROR)

    return app


def _error_response(request: Request, status: int, detail):
    """JSON for the API, a friendly page for browsers."""
    if request.url.path.startswith(API_PREFIX + "/"):
        return JSONResponse({"detail": detail}, status_code=status)
    return render(request, "error.html", {"status": status, "detail": detail}, status_code=status)
