"""data_stream._ratelimit: the per-host call budget, server headers, 429 and network retries."""
import math
import time
import types

import pytest
import requests

from data_stream import _ratelimit as rl


@pytest.fixture(autouse=True)
def no_sharing_or_wait_limit(monkeypatch):
    """Each test starts with data_stream's defaults, whatever an app built elsewhere installed:
    no shared budget, and quick calls wait as long as it takes."""
    monkeypatch.setattr(rl, "_shared", [None])
    monkeypatch.setattr(rl, "_quick_max_wait", [None])


@pytest.fixture
def sleeps(monkeypatch):
    """Record sleeps instead of waiting, and let time jump forward by what was slept."""
    slept, clock = [], [1_000_000.0]
    monkeypatch.setattr(rl.time, "time", lambda: clock[0])
    monkeypatch.setattr(rl.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(rl.time, "sleep", lambda s: (slept.append(s), clock.__setitem__(0, clock[0] + s)))
    return slept


def resp(status=200, **headers):
    return types.SimpleNamespace(status_code=status, headers=headers)


def test_budget_pauses_when_the_window_is_full(sleeps):
    lim = rl.RateLimiter(per_minute=2)
    lim.before_call(); lim.before_call()
    assert sleeps == []
    lim.before_call()                                             # third call in the same minute
    lim.before_call()                                             # a minute later: old calls expired
    assert sleeps and 59 < sleeps[0] <= 60.05
    s = lim.status()
    assert s["total_calls"] == 4 and s["total_seconds_waited"] > 59 and s["budget_per_minute"] == 2


def test_server_headers_are_respected(sleeps):
    lim = rl.RateLimiter(per_minute=100)
    lim.after_call(resp(**{"X-Ratelimit-Limit": "200", "X-Ratelimit-Remaining": "1",
                           "X-Ratelimit-Reset": str(time.time() + 10)}))
    assert (lim.limit, lim.remaining) == (200, 1)
    lim.before_call()
    assert sleeps and sleeps[0] == pytest.approx(10.05)
    assert lim.remaining is None                                  # forget it after waiting
    lim.after_call(resp(**{"X-Ratelimit-Remaining": "oops"}))     # junk headers are ignored
    lim.after_call(resp())
    assert lim.limit == 200


def install_on(session_request):
    client = types.SimpleNamespace(_session=types.SimpleNamespace(request=session_request))
    rl.install(client, per_minute=1000)
    return client


def test_install_wraps_once_and_tracks_per_host(sleeps):
    calls = []
    client = install_on(lambda m, url, **kw: calls.append(url) or resp())
    wrapped = client._session.request
    rl.install(client, per_minute=1000)
    assert client._session.request is wrapped                      # not double-wrapped
    assert client._session.request("GET", "https://data.example/v2/x").status_code == 200
    assert "data.example" in rl.status() and calls == ["https://data.example/v2/x"]


def test_429_is_retried_then_returned(sleeps):
    answers = [resp(429), resp(200)]
    client = install_on(lambda m, url, **kw: answers.pop(0))
    assert client._session.request("GET", "https://r429.example/").status_code == 200
    assert sleeps == [1.0]                                        # no reset header: 1s minimum
    always = install_on(lambda m, url, **kw: resp(429))
    assert always._session.request("GET", "https://r429b.example/").status_code == 429
    assert len(sleeps) == 1 + (rl.MAX_ATTEMPTS - 1)               # gives up after the last attempt


def test_retry_waits_are_capped(sleeps):
    """A long reset is never waited out inside a request: each wait and the total are capped."""
    far = str(time.time() + 600)
    client = install_on(lambda m, url, **kw: resp(429, **{"X-Ratelimit-Reset": far}))
    assert client._session.request("GET", "https://capped.example/").status_code == 429
    assert all(w <= rl.MAX_RETRY_WAIT for w in sleeps[1:]) and sum(sleeps) <= rl.MAX_RETRY_TOTAL + 60


def test_network_errors_back_off_then_raise(sleeps):
    answers = [requests.ConnectionError("reset"), requests.Timeout("slow"), resp()]

    def flaky(m, url, **kw):
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a
    assert install_on(flaky)._session.request("GET", "https://net.example/").status_code == 200
    assert sleeps == [1, 2]

    def down(m, url, **kw):
        raise requests.ConnectionError("down")
    with pytest.raises(requests.ConnectionError):
        install_on(down)._session.request("GET", "https://down.example/")
    assert sleeps[2:] == [1, 2, 4]                                # MAX_ATTEMPTS tries, then the error


def test_network_retries_stop_at_the_total_cap(sleeps, monkeypatch):
    monkeypatch.setattr(rl, "MAX_RETRY_TOTAL", 2.5)

    def down(m, url, **kw):
        raise requests.Timeout("slow")
    with pytest.raises(requests.Timeout):
        install_on(down)._session.request("GET", "https://slow.example/")
    assert sleeps == [1]                                          # waiting 2s more would pass 2.5s


def test_reservations_never_wait_inside_the_lock(sleeps):
    """Each call takes the next free moment straight away; the waiting happens afterwards."""
    lim = rl.RateLimiter(per_minute=2)
    waits = [lim.reserve() for _ in range(4)]
    assert waits[:2] == [0, 0] and 59 < waits[2] <= 60 and 59 < waits[3] <= 60 and sleeps == []


def test_bulk_lane_leaves_room_for_quick_calls(sleeps):
    lim = rl.RateLimiter(per_minute=4, bulk_share=0.5)              # bulk may use 2 of the 4
    assert [lim.reserve(bulk_lane=True) for _ in range(2)] == [0, 0]
    assert lim.reserve(bulk_lane=True) > 59                          # bulk is out of its share...
    assert lim.reserve() == 0                                        # ...a visitor's call isn't
    s = lim.status()
    assert s["bulk_budget_per_minute"] == 2 and s["calls_last_minute"] == 3 and s["bulk_calls_last_minute"] == 2


def test_bulk_context_routes_calls_to_the_bulk_lane(sleeps):
    lanes = []
    client = install_on(lambda m, url, **kw: resp())
    limiter = rl._limiter_for("https://lanes.example/", 1000)
    original = limiter.before_call
    limiter.before_call = lambda bulk_lane=False: (lanes.append(bulk_lane), original(bulk_lane))
    client._session.request("GET", "https://lanes.example/")
    with rl.bulk():
        client._session.request("GET", "https://lanes.example/")
    client._session.request("GET", "https://lanes.example/")
    assert lanes == [False, True, False]


def test_install_refuses_a_client_it_cant_limit():
    with pytest.raises(RuntimeError, match="no _session"):
        rl.install(types.SimpleNamespace(), per_minute=10)


def test_a_shared_budget_decides_when_it_answers(sleeps):
    """use_shared_budget(): calls take their moment from the shared (account-wide) count; when it
    can't answer (None), the local count does. Server headers still apply on top."""
    asked, answers = [], [0.0, 5.0, None, None]
    rl.use_shared_budget(lambda host, bulk, per_minute, bulk_limit, max_wait: asked.append(
        (host, bulk, per_minute, bulk_limit, max_wait)) or answers.pop(0))
    lim = rl.RateLimiter(per_minute=2, bulk_share=0.5, host="data.example")
    assert lim.reserve() == 0 and lim.reserve(bulk_lane=True) == 5.0      # shared: 2 calls, no local limit
    assert lim.reserve() > 59           # local takes over, still knowing this process's 2 calls
    lim.after_call(resp(**{"X-Ratelimit-Remaining": "0", "X-Ratelimit-Reset": str(time.time() + 600)}))
    assert lim.reserve() > 599                                             # headers: wait for the reset
    assert asked[:2] == [("data.example", False, 2, 1, math.inf), ("data.example", True, 2, 1, math.inf)]
    assert lim.status()["shared_calls"] == 2
    rl.use_shared_budget(None)
    assert rl._shared == [None]


@pytest.fixture
def quick_limit():
    """A 5-second ceiling on quick calls' waits, as the web app installs it."""
    rl.use_quick_wait_limit(5)


def test_a_quick_call_over_the_wait_limit_is_busy_and_takes_no_slot(sleeps, quick_limit):
    lim = rl.RateLimiter(per_minute=2)
    lim.before_call(); lim.before_call()
    with pytest.raises(rl.RateLimitBusy):
        lim.before_call()                                         # would wait ~60 s
    assert lim.status()["calls_last_minute"] == 2 and lim.total_calls == 2 and sleeps == []


def test_a_quick_call_is_busy_when_alpacas_own_count_is_spent(sleeps, quick_limit):
    lim = rl.RateLimiter(per_minute=100)
    lim.after_call(resp(**{"X-Ratelimit-Remaining": "0", "X-Ratelimit-Reset": str(time.time() + 600)}))
    with pytest.raises(rl.RateLimitBusy):
        lim.before_call()
    assert lim.remaining == 0 and lim.total_calls == 0            # still known for the next call


def test_a_quick_call_alpacas_own_count_rules_out_never_asks_the_shared_budget(sleeps, quick_limit):
    asked = []
    rl.use_shared_budget(lambda *args: asked.append(args) or 0.0)
    lim = rl.RateLimiter(per_minute=100)
    lim.after_call(resp(**{"X-Ratelimit-Remaining": "0", "X-Ratelimit-Reset": str(time.time() + 600)}))
    with pytest.raises(rl.RateLimitBusy):
        lim.before_call()
    assert asked == [] and lim.total_calls == 0                   # no account-wide slot wasted


def test_the_bulk_lane_and_no_limit_still_wait(sleeps, quick_limit):
    lim = rl.RateLimiter(per_minute=2, bulk_share=1.0)
    lim.before_call(); lim.before_call()
    with rl.bulk():
        lim.before_call(rl._bulk.get())                           # background work waits its turn
    assert sleeps and sleeps[0] > 59
    rl.use_quick_wait_limit(None)
    lim.before_call(); lim.before_call()                          # the default: wait as long as it takes
    assert len(sleeps) == 2 and sleeps[1] > 59


def test_the_shared_budget_is_told_the_quick_wait_limit(sleeps, quick_limit):
    asked = []
    rl.use_shared_budget(lambda host, bulk, per_minute, bulk_limit, max_wait: asked.append(max_wait) or 30.0)
    lim = rl.RateLimiter(per_minute=2)
    with pytest.raises(rl.RateLimitBusy):
        lim.reserve()                                             # the shared count took nothing
    assert lim.reserve(bulk_lane=True) == 30.0 and asked == [5, math.inf]
    assert lim.status()["shared_calls"] == 1 and lim.total_calls == 1
