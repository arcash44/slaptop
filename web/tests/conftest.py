"""
Web-app test fixtures. The project-root conftest.py already makes everything offline
(fake Alpaca, throwaway storage); this swaps in fake outside sources (backend/sources/)
and adds the app client.
"""
import pytest

from fakes import FakeHoldingsSource, FakeSecEdgar


@pytest.fixture(scope="session", autouse=True)
def fake_market(fake_alpaca, request):
    """Fake fund issuer and fake SEC (on top of the fake Alpaca) for the whole run; real ones
    for `-m live`."""
    from backend import sources
    if request.config.option.markexpr.strip() == "live":
        yield None
        return
    fakes = {"ssga": FakeHoldingsSource(), "sec_edgar": FakeSecEdgar()}
    saved = {name: sources.SOURCES[name] for name in fakes}
    sources.SOURCES.update({name: (lambda fake=fake: fake) for name, fake in fakes.items()})
    sources.source.cache_clear()
    yield fake_alpaca
    sources.SOURCES.update(saved)
    sources.source.cache_clear()


@pytest.fixture(scope="session", autouse=True)
def fake_keys(request, tmp_path_factory):
    """Fake Alpaca keys in the environment, and data_stream's ENV_FILE a throwaway file, for the
    whole run: every web test (the app's startup included) starts from the same "keys present"
    state, whatever the developer's alpaca/.env holds, and nothing reads or writes that file.
    Tests that need "no keys" fake the market. The real keys for `-m live`."""
    if request.config.option.markexpr.strip() == "live":
        yield
        return
    from data_stream import config
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(config, "ENV_FILE", tmp_path_factory.mktemp("alpaca") / ".env")
        for name in config.KEY_NAMES:
            patch.setenv(name, f"FAKE{name}")
        yield


@pytest.fixture(autouse=True)
def fresh_cache(monkeypatch):
    """Each test starts with an empty cache, empty storage, fresh call budgets (so per-visitor
    limits too) and no kept prices, so results never leak between tests."""
    import shutil
    from pathlib import Path
    from urllib.parse import urlparse

    from backend.core import budget, cache, storage
    from backend.features.algorithms.price_service import PriceService
    from backend.features.algorithms.service import runs
    from backend.settings import get_settings

    def reset():
        cache.reset_backend()
        budget.reset()
        storage.reset_storage()
        shutil.rmtree(Path(urlparse(get_settings().storage_url).path), ignore_errors=True)
    reset()
    monkeypatch.setattr(runs, "prices", PriceService())
    yield
    reset()


@pytest.fixture(autouse=True)
def data_stream_hooks(monkeypatch):
    """data_stream's process-wide hooks (the shared budget, the quick-wait limit) are put back
    after each test, so a test that installs its own leaves the app's as create_app() set them."""
    from data_stream import _ratelimit
    monkeypatch.setattr(_ratelimit, "_shared", list(_ratelimit._shared))
    monkeypatch.setattr(_ratelimit, "_quick_max_wait", list(_ratelimit._quick_max_wait))


@pytest.fixture
def temp_db(monkeypatch, tmp_path):
    """The database in a throwaway file for one test (no tables yet); its engine is disposed
    afterwards."""
    import types
    from backend.core import db
    db.reset()
    monkeypatch.setattr(db, "get_settings", lambda: types.SimpleNamespace(database_url=f"sqlite:///{tmp_path}/x/t.db"))
    yield
    db.reset()


@pytest.fixture(scope="session")
def app(fake_market, fake_keys):
    from backend.main import create_app
    return create_app()


@pytest.fixture(scope="session")
def client(app):
    from fastapi.testclient import TestClient
    with TestClient(app) as c:
        yield c
