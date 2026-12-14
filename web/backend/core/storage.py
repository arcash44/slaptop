"""
File storage for things the app downloads and keeps (fund holdings, SEC filings, scan results).

    from backend.core.storage import cached_download, storage

    got = cached_download("funds/SPY.json", max_age=12 * 3600, download=fetch_spy)
    got.value, got.stale        # stale=True: the download failed, this is the last copy kept

    write_json("x/y.json", value)                   # keep a value yourself
    read_json("x/y.json", max_age=60)               # None if missing, older, or storage is down

    storage().write_text("x/y.json", text)          # the raw interface underneath
    storage().read_text("x/y.json", max_age=60)     # None if missing or older

Every source downloads through cached_download(), so they all behave the same way: a fresh
copy is reused, one download at a time for the whole site (several server copies included), a
failed download falls back to the last copy (an hour-old holdings list beats an error page),
and storage trouble (S3 unreachable) never takes the page down.

Where files live is chosen by STORAGE_URL, by its scheme:
    file:///path/to/folder    (default, built in: web/.cache) local disk
    s3://bucket/prefix        AWS S3, shared by every server. The adapter lives in
                              cloud/aws/ and server/app.py registers it.

Code using storage never changes; only the setting does.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional, Tuple
from urllib.parse import urlparse

from ..settings import get_settings
from .backends import BackendRegistry
from .cache import CLAIM_SUFFIX, claim, release, single_flight, wait_for

log = logging.getLogger(__name__)


class LocalStorage:
    def __init__(self, root: Path):
        self.root = Path(root)

    @classmethod
    def from_url(cls, url: str) -> "LocalStorage":
        return cls(Path(urlparse(url).path))

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if self.root.resolve() not in path.parents:
            raise ValueError(f"Storage key escapes the storage folder: {key!r}")
        return path

    def read_text(self, key: str, max_age: Optional[float] = None) -> Optional[str]:
        path = self._path(key)
        if not path.exists():
            return None
        if max_age is not None and time.time() - path.stat().st_mtime > max_age:
            return None
        return path.read_text()

    def write_text(self, key: str, text: str) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")        # readers never see a half-written file
        tmp.write_text(text)
        tmp.replace(path)


# ---------------------------------------------------------------- backend registry
# URL scheme -> factory(url). Cloud adapters are added by server/app.py.
_registry = BackendRegistry("storage", lambda: get_settings().storage_url, "file", {"file": LocalStorage.from_url})


def register_backend(scheme: str, factory: Callable[[str], Any]) -> None:
    """Make STORAGE_URL=<scheme>://... use factory(url). Anything with read_text/write_text works."""
    _registry.register(scheme, factory)


def storage():
    return _registry.get()


def reset_storage() -> None:
    """Forget the current backend (the next use re-reads STORAGE_URL). For tests and reconfiguration."""
    _registry.reset()


# ---------------------------------------------------------------- downloads worth keeping
@dataclass(frozen=True)
class Cached:
    value: Any                 # the JSON-ready value download() returned (now or earlier)
    stale: bool = False        # True: the latest download failed; this is the last copy kept


def read_json(key: str, max_age: Optional[float] = None) -> Optional[Any]:
    """The stored value (None if missing, too old, or storage failed: all mean "no copy")."""
    try:
        text = storage().read_text(key, max_age=max_age)
        return None if text is None else json.loads(text)
    except Exception as e:  # noqa: BLE001 - a broken store must not fail the request
        log.warning("Storage read of %s failed (%s: %s)", key, type(e).__name__, e)
        return None


def write_json(key: str, value: Any) -> None:
    """Keep a JSON-ready value; a storage failure is logged, never raised."""
    try:
        storage().write_text(key, json.dumps(value))
    except Exception as e:  # noqa: BLE001
        log.warning("Storage write of %s failed (%s: %s); not kept", key, type(e).__name__, e)


def cached_download(key: str, max_age: float, download: Callable[[], Any], wait: float = 60) -> Cached:
    """
    The copy kept under `key` if it's younger than max_age seconds; otherwise download()
    (which returns a JSON-ready value), kept for next time. Concurrent callers for one key
    share one download: in this process by a lock, across server copies by a claim in the
    shared cache (core/cache.py; with no shared cache, claims are per process and cost nothing).
    A copy that finds another's claim waits up to `wait` seconds (set it a little above the
    slowest download) for that copy's file, then downloads anyway. If the download fails and an
    older copy exists, that copy is returned with stale=True (and logged); with no copy at all,
    the download's error is raised.
    """
    fresh = read_json(key, max_age)
    if fresh is not None:
        return Cached(fresh)
    with single_flight("storage:" + key):
        fresh = read_json(key, max_age)                    # this process may just have downloaded it
        if fresh is not None:
            return Cached(fresh)
        claim_key = f"slaptop:storage:{key}{CLAIM_SUFFIX}"
        claimed = claim(claim_key, wait)
        if not claimed:                                    # another copy is downloading it
            found, fresh = wait_for(lambda: _fresh(key, max_age), claim_key, wait)
            if found:
                return Cached(fresh)
        try:
            return _download(key, download)
        finally:
            if claimed:
                release(claim_key)


def _fresh(key: str, max_age: float) -> Tuple[bool, Any]:
    fresh = read_json(key, max_age)
    return fresh is not None, fresh


def _download(key: str, download: Callable[[], Any]) -> Cached:
    """download() and keep it; if it fails, the last copy kept (stale), else its error."""
    try:
        value = download()
    except Exception as e:
        old = read_json(key)
        if old is None:
            raise
        log.warning("Download for %s failed (%s: %s); serving the last copy kept",
                    key, type(e).__name__, e)
        return Cached(old, stale=True)
    write_json(key, value)
    return Cached(value)
