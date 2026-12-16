"""
Errors a service (or a route checking its input) can raise, each with the HTTP status it means.
One handler in main.py turns them into a JSON error for /api/... and a friendly page for
browsers, so routes never map errors to status codes themselves (no HTTPException, no
try/except around a service call).

    from backend.core.errors import NotFound

    def get_thing(key):
        if key not in things:
            raise NotFound(f"{key} isn't a thing we know.")

Subclass the closest one for a feature's own errors (e.g. HoldingsUnavailable(Unavailable)),
so callers can still catch the specific case.
"""
from __future__ import annotations


class ServiceError(Exception):
    """Base class. `status_code` is the HTTP status; the message is shown to the visitor."""
    status_code = 500
    log_traceback = False             # True for failures worth investigating (logged by main.py)


class BadRequest(ServiceError):
    """The request itself is wrong: an unknown option, a malformed value (HTTP 400)."""
    status_code = 400


class InvalidParam(BadRequest):
    """A well-formed request with a value that isn't allowed, e.g. ?ratio=0.7 (HTTP 422)."""
    status_code = 422


class NotFound(ServiceError):
    """The thing asked for doesn't exist (an unknown fund, algorithm, ...)."""
    status_code = 404


def unknown_symbol_message(symbol: str, kind: str = "stock or fund") -> str:
    """What a page shows for a ticker we don't know (kind: "stock", "fund", "stock or fund")."""
    return f"{symbol.strip().upper()} isn't a {kind} we recognize."


class UnknownSymbol(NotFound):
    """A ticker that isn't a stock or fund we know (HTTP 404)."""

    def __init__(self, symbol: str, kind: str = "stock or fund"):
        super().__init__(unknown_symbol_message(symbol, kind))


class TooManyRequests(ServiceError):
    """This visitor started too much expensive work too quickly (HTTP 429)."""
    status_code = 429


class Unavailable(ServiceError):
    """It exists, but can't be served yet (e.g. no data source is set up for it)."""
    status_code = 503


class UpstreamError(ServiceError):
    """An outside source (market data, a fund issuer) failed or sent something unexpected."""
    status_code = 502
    log_traceback = True


class MarketBusy(UpstreamError):
    """The market data budget has no room for a visitor's call right now (HTTP 503). An
    UpstreamError, so every page that degrades on a failed source degrades on this too; not
    logged with a traceback: it's expected under load, not a fault."""
    status_code = 503
    log_traceback = False
