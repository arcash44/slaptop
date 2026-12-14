"""
Short-lived caching, so the same Alpaca data isn't fetched twice within seconds.

    from backend.core.cache import ttl_cache

    @ttl_cache(seconds=30)
    def get_thing(symbol): ...

    get_thing.peek("AAPL")     # (found, value) without computing anything
    get_thing.cache_clear()

It works the same on a service method:

    class StocksService:
        @ttl_cache(seconds=lambda self: self.cfg.QUOTE_CACHE_SECONDS)
        def quote(self, symbol): ...

    stocks.quote.peek("AAPL")

The key leaves out the instance itself (its memory address differs in every server copy, and
copies must find each other's values). So instances of one class share entries, unless one sets
a `cache_scope`: a service built with other dependencies (a fake market in a test, a second
market-data plan, one per account) sets cache_scope = "<name>" and gets entries of its own.
Arguments must have a stable repr (plain values, or frozen dataclasses of plain values), never a
module or a service.

Where cached values live is chosen by CACHE_URL, by its scheme:
    memory://                 (default, built in) inside this server process
    redis://host:6379/0       shared by every server (AWS ElastiCache). The adapter lives
                              in cloud/aws/ and server/app.py registers it.

What @ttl_cache promises, whichever backend is used:
  - One caller computes a missing value; the others wait for its answer. Inside a process
    that's a lock per key. On a shared backend the first caller also leaves a short claim,
    so other servers wait for it too instead of repeating the work. So ten visitors opening
    the same cold page cost one Alpaca download, not ten.
  - The cache is optional. If the backend fails (a Redis failover, a network blip), calls
    go straight to the function, with a warning in the log at most once a minute.
  - Values must be JSON-ready (dicts, lists, strings, numbers, None) so any backend can store them.

A backend is anything with get / set / clear; add (set only if missing) and delete make the
cross-server claim work. Code using @ttl_cache never changes; only the setting does.
"""
from __future__ import annotations

import functools
import heapq
import logging
import threading
import time
from contextlib import contextmanager
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from ..settings import get_settings
from .backends import BackendRegistry

log = logging.getLogger(__name__)

CLAIM_SUFFIX = ":computing"       # key a server holds while it computes a value
WARN_EVERY_SECONDS = 60           # cache failures are logged at most this often
_POLL_SECONDS = (0.1, 0.25, 0.5, 1.0)   # how often a waiting server re-checks a shared value


