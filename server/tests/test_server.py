"""server/: the ASGI entrypoint, cloud-adapter registration, health check, logging, settings."""
import json
import logging

import pytest
from fastapi.testclient import TestClient

from backend.core import cache, storage
from cloud.aws import RedisCache, S3Storage
from server import app as server_app
from server.log_setup import JsonFormatter, setup_logging
from server.settings import ServerSettings


@pytest.fixture
def restore_logging():
    root = logging.getLogger()
    saved = root.handlers[:], root.level
    yield
    root.handlers[:], level = saved
    root.setLevel(level)


def test_module_app_is_built_and_serves_health():
    with TestClient(server_app.app) as c:
        assert c.get("/healthz").json() == {"status": "ok", "app": "slaptop", "environment": "test"}
        assert c.get("/").status_code == 200                      # the backend is mounted too


def test_build_registers_cloud_url_schemes(restore_logging, monkeypatch):
    """build() hands the backend the AWS adapters for redis://, rediss:// and s3:// settings."""
    registered = []
    monkeypatch.setattr(cache, "register_backend", lambda scheme, factory: registered.append((scheme, factory)))
    monkeypatch.setattr(storage, "register_backend", lambda scheme, factory: registered.append((scheme, factory)))
    app = server_app.build(ServerSettings(log_level="warning", log_format="json"))
    assert app.url_path_for("healthz") == "/healthz"
    assert registered == [("redis", RedisCache), ("rediss", RedisCache), ("s3", S3Storage.from_url)]
    assert logging.getLogger().level == logging.WARNING
    assert isinstance(logging.getLogger().handlers[0].formatter, JsonFormatter)


def test_settings_read_the_environment(monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "debug")
    monkeypatch.setenv("LOG_FORMAT", "json")
    assert ServerSettings() == ServerSettings(log_level="debug", log_format="json")


def test_text_logging(restore_logging, capsys):
    setup_logging("info", "text")
    logging.getLogger("demo").info("hello")
    out = capsys.readouterr().out
    assert "INFO demo: hello" in out


def test_json_logging_includes_exceptions(restore_logging, capsys):
    setup_logging("info", "json")
    try:
        1 / 0
    except ZeroDivisionError:
        logging.getLogger("demo").exception("failed %s", "badly")
    entry = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert entry["level"] == "ERROR" and entry["logger"] == "demo" and entry["message"] == "failed badly"
    assert "ZeroDivisionError" in entry["exception"]


def test_json_logging_without_exception(restore_logging):
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "plain", None, None)
    assert "exception" not in json.loads(JsonFormatter().format(record))


def test_json_logging_keeps_extra_fields(restore_logging):
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "GET /", None, None)
    record.status, record.duration_ms = 200, 3.5
    entry = json.loads(JsonFormatter().format(record))
    assert entry["status"] == 200 and entry["duration_ms"] == 3.5 and entry["message"] == "GET /"


def test_uvicorn_logs_go_through_the_same_handler(restore_logging):
    noisy = logging.getLogger("uvicorn.error")
    noisy.addHandler(logging.StreamHandler())
    noisy.propagate = False
    setup_logging("info", "json")
    assert noisy.handlers == [] and noisy.propagate
    assert logging.getLogger("uvicorn.access").level == logging.WARNING   # requests: one line each, ours


def test_every_request_is_logged_once_with_an_id(restore_logging, caplog):
    with TestClient(server_app.app) as c, caplog.at_level(logging.INFO, logger="slaptop.request"):
        r = c.get("/healthz")
        given = c.get("/healthz", headers={"X-Request-ID": "lb-123"})
    assert len(r.headers["x-request-id"]) == 16 and given.headers["x-request-id"] == "lb-123"
    lines = [rec for rec in caplog.records if rec.name == "slaptop.request"]
    assert [(rec.method, rec.path, rec.status) for rec in lines] == [("GET", "/healthz", 200)] * 2
    assert lines[1].request_id == "lb-123" and lines[0].duration_ms >= 0


def test_request_log_passes_other_traffic_through():
    from server.log_setup import RequestLogMiddleware
    seen = []

    async def app(scope, receive, send):
        seen.append(scope["type"])

    import asyncio
    asyncio.run(RequestLogMiddleware(app)({"type": "lifespan"}, None, None))
    assert seen == ["lifespan"]


def test_readiness_follows_the_symbol_list(monkeypatch):
    from backend.core import search
    with TestClient(server_app.app) as c:
        assert c.get("/readyz").json()["status"] == "ready"
        monkeypatch.setattr(search, "ready", lambda: False)
        r = c.get("/readyz")
        body = r.json()
        assert r.status_code == 503 and (body["status"], body["jobs_running"]) == ("starting", 0)
        assert body["rate_limits"]["shared"] is False and "alpaca" in body["rate_limits"]   # memory cache


def test_warm_creates_the_tables_then_runs_every_scheduled_job(monkeypatch):
    from server import warm
    ran = []
    monkeypatch.setattr(warm, "init_db", lambda features: ran.append("tables"))
    monkeypatch.setattr(warm.jobs, "run_scheduled", lambda features: ran.append([f.key for f in features]) or 0)
    assert warm.main() == 0 and ran[0] == "tables" and "algorithms" in ran[1]
    monkeypatch.setattr(warm.jobs, "run_scheduled", lambda features: 2)
    assert warm.main() == 1
