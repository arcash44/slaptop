"""
Per-visitor limits on expensive work, so one script can't spend the whole Alpaca budget.

    throttle.limit("algorithm-runs", client_ip(request), calls=20, seconds=60,
                   message=cfg.BUSY_TEXT)   # "... Try again in {seconds} seconds."
                                            # raises TooManyRequests (HTTP 429) when over

Only count what costs something (e.g. starting a new scan or a stock lookup that isn't cached;
reading a finished one is free). The message is the feature's own words (its config.py).
The count is a budget (core/budget.py): with a shared cache (CACHE_URL=redis://) every server
copy sees it, so a visitor gets the same limit however the load balancer spreads their
requests; otherwise, or if Redis is down, each process counts on its own. An AWS WAF
rate-based rule in front is still worth adding against floods (see cloud/README.md).
"""
from __future__ import annotations

from ..settings import get_settings
from . import budget
from .errors import TooManyRequests


def client_ip(request) -> str:
    """
    The visitor's address. Behind AWS each proxy appends the address it got the request from to
    X-Forwarded-For, so with TRUSTED_PROXIES=n the visitor is the n-th entry from the right.
    Entries further left were sent by the visitor and could say anything (a fresh fake address
    per request would dodge every limit). With no proxies: the connection's own address.
    """
    hops = get_settings().trusted_proxies
    forwarded = [a.strip() for a in request.headers.get("x-forwarded-for", "").split(",") if a.strip()]
    if hops and len(forwarded) >= hops:
        return forwarded[-hops]
    return request.client.host if request.client else "unknown"


def limit(name: str, client: str, calls: int, seconds: float, message: str) -> None:
    """Count one use of `name` by `client`; raise TooManyRequests if that's more than `calls`
    in `seconds` (and then the use isn't counted), with `message` and its {seconds} filled in
    (whole seconds until there's room, rounded up; also its Retry-After)."""
    wait = budget.reserve(f"visitor:{name}:{client}", [("hits", calls)], seconds, max_wait=0)
    if wait > 0:
        retry_after = int(wait) + 1
        raise TooManyRequests(message.format(seconds=retry_after), retry_after=retry_after)