class MemoryBackend:
    """Per-process dictionary with expiry. Fine for one server; not shared between servers."""

    def __init__(self, url: str = "memory://", max_items: int = 4096):
        self._data: dict = {}
        self._lock = threading.Lock()
        self._max = max_items

    def get(self, key: str) -> Tuple[bool, Any]:
        with self._lock:
            hit = self._data.get(key)
            if hit and hit[0] > time.time():
                return True, hit[1]
            return False, None

    def set(self, key: str, value: Any, ttl: float) -> None:
        with self._lock:
            self._data[key] = (time.time() + ttl, value)
            if len(self._data) > self._max:  # drop the soonest-to-expire quarter
                oldest = heapq.nsmallest(self._max // 4, self._data.items(), key=lambda kv: kv[1][0])
                for k, _ in oldest:
                    self._data.pop(k, None)

    def add(self, key: str, value: Any, ttl: float) -> bool:
        """Set only if missing (or expired). True if this call set it."""
        with self._lock:
            hit = self._data.get(key)
            if hit and hit[0] > time.time():
                return False
            self._data[key] = (time.time() + ttl, value)
            return True

    def delete(self, key: str) -> None:
        with self._lock:
            self._data.pop(key, None)

    def clear(self, prefix: str = "") -> None:
        with self._lock:
            for k in [k for k in self._data if k.startswith(prefix)]:
                self._data.pop(k, None)


# ---------------------------------------------------------------- backend registry
# URL scheme -> factory(url). Cloud adapters are added by server/app.py.
_registry = BackendRegistry("cache", lambda: get_settings().cache_url, "memory", {"memory": MemoryBackend})


def register_backend(scheme: str, factory: Callable[[str], Any]) -> None:
    """Make CACHE_URL=<scheme>://... use factory(url). Anything with get/set/clear works."""
    _registry.register(scheme, factory)


def get_backend():
    return _registry.get()


def reset_backend() -> None:
    """Forget the current backend (the next use re-reads CACHE_URL). For tests and reconfiguration."""
    _registry.reset()


# ---------------------------------------------------------------- fail-open backend calls
_last_warning = [float("-inf")]         # monotonic time of the last warning (none yet)


def log_failure(action: str, exc: Exception) -> None:
    """Log a broken cache (or budget) call, at most once every WARN_EVERY_SECONDS."""
    now = time.monotonic()
    if now - _last_warning[0] >= WARN_EVERY_SECONDS:
        _last_warning[0] = now
        log.warning("Cache %s failed (%s: %s); serving without the cache", action, type(exc).__name__, exc)


def fail_open(action: str, call: Callable[[], Any], fallback: Any) -> Any:
    """Run one backend call; on any failure log it (rate-limited) and return the fallback."""
    try:
        return call()
    except Exception as e:  # noqa: BLE001 - the cache must never take a page down
        log_failure(action, e)
        return fallback


def get(key: str) -> Tuple[bool, Any]:
    """(found, value) for a full key; (False, None) if missing or the cache is down."""
    return fail_open("read", lambda: get_backend().get(key), (False, None))


def put(key: str, value: Any, ttl: float) -> None:
    fail_open("write", lambda: get_backend().set(key, value, ttl), None)


def claim(key: str, seconds: float, value: Any = 1) -> bool:
    """Set key to value for `seconds` only if nobody holds it. True if this caller now holds it,
    or if there's no one to tell (a backend without add, or a broken one)."""
    backend = fail_open("claim", get_backend, None)
    add = getattr(backend, "add", None)
    if add is None:
        return True
    return fail_open("claim", lambda: add(key, value, max(1.0, seconds)), True)


def release(key: str) -> None:
    backend = fail_open("release", get_backend, None)
    delete = getattr(backend, "delete", None)
    if delete is not None:
        fail_open("release", lambda: delete(key), None)


def wait_for(look: Callable[[], Tuple[bool, Any]], claim_key: str, seconds: float) -> Tuple[bool, Any]:
    """Another server holds `claim_key` while it computes a value: poll look() -> (found, value)
    until it finds it, the claim goes, or `seconds` pass. Shared by ttl_cache and storage."""
    deadline, polls = time.monotonic() + seconds, 0
    while True:
        found, value = look()
        if found:
            return found, value
        if not get(claim_key)[0] or time.monotonic() >= deadline:
            return look()                     # it finished (or gave up): one last look
        time.sleep(_POLL_SECONDS[min(polls, len(_POLL_SECONDS) - 1)])
        polls += 1


# ---------------------------------------------------------------- one computation per key
_key_locks: Dict[str, List] = {}              # key -> [lock, number of threads using it]
_key_locks_guard = threading.Lock()


@contextmanager
def single_flight(key: str):
    """Only one thread in this process runs the block for `key` at a time; others wait their turn."""
    with _key_locks_guard:
        entry = _key_locks.setdefault(key, [threading.Lock(), 0])
        entry[1] += 1
    try:
        with entry[0]:
            yield
    finally:
        with _key_locks_guard:
            entry[1] -= 1
            if entry[1] == 0:
                _key_locks.pop(key, None)


# ---------------------------------------------------------------- decorator
Setting = Union[float, Callable[..., float]]


def ttl_cache(seconds: Setting, prefix: Optional[str] = None, wait: Setting = 30):
    """
    Cache a function's result per arguments for `seconds`. `wait`: how long another server's
    claim on the same key is waited for before computing anyway (set it a little above the
    function's slowest run). Either may be a function, read at each call: on a method it gets
    the instance (lambda self: self.cfg.QUOTE_CACHE_SECONDS), so settings are never copied at import.
    """
    def decorator(fn):
        return _Cached(fn, prefix or f"{fn.__module__}.{fn.__qualname__}", seconds, wait)
    return decorator


class _Cached:
    """A @ttl_cache function. On a method, reading it from an instance gives a copy bound to
    that instance, so calls, peek() and the cache_scope all know which instance it is."""

    def __init__(self, fn: Callable, name: str, seconds: Setting, wait: Setting, instance: Any = None):
        functools.update_wrapper(self, fn)
        self._fn, self._name, self._seconds, self._wait, self._instance = fn, name, seconds, wait, instance

    def __get__(self, instance, owner=None):
        return self if instance is None else _Cached(self._fn, self._name, self._seconds, self._wait, instance)

    def _key(self, args, kwargs) -> str:
        scope = getattr(self._instance, "cache_scope", "")
        return f"slaptop:{self._name}:{scope}:{args!r}:{sorted(kwargs.items())!r}"

    def _read(self, setting: Setting) -> float:
        if not callable(setting):
            return setting
        return setting() if self._instance is None else setting(self._instance)

    def __call__(self, *args, **kwargs):
        key = self._key(args, kwargs)
        found, value = get(key)
        if found:
            return value
        with single_flight(key):                       # later callers in this process wait here
            found, value = get(key)
            if found:
                return value
            wait = self._read(self._wait)
            claimed = claim(key + CLAIM_SUFFIX, wait)
            if not claimed:                           # another server is on it
                found, value = wait_for(lambda: get(key), key + CLAIM_SUFFIX, wait)
                if found:
                    return value
            try:
                bound = args if self._instance is None else (self._instance, *args)
                value = self._fn(*bound, **kwargs)
                put(key, value, self._read(self._seconds))
            finally:
                if claimed:
                    release(key + CLAIM_SUFFIX)
            return value

    def peek(self, *args, **kwargs) -> Tuple[bool, Any]:
        """(found, value) for these arguments, without computing anything."""
        return get(self._key(args, kwargs))

    def cache_clear(self) -> None:
        """Forget every cached value of this function (every instance and argument)."""
        fail_open("clear", lambda: get_backend().clear(f"slaptop:{self._name}:"), None)
