"""
Logging to stdout (which AWS sends to CloudWatch automatically).
LOG_FORMAT=json writes one JSON object per line, so CloudWatch can filter by field.

Everything goes through one handler, uvicorn's own loggers included (they normally keep
their own plain-text handlers). Each request is logged once by RequestLogMiddleware, with
its method, path, status, duration and a request ID (also sent back as X-Request-ID), so
uvicorn's access log is turned down to warnings.
"""
from __future__ import annotations

import json
import logging
import sys
import time
import uuid

TEXT_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
UVICORN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")
REQUEST_ID_HEADER = "x-request-id"

# Attributes every LogRecord has; anything else was passed with extra={...}.
_STANDARD = set(vars(logging.LogRecord("", 0, "", 0, "", (), None))) | {"message", "asctime"}

log = logging.getLogger("slaptop.request")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {"time": self.formatTime(record), "level": record.levelname,
                 "logger": record.name, "message": record.getMessage()}
        entry.update({k: v for k, v in vars(record).items() if k not in _STANDARD})
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def setup_logging(level: str = "info", fmt: str = "text") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter() if fmt == "json" else logging.Formatter(TEXT_FORMAT))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    for name in UVICORN_LOGGERS:                 # send uvicorn's logs through the same handler
        logger = logging.getLogger(name)
        logger.handlers[:] = []
        logger.propagate = True
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)   # RequestLogMiddleware logs requests


class RequestLogMiddleware:
    """One log line per request: method, path, status, duration_ms, request_id. Reuses an
    incoming X-Request-ID (e.g. from a load balancer) or makes one, and returns it."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = dict(scope.get("headers") or []).get(REQUEST_ID_HEADER.encode(), b"").decode("latin-1")
        request_id = incoming[:64] or uuid.uuid4().hex[:16]
        started = time.perf_counter()
        status = {"code": 500}

        async def send_with_id(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                message["headers"] = list(message.get("headers") or []) + [
                    (REQUEST_ID_HEADER.encode(), request_id.encode("latin-1"))]
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            duration = round((time.perf_counter() - started) * 1000, 1)
            log.info("%s %s %s %.1fms", scope["method"], scope["path"], status["code"], duration,
                     extra={"method": scope["method"], "path": scope["path"], "status": status["code"],
                            "duration_ms": duration, "request_id": request_id})
