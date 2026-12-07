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
    sources.SOURCES.update(fakes)
    yield fake_alpaca
    sources.SOURCES.update(saved)


@pytest.fixture(autouse=True)
def fresh_cache():
    """Each test starts with an empty cache, empty storage and no kept prices, so results
    never leak between tests."""
    import shutil
    from pathlib import Path
    from urllib.parse import urlparse

    from backend.core import budget, cache, storage
    from backend.features.algorithms import api as algorithms_api, service as algorithms
    from backend.settings import get_settings

    def reset():
        cache.reset_backend()
        budget.reset()
        storage.reset_storage()
        shutil.rmtree(Path(urlparse(get_settings().storage_url).path), ignore_errors=True)
        algorithms.bar_store.clear()
        algorithms_api.new_runs._hits.clear()          # the per-visitor limit starts fresh
    reset()
    yield
    reset()


@pytest.fixture(scope="session")
def app(fake_market):
    from backend.main import create_app
    return create_app()


@pytest.fixture(scope="session")
def client(app):
    from fastapi.testclient import TestClient
    with TestClient(app) as c:
        yield c
