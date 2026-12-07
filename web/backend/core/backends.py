"""
Pluggable infrastructure, chosen by a URL setting's scheme. cache.py and storage.py
each keep one registry:

    CACHE_URL=memory://        -> MemoryBackend (built in)
    CACHE_URL=redis://host/0   -> RedisCache    (registered by server/app.py from cloud/)

The backend ships the local implementations; server/app.py registers the cloud ones.
Nothing connects until first use, so the app starts fine with any setting.
"""
from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Dict
from urllib.parse import urlparse

log = logging.getLogger(__name__)


class BackendRegistry:
    """URL scheme -> factory(url); builds the configured backend once, on first use."""

    def __init__(self, kind: str, read_url: Callable[[], str], default_scheme: str,
                 factories: Dict[str, Callable[[str], Any]]):
        self.kind = kind                      # "cache", "storage": used in messages
        self._read_url = read_url             # reads the setting (late, so tests can change it)
        self._default_scheme = default_scheme
        self._factories = dict(factories)
        self._instance = None
        self._lock = threading.Lock()

    def register(self, scheme: str, factory: Callable[[str], Any]) -> None:
        self._factories[scheme] = factory

    @property
    def factories(self) -> Dict[str, Callable[[str], Any]]:
        """The registered schemes (a copy)."""
        return dict(self._factories)

    def get(self):
        instance = self._instance          # fast path: every cache call comes through here
        if instance is not None:
            return instance
        with self._lock:                   # first use: build it once, even with many threads
            if self._instance is None:
                url = self._read_url()
                scheme = urlparse(url).scheme or self._default_scheme
                if scheme not in self._factories:
                    raise RuntimeError(
                        f"No {self.kind} backend for {scheme}:// (registered: {sorted(self._factories)}). "
                        "Cloud backends are registered by server/app.py.")
                self._instance = self._factories[scheme](url)
                log.info("%s backend: %s", self.kind.capitalize(), type(self._instance).__name__)
            return self._instance

    def reset(self) -> None:
        """Forget the current backend; the next use re-reads the setting."""
        with self._lock:
            self._instance = None
