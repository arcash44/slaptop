"""
The ASGI entrypoint: what uvicorn serves, locally (./run.sh) and on AWS (cloud/docker).

    uvicorn server.app:app           (with web/ and the project root on PYTHONPATH)

Builds the backend app, plugs in the cloud adapters by URL scheme, and adds the
process-level pieces (logging with one line per request, health and readiness checks).
This is the only module that imports both the backend and cloud/.
"""
from __future__ import annotations

from fastapi import FastAPI

from backend.core import cache, storage
from backend.main import create_app
from cloud.aws import RedisCache, S3Storage

from .health import router as health_router
from .log_setup import RequestLogMiddleware, setup_logging
from .settings import ServerSettings


def register_cloud_adapters() -> None:
    """Teach the backend the AWS URL schemes. Nothing connects until a setting uses one."""
    cache.register_backend("redis", RedisCache)
    cache.register_backend("rediss", RedisCache)
    storage.register_backend("s3", S3Storage.from_url)


def build(settings: ServerSettings = None) -> FastAPI:
    settings = settings or ServerSettings()
    setup_logging(settings.log_level, settings.log_format)
    register_cloud_adapters()
    app = create_app()
    app.include_router(health_router)
    app.add_middleware(RequestLogMiddleware)       # outermost: times the whole request
    return app


app = build()
