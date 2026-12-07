"""
Per-visitor limits on expensive work, so one script can't spend the whole Alpaca budget.

    limit = PerClientLimit("algorithm-runs", calls=20, seconds=60)
    limit.check(client_ip(request))      # raises TooManyRequests (HTTP 429) when over

Only count what costs something (e.g. starting a new scan; reading a finished one is free).
With a shared cache (CACHE_URL=redis://) the count is shared by every server copy
(core/budget.py), so a visitor gets the same limit however the load balancer spreads their
requests; otherwise, or if Redis is down, each process counts on its own. An AWS WAF
rate-based rule in front is still worth adding against floods (see cloud/README.md).
"""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Deque, Dict

from . import budget
from .errors import TooManyRequests

MAX_TRACKED_CLIENTS = 10_000          # forget the quietest visitors past this many


def client_ip(request) -> str:
    """The visitor's address (uvicorn --proxy-headers puts the real one here behind AWS)."""
    return request.client.host if request.client else "unknown"


class PerClientLimit:
    def __init__(self, name: str, calls: int, seconds: float):
        self.name = name
        self.calls, self.seconds = calls, seconds
        self._hits: Dict[str, Deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, client: str) -> None:
        """Count one use by `client`; raise TooManyRequests if it's over the limit."""
        wait = budget.reserve(f"visitor:{self.name}:{client}", [("hits", self.calls)], self.seconds,
                              max_wait=0)
        if wait is not None:                      # counted across every copy
            if wait > 0:
                self._refuse(wait)
            return
        now = time.monotonic()
        with self._lock:
            hits = self._hits.setdefault(client, deque())
            while hits and now - hits[0] >= self.seconds:
                hits.popleft()
            if len(hits) >= self.calls:
                self._refuse(self.seconds - (now - hits[0]))
            hits.append(now)
            if len(self._hits) > MAX_TRACKED_CLIENTS:
                idle = sorted(self._hits, key=lambda c: self._hits[c][-1] if self._hits[c] else 0)
                for c in idle[: MAX_TRACKED_CLIENTS // 10]:
                    del self._hits[c]

    @staticmethod
    def _refuse(wait: float) -> None:
        raise TooManyRequests(f"Too many new runs in a short time. Try again in {int(wait) + 1} seconds.")
