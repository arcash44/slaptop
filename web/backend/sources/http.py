"""
The HTTP client every source uses: one pooled session per source, so repeated calls reuse the
connection (no new TLS handshake per request) and all behave the same way:

    session = http.session(user_agent="slaptop ...")
    resp = session.get(url)                 # default timeout; retried on 5xx / connection errors

    - retries: up to RETRIES times on connection errors and 429/5xx answers, with backoff
      (0.5s, 1s, 2s); a 404 or 403 comes back at once for the source to interpret
    - every request has a timeout (TIMEOUT seconds) and the source's User-Agent
"""
from __future__ import annotations

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

TIMEOUT = 30                        # seconds, per request (connect + each read)
RETRIES = 3
BACKOFF = 0.5                       # seconds: 0.5, 1, 2 between retries
RETRY_STATUSES = (429, 500, 502, 503, 504)


class Session(requests.Session):
    """requests.Session with a default timeout."""

    def __init__(self, timeout: float = TIMEOUT):
        super().__init__()
        self.timeout = timeout

    def request(self, method, url, **kwargs):
        kwargs.setdefault("timeout", self.timeout)
        return super().request(method, url, **kwargs)


def session(user_agent: str = "", pool_size: int = 10, timeout: float = TIMEOUT) -> Session:
    s = Session(timeout)
    retry = Retry(total=RETRIES, connect=RETRIES, read=RETRIES, status=RETRIES, backoff_factor=BACKOFF,
                  status_forcelist=RETRY_STATUSES, allowed_methods=frozenset({"GET", "HEAD"}),
                  raise_on_status=False, respect_retry_after_header=True)
    adapter = HTTPAdapter(max_retries=retry, pool_connections=pool_size, pool_maxsize=pool_size)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    if user_agent:
        s.headers["User-Agent"] = user_agent
    return s
