"""
Call budgets shared by every server copy: the Alpaca limit, the SEC limit and each visitor's
scan limit are counted once for the whole site, not once per process.

    wait = budget.reserve("sec", [("all", 9)], window=1.0)
    if wait is None:      # no shared backend (or it's down): count locally instead
        ...
    else:
        time.sleep(wait)

The counting happens in the cache backend (CACHE_URL), if it offers reserve(): Redis does
(cloud/aws/redis_cache.py), with one atomic step on its own clock. The in-process memory
backend doesn't, because with one process each limiter's own count is already the whole truth.

Like the cache, this is optional: if the backend fails, callers fall back to their local
count, and the shared one is skipped for RETRY_AFTER_SECONDS, so a Redis outage costs one
slow call, not one per Alpaca request.

install() routes data_stream's Alpaca limiter through here (create_app calls it), so with
CACHE_URL=redis://, ALPACA_RATE_BUDGET is the budget for the whole account: every web copy
and the precompute task together.
"""
from __future__ import annotations

import math
import threading
import time
from typing import Optional, Sequence, Tuple

import data_stream as ds

from . import cache

RETRY_AFTER_SECONDS = 30.0        # after a shared-backend failure, count locally this long
KEY_PREFIX = "slaptop:rate:"

_down_until = [float("-inf")]     # monotonic time until which the shared backend is skipped
_lock = threading.Lock()
_shared_calls = [0]               # reservations the shared backend answered (for status())


def reserve(name: str, lanes: Sequence[Tuple[str, int]], window: float,
            max_wait: float = math.inf) -> Optional[float]:
    """Take the next moment that's free in every (lane, limit) of budget `name`, across all
    copies; returns the seconds to wait for it. If that's over max_wait nothing is taken (and
    the wait is still returned). None: there's no shared count; use a local one."""
    if time.monotonic() < _down_until[0]:
        return None
    backend = cache._safe("budget", cache.get_backend, None)
    take = getattr(backend, "reserve", None)
    if take is None:
        return None
    # {name} is a Redis hash tag: a budget's keys stay together on a Redis cluster too.
    keys = [(f"{KEY_PREFIX}{{{name}}}:{lane}", limit) for lane, limit in lanes]
    try:
        wait = max(0.0, float(take(keys, window, max_wait)))
    except Exception as e:  # noqa: BLE001 - a broken budget store must never take a page down
        _down_until[0] = time.monotonic() + RETRY_AFTER_SECONDS
        cache._warn("budget", e)
        return None
    with _lock:
        _shared_calls[0] += 1
    return wait


def is_shared() -> bool:
    """True if budgets are counted across copies right now."""
    backend = cache._safe("budget", cache.get_backend, None)
    return hasattr(backend, "reserve") and time.monotonic() >= _down_until[0]


# ---------------------------------------------------------------- Alpaca
def _alpaca(host: str, bulk_lane: bool, per_minute: int, bulk_limit: int) -> Optional[float]:
    lanes = [("all", per_minute)] + ([("bulk", bulk_limit)] if bulk_lane else [])
    return reserve(f"alpaca:{host}", lanes, ds.RATE_WINDOW)


def install() -> None:
    """Count data_stream's Alpaca calls in the shared budget (when there is one)."""
    ds.use_shared_budget(_alpaca)


def status() -> dict:
    """For /readyz: whether budgets are shared, and this process's Alpaca usage."""
    return {"shared": is_shared(), "shared_reservations": _shared_calls[0],
            "alpaca": ds.rate_limit_status()}


def reset() -> None:
    """Forget a shared-backend failure (tests, reconfiguration)."""
    _down_until[0] = float("-inf")
