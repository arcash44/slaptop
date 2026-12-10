"""
Outside data sources: every service the backend downloads from, one file each. (Alpaca market
data is the data layer, its own package: alpaca/data_stream; market.py is the web app's door to it.)

    market.py      Alpaca market data: companies, prices, calendar (through data_stream)
    ssga.py        State Street (SPDR) fund holdings          www.ssga.com
    sec_edgar.py   figures companies file with the SEC (EPS)  www.sec.gov, data.sec.gov
    http.py        the pooled, retrying HTTP session every source uses

Rules for this folder:
- A source downloads and parses, nothing more: it returns plain data (holdings.py, sec_edgar.Fact).
  What the data means for a page is the feature's job, in its services.
- Sources never import features. A feature names the source it uses in its config.py
  (funds ISSUER_SOURCES, algorithms EARNINGS_SOURCE), and only service files use one.
- Requests go through http.session() (pooled connection, retries, timeout, User-Agent).
- Downloads are kept with core/storage.cached_download(key, max_age, download), the same way in
  every source: a fresh copy is reused, and when the outside service fails the last copy is
  served (marked stale) instead of an error. Local disk now, S3 on AWS.
- Failures with no copy to fall back on raise SourceError (HTTP 502, logged) or another
  core/errors.py error.
- A new outside host goes in AGENTS.md, "Moving to AWS" (outbound HTTPS).

To add a source: write <name>.py with a class (see holdings.py for what a holdings source
provides), add it to SOURCES below, and name it in the feature's config.py. A service looks one
up by name with source(name), which builds it on first use (one per process), so a process only
pays for (and connects to) the sources it uses. A service takes that lookup as an argument, so a
unit test passes its own: FundsService(source={"ssga": fake}.get). `market` isn't in SOURCES:
features don't pick a market by name.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Callable, Dict, Optional

from .base import SourceError
from .holdings import Holding, HoldingsSnapshot
from .market import Company, MarketData, market
from .sec_edgar import Fact, SecEdgar, SecIdentityMissing
from .ssga import Ssga

SOURCES: Dict[str, Callable[[], object]] = {      # name -> how to build it
    "ssga": Ssga,
    "sec_edgar": SecEdgar,
}


@lru_cache(maxsize=None)
def source(name: str) -> Optional[object]:
    """The source called `name` (a feature's config names it), built on first use; None if
    there's no such source."""
    build = SOURCES.get(name)
    return build() if build else None


__all__ = ["SOURCES", "source", "SourceError", "Holding", "HoldingsSnapshot", "Fact",
           "SecEdgar", "SecIdentityMissing", "Ssga", "Company", "MarketData", "market"]
