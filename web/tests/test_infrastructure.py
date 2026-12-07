"""
The shell's production plumbing: cache claims and fail-open behavior, storage fallbacks,
background jobs, per-visitor limits, versioned static files, security headers, the HTTP
session sources share, and the site basics (favicon, robots.txt, error pages).
"""
import logging
import threading
import time

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from backend.core import assets, budget, cache, jobs, search, security, storage, throttle
from backend.core.errors import TooManyRequests
from backend.sources import http


# ---------------------------------------------------------------- cache
class BrokenBackend:
    def get(self, key):
        raise ConnectionError("cache down")

    set = add = delete = clear = get


def test_memory_backend_add_is_first_writer_wins(monkeypatch):
    b = cache.MemoryBackend()
    assert b.add("k", 1, ttl=60) is True and b.add("k", 2, ttl=60) is False
    assert b.get("k") == (True, 1)
    b.set("old", 1, ttl=-1)                                  # expired: add may take it over
    assert b.add("old", 2, ttl=60) is True and b.get("old") == (True, 2)


def test_a_broken_cache_never_breaks_the_page(monkeypatch, caplog):
    monkeypatch.setattr(cache, "get_backend", lambda: BrokenBackend())
    monkeypatch.setattr(cache, "_last_warning", [float("-inf")])
    calls = []

    @cache.ttl_cache(seconds=60, prefix="test.broken")
    def compute(x):
        calls.append(x)
        return x * 2

    with caplog.at_level(logging.WARNING):
        assert compute(2) == 4 and compute(2) == 4             # computed each time, no error
    assert calls == [2, 2]
    assert caplog.text.count("Cache read failed") == 1          # warned once, not on every call
    compute.cache_clear()                                       # also fails quietly


def test_backends_without_claims_still_cache(monkeypatch):
    class Minimal:                                             # only get/set, like an old adapter
        def __init__(self):
            self.data = {}

        def get(self, key):
            return (key in self.data, self.data.get(key))

        def set(self, key, value, ttl):
            self.data[key] = value

    backend = Minimal()
    monkeypatch.setattr(cache, "get_backend", lambda: backend)

    @cache.ttl_cache(seconds=60, prefix="test.minimal")
    def compute():
        return "v"

    assert compute() == "v" and list(backend.data) == ["slaptop:test.minimal:():[]"]


def test_a_value_another_server_is_computing_is_waited_for(monkeypatch):
    """Server A holds the claim; server B (this call) waits and takes A's value."""
    monkeypatch.setattr(cache, "_POLL_SECONDS", (0.01,))
    calls = []

    @cache.ttl_cache(seconds=60, prefix="test.shared", wait=5)
    def compute():
        calls.append(1)
        return "mine"

    key = "slaptop:test.shared:():[]"
    cache.get_backend().add(key + cache.CLAIM_SUFFIX, 1, 60)    # another server's claim
    threading.Timer(0.05, lambda: cache.get_backend().set(key, "theirs", 60)).start()
    assert compute() == "theirs" and calls == []


def test_a_claim_that_never_finishes_is_given_up_on(monkeypatch):
    monkeypatch.setattr(cache, "_POLL_SECONDS", (0.01,))

    @cache.ttl_cache(seconds=60, prefix="test.stuck", wait=0.05)
    def compute():
        return "computed here"

    cache.get_backend().add("slaptop:test.stuck:():[]" + cache.CLAIM_SUFFIX, 1, 60)
    assert compute() == "computed here"


