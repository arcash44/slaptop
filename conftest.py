"""
Test setup shared by every test folder (alpaca/, web/, server/, cloud/). Everything runs offline:
  - Alpaca is replaced by data_stream_testing.FakeAlpaca for the whole run
  - cache, storage and database point at a throwaway folder
Live checks against real servers are marked `live` and skipped unless you run `pytest -m live`.
"""
import os
import tempfile

TMP = tempfile.mkdtemp(prefix="slaptop-tests-")
# Must be set before the backend reads its settings.
os.environ.update(ENVIRONMENT="test", CACHE_URL="memory://", STATIC_URL="/static",
                  STORAGE_URL=f"file://{TMP}/storage", DATABASE_URL=f"sqlite:///{TMP}/db/test.db",
                  LOG_FORMAT="text", LOG_LEVEL="info")
for name in ("DISABLED_FEATURES", "THEME"):
    os.environ.pop(name, None)

import pytest  # noqa: E402


def live_run(config) -> bool:
    """True for `pytest -m live`: those tests talk to the real servers."""
    return config.option.markexpr.strip() == "live"


@pytest.fixture(scope="session", autouse=True)
def fake_alpaca(request):
    """Fake Alpaca clients for the whole run (skipped when only live tests were selected)."""
    if live_run(request.config):
        yield None
        return
    from data_stream_testing import FakeAlpaca
    fake = FakeAlpaca().install()
    yield fake
    fake.uninstall()
