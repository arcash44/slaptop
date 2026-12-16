"""
Keeps every REST call under your plan's limit (200/min on the free plan).

All API clients in config.py pass through here, so you can call any function
in a loop without worrying about hitting the limit: if you get close, calls
pause until there's room instead of failing.

How it works:
  1. Counts calls in a rolling 60-second window per Alpaca host. Each call reserves the next
     free moment, then waits for it without holding a lock, so threads never queue behind
     another thread's sleep.
  2. Two lanes. Big background work (a scan of 1,500 companies) runs inside `with bulk():`
     and may use at most BULK_SHARE of the budget, so a visitor's quick call (one stock's
     price) always finds room instead of waiting behind the scan.
  3. Reads Alpaca's X-Ratelimit-Remaining / X-Ratelimit-Reset response headers
     and waits for the reset if the server says you're out.
  4. Optionally shared: a server running several copies (or processes) can hand in one
     account-wide count with use_shared_budget(); each call then reserves its moment there.
     If the shared count is unavailable, the local one takes over.
  5. A 429 (rate limited) or a network blip (connection reset, timeout) is retried, waiting
     at most MAX_RETRY_WAIT seconds each time and MAX_RETRY_TOTAL in all: a web request
     shouldn't hang for minutes.
  6. Optionally a ceiling on how long a quick call waits for room: with
     use_quick_wait_limit(seconds), a call outside bulk() that would wait longer takes no slot
     and raises RateLimitBusy, so a web server answers "busy, try again" instead of holding a
     request thread while a crawl or a burst uses the budget. The bulk lane always waits
     (background work), and so does everything by default (scripts and notebooks).

Check usage any time:  data_stream.rate_limit_status()
"""
from __future__ import annotations

import contextlib
import contextvars
import logging
import math
import threading
import time
from typing import Callable, Iterable, List, Optional
from urllib.parse import urlparse

import requests

log = logging.getLogger(__name__)

WINDOW = 60.0                 # seconds the per-minute budget is counted over
BULK_SHARE = 0.75             # most of the budget the bulk lane may use
MAX_ATTEMPTS = 4              # tries per call (the first + 3 retries)
MAX_RETRY_WAIT = 8.0          # seconds, longest single wait before a retry
MAX_RETRY_TOTAL = 30.0        # seconds, give up retrying past this

_bulk = contextvars.ContextVar("data_stream_bulk", default=False)

# (host, bulk_lane, per_minute, bulk_limit, max_wait) -> seconds to wait, or None to count locally
SharedBudget = Callable[[str, bool, int, int, float], Optional[float]]
_shared: List[Optional[SharedBudget]] = [None]
_quick_max_wait: List[Optional[float]] = [None]   # seconds a quick call may wait; None: no limit


class RateLimitBusy(Exception):
    """A quick call would have waited longer than use_quick_wait_limit() allows for room in
    the budget. Nothing was counted: trying again later is safe."""


def use_shared_budget(reserve: Optional[SharedBudget]) -> None:
    """Count calls in a budget shared with other processes. `reserve(host, bulk_lane,
    per_minute, bulk_limit, max_wait)` takes the next free moment in that shared rolling window
    (the bulk lane limited to bulk_limit) and returns the seconds to wait; if that's over
    max_wait it takes nothing (and still returns the wait). It returns None if it can't count,
    in which case this process's own count is used. None turns sharing off."""
    _shared[0] = reserve


def use_quick_wait_limit(seconds: Optional[float]) -> None:
    """Quick calls (outside bulk()) that would wait more than `seconds` for room raise
    RateLimitBusy instead, taking no slot. None (the default) waits as long as it takes."""
    _quick_max_wait[0] = seconds


@contextlib.contextmanager
def bulk():
    """Calls made inside use the bulk lane (at most BULK_SHARE of the budget):
        with data_stream.bulk():
            data_stream.get_bars(fifteen_hundred_symbols, "1Day", start="5y")
    """
    token = _bulk.set(True)
    try:
        yield
    finally:
        _bulk.reset(token)


def _next_slot(times: Iterable[float], limit: int, now: float) -> float:
    """The earliest moment from now on with fewer than `limit` of `times` in the window before it."""
    recent = sorted(t for t in times if t > now - WINDOW)
    if len(recent) < limit:
        return now
    return max(now, recent[-limit] + WINDOW)