def test_one_computation_per_key_in_this_process():
    started, calls = threading.Event(), []

    @cache.ttl_cache(seconds=60, prefix="test.flight")
    def slow():
        calls.append(1)
        started.set()
        time.sleep(0.05)
        return len(calls)

    results = []
    threads = [threading.Thread(target=lambda: results.append(slow())) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert calls == [1] and results == [1, 1, 1, 1]
    assert slow.peek() == (True, 1)


# ---------------------------------------------------------------- storage
class BrokenStorage:
    def read_text(self, key, max_age=None):
        raise OSError("disk gone")

    def write_text(self, key, text):
        raise OSError("disk gone")


def test_cached_download_keeps_fresh_copies_and_falls_back_to_old_ones():
    calls = []

    def download():
        calls.append(1)
        return {"n": len(calls)}

    assert storage.cached_download("t/a.json", 60, download) == storage.Cached({"n": 1})
    assert storage.cached_download("t/a.json", 60, download).value == {"n": 1} and calls == [1]

    def failing():
        raise RuntimeError("source down")

    got = storage.cached_download("t/a.json", 0, failing)      # too old, download fails: last copy
    assert got.stale and got.value == {"n": 1}
    with pytest.raises(RuntimeError, match="source down"):     # no copy at all: the error
        storage.cached_download("t/none.json", 60, failing)


def test_cached_download_rechecks_after_waiting_its_turn(monkeypatch):
    """A second caller that waited on the first one's download uses it instead of downloading."""
    reads = iter([None, {"done": True}])
    monkeypatch.setattr(storage, "_read", lambda key, max_age: next(reads))
    assert storage.cached_download("t/b.json", 60, lambda: 1 / 0).value == {"done": True}


def test_broken_storage_never_breaks_the_page(monkeypatch, caplog):
    monkeypatch.setattr(storage, "storage", lambda: BrokenStorage())
    with caplog.at_level(logging.WARNING):
        assert storage.cached_download("t/c.json", 60, lambda: {"ok": 1}).value == {"ok": 1}
    assert "Storage read of t/c.json failed" in caplog.text and "not kept" in caplog.text


# ---------------------------------------------------------------- background jobs
def test_jobs_answer_quick_work_at_once_and_slow_work_later():
    assert jobs.submit("quick", lambda: 42, wait=1).result() == 42
    release = threading.Event()
    job = jobs.submit("slow", lambda: release.wait(2) and "done", wait=0.01)
    assert not job.done and "slow" in jobs.running() and job.elapsed >= 0
    again = jobs.submit("slow", lambda: "a second copy", wait=0)  # joins the running job
    assert again is job
    release.set()
    assert jobs.submit("slow", lambda: "unused", wait=1).result() == "done"
    assert "slow" not in jobs.running()


def test_before_start_runs_only_for_new_work():
    checks = []
    release = threading.Event()
    jobs.submit("gated", lambda: release.wait(2), before_start=lambda: checks.append(1))
    jobs.submit("gated", lambda: None, before_start=lambda: checks.append(2))
    release.set()
    assert checks == [1]
    with pytest.raises(TooManyRequests):
        jobs.submit("refused", lambda: None, before_start=lambda: (_ for _ in ()).throw(TooManyRequests("no")))


def test_finished_jobs_nobody_collected_are_forgotten(monkeypatch):
    job = jobs.submit("orphan", lambda: 1)
    job.future.result()
    monkeypatch.setattr(jobs, "KEEP_FINISHED_SECONDS", -1)
    jobs.submit("other", lambda: 2, wait=1)
    assert "orphan" not in jobs._jobs


def test_run_scheduled_counts_failures(caplog):
    ok, bad = [], []

    def warm():
        ok.append(1)

    def broken():
        raise RuntimeError("nope")

    feature = type("F", (), {"key": "demo", "jobs": [warm, broken]})()
    with caplog.at_level(logging.INFO):
        assert jobs.run_scheduled([feature, type("Plain", (), {"key": "x"})()]) == 1
    assert ok == [1] and "demo.broken failed" in caplog.text and "demo.warm finished" in caplog.text


# ---------------------------------------------------------------- per-visitor limits
def test_per_client_limit(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(throttle.time, "monotonic", lambda: clock[0])
    limit = throttle.PerClientLimit("test", calls=2, seconds=60)
    limit.check("a"), limit.check("a"), limit.check("b")
    with pytest.raises(TooManyRequests, match="Try again in 61 seconds") as e:
        limit.check("a")
    assert e.value.status_code == 429
    clock[0] += 60                                             # the window moved on
    limit.check("a")


def test_per_client_limit_forgets_the_quietest_visitors(monkeypatch):
    monkeypatch.setattr(throttle, "MAX_TRACKED_CLIENTS", 10)
    limit = throttle.PerClientLimit("test", calls=5, seconds=60)
    for i in range(11):
        limit.check(f"visitor-{i}")
    assert len(limit._hits) == 10 and "visitor-0" not in limit._hits


def test_per_client_limit_counts_across_copies_when_shared(monkeypatch):
    """With a shared budget the count lives there (every copy sees it), not in this process."""
    asked, answers = [], [0.0, 12.3]
    monkeypatch.setattr(budget, "reserve", lambda name, lanes, window, max_wait: asked.append(
        (name, lanes, window, max_wait)) or answers.pop(0))
    limit = throttle.PerClientLimit("runs", calls=2, seconds=60)
    limit.check("1.2.3.4")
    with pytest.raises(TooManyRequests, match="Try again in 13 seconds"):
        limit.check("1.2.3.4")
    assert asked == [("visitor:runs:1.2.3.4", [("hits", 2)], 60, 0)] * 2 and limit._hits == {}


def test_client_ip():
    assert throttle.client_ip(type("R", (), {"client": None})()) == "unknown"
    assert throttle.client_ip(type("R", (), {"client": type("C", (), {"host": "1.2.3.4"})()})()) == "1.2.3.4"


# ---------------------------------------------------------------- static files
def test_asset_urls_carry_the_version(monkeypatch):
    v = assets.version()
    assert len(v) == assets.VERSION_LENGTH and assets.asset("js/search.js") == f"/static/js/search.js?v={v}"
    monkeypatch.setattr(assets, "get_settings", lambda: type("S", (), {"static_url": "https://cdn.example/static"})())
    assert assets.asset("js/search.js") == f"https://cdn.example/static/{v}/js/search.js"


def test_static_files_cache_for_a_year_only_with_the_current_version(client):
    v = assets.version()
    fresh = client.get(f"/static/js/search.js?v={v}")
    assert fresh.status_code == 200 and fresh.headers["cache-control"] == assets.IMMUTABLE
    assert client.get("/static/js/search.js").headers["cache-control"] == assets.REVALIDATE
    assert client.get("/static/js/search.js?v=old").headers["cache-control"] == assets.REVALIDATE
    feature = client.get(f"/static/features/funds/funds.js?v={v}")
    assert feature.headers["cache-control"] == assets.IMMUTABLE


def test_core_css_is_one_bundled_file(client):
    r = client.get(f"/static/css/core.css?v={assets.version()}")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/css")
    assert r.headers["cache-control"] == assets.IMMUTABLE
    assert "\n@import" not in r.text and ".btn" in r.text and ".tile" in r.text
    page = client.get("/").text
    assert page.count('rel="stylesheet"') == 2                 # the theme + the core bundle


# ---------------------------------------------------------------- security headers
def test_every_response_has_security_headers(client):
    h = client.get("/").headers
    assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY"
    assert h["referrer-policy"] == "strict-origin-when-cross-origin" and "camera=()" in h["permissions-policy"]
    csp = h["content-security-policy"]
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp and "object-src 'none'" in csp
    assert "https://financialmodelingprep.com" in csp            # company logos (Feature.img_sources)
    assert "'unsafe-inline'" not in csp                          # no inline script or style anywhere
    assert "strict-transport-security" not in h                  # only in production (HTTPS)
    assert "content-security-policy" in client.get("/api/v1/search?q=a").headers


def test_csp_allows_a_static_host_and_the_chart_librarys_own_style():
    csp = security.content_security_policy("https://cdn.example/static", ["https://img.example/{symbol}.png", "/local"],
                                           ["'sha256-abc='"])
    assert "script-src 'self' https://cdn.example;" in csp and "img-src 'self' data: https://img.example https://cdn.example" in csp
    assert "style-src 'self' 'sha256-abc=' https://cdn.example" in csp
    assert security.origin("/static") == "" and security.origin("https://a.b/c") == "https://a.b"
    hashes = security.inline_style_hashes(assets.get_settings().core_static_dir / "vendor")
    assert hashes and all(h.startswith("'sha256-") for h in hashes)


def test_hsts_in_production_and_docs_keep_their_own_csp():
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    from starlette.applications import Starlette
    from starlette.routing import Mount
    wrapped = security.SecurityHeaders(Starlette(routes=[Mount("/", app)]), csp="default-src 'self'", hsts=True)
    with TestClient(wrapped) as c:
        h = c.get("/anything").headers
        assert "max-age=" in h["strict-transport-security"] and h["content-security-policy"] == "default-src 'self'"
        assert "content-security-policy" not in c.get("/api/docs").headers


# ---------------------------------------------------------------- site basics and errors
def test_favicon_and_robots(client):
    icon = client.get("/favicon.ico")
    assert icon.status_code == 200 and icon.content[:4] == b"\x00\x00\x01\x00" and "max-age" in icon.headers["cache-control"]
    robots = client.get("/robots.txt")
    assert robots.status_code == 200 and "Disallow: /api/" in robots.text


def test_pages_describe_themselves(client):
    home = client.get("/").text
    assert '<meta name="description"' in home and 'property="og:title"' in home and 'name="twitter:card"' in home
    assert 'rel="icon" href="/static/favicon.svg?v=' in home and 'rel="apple-touch-icon"' in home
    assert '<meta name="theme-color"' in home
    stock = client.get("/stock/AAPL").text
    assert '<link rel="canonical" href="http://testserver/stock/AAPL">' in stock
    assert "Apple Inc. (AAPL): latest price" in stock and 'rel="preload"' in stock
    assert "canonical" not in client.get("/search?q=qqqqzzzzxxxx").text   # a miss isn't a page to index


def test_unexpected_errors_get_the_friendly_page(app):
    router = APIRouter()

    @router.get("/boom")
    def boom():
        raise RuntimeError("secret internals")

    @router.get("/api/v1/boom")
    def api_boom():
        raise RuntimeError("secret internals")

    app.include_router(router)
    try:
        with TestClient(app, raise_server_exceptions=False) as c:
            page = c.get("/boom")
            assert page.status_code == 500 and "secret internals" not in page.text and "<html" in page.text
            api = c.get("/api/v1/boom")
            assert api.status_code == 500 and "secret internals" not in api.text and "detail" in api.json()
    finally:
        app.router.routes[:] = [r for r in app.router.routes if getattr(r, "path", "") not in ("/boom", "/api/v1/boom")]


def test_search_readiness(monkeypatch):
    monkeypatch.setattr(search.ds.symbols, "is_loaded", lambda: False)
    assert search.ready() is False


# ---------------------------------------------------------------- outside HTTP
def test_source_sessions_time_out_and_retry(monkeypatch):
    s = http.session("slaptop test", pool_size=3, timeout=7)
    assert s.headers["User-Agent"] == "slaptop test"
    retry = s.get_adapter("https://x.example").max_retries
    assert retry.total == 3 and 503 in retry.status_forcelist
    seen = {}
    monkeypatch.setattr(http.requests.Session, "request", lambda self, method, url, **kw: seen.update(kw) or "resp")
    assert s.get("https://x.example/a") == "resp" and seen["timeout"] == 7
    s.get("https://x.example/b", timeout=1)
    assert seen["timeout"] == 1


# ---------------------------------------------------------------- shared call budgets
class CountingBackend(cache.MemoryBackend):
    """A cache backend that can count budgets (like RedisCache), recording what it was asked."""

    def __init__(self, url="counting://", answer=0.0):
        super().__init__(url)
        self.asked, self.answer = [], answer

    def reserve(self, lanes, window, max_wait):
        self.asked.append((lanes, window, max_wait))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture
def counting(monkeypatch):
    backend = CountingBackend()
    monkeypatch.setattr(cache, "get_backend", lambda: backend)
    return backend


def test_budgets_are_local_without_a_counting_backend():
    assert budget.reserve("x", [("all", 5)], 60) is None and budget.is_shared() is False


def test_budgets_are_counted_in_the_shared_backend(counting):
    counting.answer = -0.5                                     # never a negative wait
    assert budget.reserve("sec", [("all", 9)], 1.0) == 0.0
    counting.answer = 2.0
    assert budget.reserve("v", [("hits", 3)], 60, max_wait=0) == 2.0
    assert counting.asked == [([("slaptop:rate:{sec}:all", 9)], 1.0, float("inf")),
                              ([("slaptop:rate:{v}:hits", 3)], 60, 0)]
    assert budget.is_shared() and budget.status()["shared"] is True


def test_a_broken_budget_store_falls_back_to_local_counts_for_a_while(counting, monkeypatch, caplog):
    clock = [5000.0]
    monkeypatch.setattr(budget.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(cache, "_last_warning", [float("-inf")])
    counting.answer = ConnectionError("redis down")
    with caplog.at_level(logging.WARNING):
        assert budget.reserve("alpaca:x", [("all", 190)], 60) is None
    assert "Cache budget failed" in caplog.text
    counting.answer = 0.0
    assert budget.reserve("alpaca:x", [("all", 190)], 60) is None      # skipped: no slow retries
    assert len(counting.asked) == 1 and budget.is_shared() is False
    clock[0] += budget.RETRY_AFTER_SECONDS
    assert budget.reserve("alpaca:x", [("all", 190)], 60) == 0.0       # tried again later
    assert budget.is_shared()


def test_alpaca_calls_use_the_shared_budget(counting):
    """create_app() hands data_stream the shared count; bulk calls also take a bulk-lane slot."""
    import data_stream as ds
    from data_stream import _ratelimit
    budget.install()
    assert _ratelimit._shared[0] is budget._alpaca
    lim = _ratelimit.RateLimiter(per_minute=190, host="data.alpaca.markets")
    counting.answer = 0.0
    assert lim.reserve() == 0
    counting.answer = 3.0
    assert 2.9 < lim.reserve(bulk_lane=True) <= 3.0
    key = "slaptop:rate:{alpaca:data.alpaca.markets}:"
    assert [a[0] for a in counting.asked] == [[(key + "all", 190)], [(key + "all", 190), (key + "bulk", 142)]]
    assert counting.asked[0][1] == ds.RATE_WINDOW and lim.status()["shared_calls"] == 2
    assert "alpaca" in budget.status()
