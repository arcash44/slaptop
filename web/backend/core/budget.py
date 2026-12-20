"""
Call budgets: the SEC limit and each visitor's scan limit, counted once for the whole site
when the cache is shared, and in this process otherwise.

    time.sleep(budget.reserve("sec", [("all", 9)], window=1.0))

reserve() takes the next free moment in every (lane, limit) of a budget and returns the seconds
to wait for it. The counting happens in the cache backend (CACHE_URL) if it offers reserve():
Redis does (cloud/aws/redis_cache.py), with one atomic step on its own clock, so every server
copy and the precompute task share one count. Otherwise (the in-process memory backend, or Redis
down) each process counts on its own, here, the same way.

Like the cache, sharing is optional: if the backend fails, the local count takes over and the
shared one is skipped for RETRY_AFTER_SECONDS, so a Redis outage costs one slow call, not one
per request.

install() routes data_stream's Alpaca limiter through the shared count (create_app calls it),
so with CACHE_URL=redis://, ALPACA_RATE_BUDGET is the budget for the whole account: every web
copy and the precompute task together. Without a shared count data_stream counts locally itself.
It also caps how long a visitor's quick Alpaca call waits for room (config
ALPACA_QUICK_MAX_WAIT_SECONDS): past it the call fails as "busy" instead of holding a request
thread. Scans run in data_stream's bulk lane and always wait.

Every Alpaca call the app makes runs inside alpaca_call() (sources/market.py, and the search
bar's symbol-list lookups), which turns "busy" into MarketBusy (HTTP 503), missing keys into
MarketNotSetUp (HTTP 503) and any other failure into UpstreamError (HTTP 502), so no caller maps
market-data errors itself.
"""
from __future__ import annotations

import math
import threading
import time
from contextlib import contextmanager
from typing import Dict, List, Optional, Sequence, Tuple

import data_stream as ds

from . import cache, config
from .errors import MarketBusy, MarketNotSetUp, ServiceError, UpstreamError

RETRY_AFTER_SECONDS = 30.0        # after a shared-backend failure, count locally this long
KEY_PREFIX = "slaptop:rate:"
MAX_LOCAL_KEYS = 10_000           # local counts kept (one per budget lane, e.g. per visitor)

Lanes = Sequence[Tuple[str, int]]

_down_until = [float("-inf")]     # monotonic time until which the shared backend is skipped
_lock = threading.Lock()
_shared_calls = [0]               # moments the shared backend reserved (for status())
_local: Dict[str, List[float]] = {}   # lane key -> moments reserved in this process (monotonic)


def reserve(name: str, lanes: Lanes, window: float, max_wait: float = math.inf) -> float:
    """Take the next moment that's free in every (lane, limit) of budget `name` and return the
    seconds to wait for it. If that's over max_wait nothing is taken (and the wait is still
    returned)."""
    keys = _keys(name, lanes)
    wait = _reserve_shared(keys, window, max_wait)
    return _reserve_local(keys, window, max_wait) if wait is None else wait


def _keys(name: str, lanes: Lanes) -> List[Tuple[str, int]]:
    """(key, limit) per lane. {name} is a Redis hash tag: a budget's keys stay together on a
    Redis cluster too."""
    return [(f"{KEY_PREFIX}{{{name}}}:{lane}", limit) for lane, limit in lanes]


def _reserve_shared(keys: List[Tuple[str, int]], window: float, max_wait: float) -> Optional[float]:
    """The wait from the shared count; None if there isn't one right now."""
    if time.monotonic() < _down_until[0]:
        return None
    backend = cache.fail_open("budget", cache.get_backend, None)
    take = getattr(backend, "reserve", None)
    if take is None:
        return None
    try:
        wait = max(0.0, float(take(keys, window, max_wait)))
    except Exception as e:  # noqa: BLE001 - a broken budget store must never take a page down
        _down_until[0] = time.monotonic() + RETRY_AFTER_SECONDS
        cache.log_failure("budget", e)
        return None
    if wait <= max_wait:                  # over it, the shared count took nothing
        with _lock:
            _shared_calls[0] += 1
    return wait


def _reserve_local(keys: List[Tuple[str, int]], window: float, max_wait: float) -> float:
    """The same rolling-window count, in this process."""
    with _lock:
        now = time.monotonic()
        for key, _ in keys:
            _local[key] = [t for t in _local.get(key, ()) if t > now - window]
        slot = max(_next_slot(_local[key], limit, now, window) for key, limit in keys)
        if slot - now <= max_wait:
            for key, _ in keys:
                _local[key].append(slot)
        _forget_quiet_keys(now, window)
        return slot - now


def _next_slot(moments: List[float], limit: int, now: float, window: float) -> float:
    """The earliest moment from now on with fewer than `limit` of `moments` in the window before it."""
    if len(moments) < limit:
        return now
    return max(now, sorted(moments)[-limit] + window)


def _forget_quiet_keys(now: float, window: float) -> None:
    """Past MAX_LOCAL_KEYS, drop the lanes used longest ago (lock held)."""
    if len(_local) <= MAX_LOCAL_KEYS:
        return
    quiet = sorted(_local, key=lambda k: max(_local[k], default=float("-inf")))
    for key in quiet[: len(_local) - MAX_LOCAL_KEYS + MAX_LOCAL_KEYS // 10]:
        del _local[key]


def is_shared() -> bool:
    """True if budgets are counted across copies right now."""
    backend = cache.fail_open("budget", cache.get_backend, None)
    return hasattr(backend, "reserve") and time.monotonic() >= _down_until[0]


# ---------------------------------------------------------------- Alpaca
def _alpaca(host: str, bulk_lane: bool, per_minute: int, bulk_limit: int, max_wait: float) -> Optional[float]:
    """data_stream's shared-budget hook: the wait from the shared count (nothing taken if it's
    over max_wait), or None (data_stream then counts in this process itself)."""
    lanes = [("all", per_minute)] + ([("bulk", bulk_limit)] if bulk_lane else [])
    return _reserve_shared(_keys(f"alpaca:{host}", lanes), ds.RATE_WINDOW, max_wait)


@contextmanager
def alpaca_call():
    """No room in the Alpaca budget becomes MarketBusy (retry after ALPACA_QUICK_MAX_WAIT_SECONDS),
    no Alpaca keys MarketNotSetUp, any other failure UpstreamError; our own errors pass through
    as they are."""
    try:
        yield
    except ServiceError:
        raise
    except ds.MissingKeys as e:
        raise MarketNotSetUp(config.MARKET_TEXTS["no_keys"]) from e
    except ds.RateLimitBusy as e:
        raise MarketBusy(config.MARKET_TEXTS["busy"],
                         retry_after=config.ALPACA_QUICK_MAX_WAIT_SECONDS) from e
    except Exception as e:
        raise UpstreamError(config.MARKET_TEXTS["failed"]) from e


def install() -> None:
    """Count data_stream's Alpaca calls in the shared budget (when there is one), and cap how
    long a quick call waits for room."""
    ds.use_shared_budget(_alpaca)
    ds.use_quick_wait_limit(config.ALPACA_QUICK_MAX_WAIT_SECONDS)


def status() -> dict:
    """For /readyz: whether budgets are shared, and this process's Alpaca usage."""
    return {"shared": is_shared(), "shared_reservations": _shared_calls[0],
            "alpaca": ds.rate_limit_status()}


def reset() -> None:
    """Forget a shared-backend failure, every local count and the shared reservations counted
    (tests, reconfiguration)."""
    _down_until[0] = float("-inf")
    with _lock:
        _local.clear()
        _shared_calls[0] = 0