class RateLimiter:
    def __init__(self, per_minute: int, bulk_share: float = BULK_SHARE, host: str = ""):
        self.host = host
        self.per_minute = per_minute
        self.bulk_limit = max(1, int(per_minute * bulk_share))
        self._calls: List[float] = []        # reserved moments, every lane
        self._bulk_calls: List[float] = []   # ... the bulk lane's
        self._lock = threading.Lock()
        self.limit = None        # from server headers
        self.remaining = None
        self.reset_at = None     # unix time
        self.total_calls = 0
        self.total_wait = 0.0
        self.shared_calls = 0    # calls whose moment came from the shared budget

    def reserve(self, bulk_lane: bool = False) -> float:
        """Take the next free moment for one call; returns how long to wait for it. A quick call
        whose wait would be over the quick-wait limit takes nothing and raises RateLimitBusy.
        Alpaca's own count is checked first, so a call it rules out never takes a moment in the
        shared budget (a slot other copies would then wait behind for nothing)."""
        max_wait = _quick_max_wait[0]
        if bulk_lane or max_wait is None:
            max_wait = math.inf
        with self._lock:
            now = time.time()
            server_ready = self._server_ready_at(now)
        if server_ready - now > max_wait:
            raise RateLimitBusy(f"Alpaca's own count has no room for {server_ready - now:.1f}s")
        shared = _shared[0]
        shared_wait = shared(self.host, bulk_lane, self.per_minute, self.bulk_limit, max_wait) if shared else None
        with self._lock:
            now = time.time()
            self._calls = [t for t in self._calls if t > now - WINDOW]
            self._bulk_calls = [t for t in self._bulk_calls if t > now - WINDOW]
            if shared_wait is not None:          # the account-wide count decided
                slot = now + shared_wait
            else:
                slot = _next_slot(self._calls, self.per_minute, now)
                if bulk_lane:
                    slot = max(slot, _next_slot(self._bulk_calls, self.bulk_limit, now))
            slot = max(slot, server_ready)
            if slot - now > max_wait:
                raise RateLimitBusy(f"No room in the Alpaca budget for {slot - now:.1f}s")
            if server_ready > now:               # this call waits for the reset: the next needn't
                self.remaining = None
            if shared_wait is not None:
                self.shared_calls += 1
            self._calls.append(slot)
            if bulk_lane:
                self._bulk_calls.append(slot)
            self.total_calls += 1
            wait = slot - now
            self.total_wait += wait
            return wait

    def _server_ready_at(self, now: float) -> float:
        """When Alpaca's own count (its last response's headers) has room again: just after its
        reset if it said at most one call was left before then, otherwise `now`."""
        if self.remaining is not None and self.remaining <= 1 and self.reset_at and self.reset_at > now:
            return self.reset_at + 0.05
        return now

    def before_call(self, bulk_lane: bool = False) -> None:
        wait = self.reserve(bulk_lane)
        if wait > 0:
            log.info("Rate limit: pausing %.1fs%s", wait, " (bulk)" if bulk_lane else "")
            time.sleep(wait)

    def after_call(self, response):
        h = response.headers
        try:
            self.limit = int(h.get("X-Ratelimit-Limit", self.limit or 0)) or self.limit
            if "X-Ratelimit-Remaining" in h:
                self.remaining = int(h["X-Ratelimit-Remaining"])
            if "X-Ratelimit-Reset" in h:
                self.reset_at = float(h["X-Ratelimit-Reset"])
        except (TypeError, ValueError):
            pass

    def status(self) -> dict:
        now = time.time()
        with self._lock:
            recent = sum(1 for t in self._calls if now - WINDOW < t <= now)
            recent_bulk = sum(1 for t in self._bulk_calls if now - WINDOW < t <= now)
        return {"calls_last_minute": recent, "bulk_calls_last_minute": recent_bulk,
                "budget_per_minute": self.per_minute, "bulk_budget_per_minute": self.bulk_limit,
                "server_limit": self.limit, "server_remaining": self.remaining,
                "total_calls": self.total_calls, "shared_calls": self.shared_calls,
                "total_seconds_waited": round(self.total_wait, 1)}


_limiters: dict = {}
_registry_lock = threading.Lock()


def _limiter_for(url: str, per_minute: int) -> RateLimiter:
    host = urlparse(url).netloc
    with _registry_lock:
        if host not in _limiters:
            _limiters[host] = RateLimiter(per_minute, host=host)
        return _limiters[host]


def install(client, per_minute: int):
    """Route an alpaca-py REST client's HTTP calls through the limiter."""
    session = getattr(client, "_session", None)
    if session is None or not hasattr(session, "request"):
        # alpaca-py keeps its requests.Session in the private `_session`. If a new version
        # changes that, calls would silently skip the limiter: refuse to run instead.
        raise RuntimeError(f"{type(client).__name__} has no _session: this alpaca-py version isn't "
                           "supported by data_stream's rate limiter (see requirements.txt)")
    if getattr(session, "_ds_limited", False):
        return client
    original = session.request

    def limited_request(method, url, **kwargs):
        limiter = _limiter_for(url, per_minute)
        lane = _bulk.get()
        started = time.monotonic()
        for attempt in range(MAX_ATTEMPTS):
            last = attempt == MAX_ATTEMPTS - 1
            limiter.before_call(lane)
            try:
                response = original(method, url, **kwargs)
            except (requests.ConnectionError, requests.Timeout) as e:
                wait = min(2 ** attempt, MAX_RETRY_WAIT)            # 1, 2, 4s
                if last or time.monotonic() - started + wait > MAX_RETRY_TOTAL:
                    raise
                log.warning("Network error (%s), retrying in %ss", type(e).__name__, wait)
                time.sleep(wait)
                continue
            limiter.after_call(response)
            if response.status_code != 429:
                return response
            wait = min(max((limiter.reset_at or 0) - time.time(), 1.0), MAX_RETRY_WAIT)
            if last or time.monotonic() - started + wait > MAX_RETRY_TOTAL:
                return response
            log.warning("429 rate limited by Alpaca, retrying in %.1fs", wait)
            time.sleep(wait)

    session.request = limited_request
    session._ds_limited = True
    return client


def status() -> dict:
    """Usage per Alpaca host (data API and trading API have separate limits)."""
    return {host: lim.status() for host, lim in _limiters.items()}
