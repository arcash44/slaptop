"""
What a fund-holdings source returns. A holdings source (ssga.py, and later Vanguard, iShares, ...)
is a class with:

    name                          human name shown as the data source, e.g. "State Street (SPDR)"
    fetch(fund_symbol, max_age)   -> HoldingsSnapshot: the copy kept in storage if younger than
                                     max_age seconds, else a fresh download (through
                                     core/storage.cached_download). If the download fails, the
                                     last copy comes back with stale=True; with no copy at all
                                     it raises SourceError.

The Funds feature picks the source for each fund (funds/config.py ISSUER_SOURCES).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import List, Optional


@dataclass
class Holding:
    symbol: str                 # ticker as the source gives it ("BRK.B", or "" for cash etc.)
    name: str
    weight: float               # percent of the fund, e.g. 7.91 means 7.91%
    sector: Optional[str] = None  # GICS sector as the source gives it (None: not given)


@dataclass
class HoldingsSnapshot:
    fund_symbol: str
    as_of: Optional[str]        # date the issuer published, ISO "2026-12-03"
    source: str                 # human name, e.g. "State Street (SPDR)"
    source_url: str
    holdings: List[Holding] = field(default_factory=list)
    stale: bool = False         # True: today's download failed; this is the last copy kept

    def to_dict(self) -> dict:
        """JSON-ready (for storage); stale isn't stored, it describes this particular answer."""
        data = asdict(self)
        data.pop("stale")
        return data

    @classmethod
    def from_dict(cls, data: dict, stale: bool = False) -> "HoldingsSnapshot":
        return cls(**{**data, "holdings": [Holding(**h) for h in data["holdings"]], "stale": stale})
