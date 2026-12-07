"""
Figures companies file with the SEC, from the EDGAR XBRL API: the numbers in their own
10-K and 10-Q reports (today: earnings per share, for the P/E algorithm). Free, no key,
U.S. government data. https://www.sec.gov/os/accessing-edgar-data

    company_tickers.json   ticker -> CIK (the SEC's company number)
    frames                 one EPS figure for EVERY company for one period, e.g. CY2026Q2:
                           ~30 requests cover the whole market, whatever the fund size
    companyconcept         every EPS figure ONE company has filed: used only for companies
                           the frames can't complete (the frames keep one figure per period)

Everything downloaded is kept in storage (local disk now, S3 on AWS) for max_age seconds,
in a compact form, through core/storage.cached_download: if the SEC can't be reached, the last
copy is used. The SEC allows 10 requests a second and asks every client to identify itself
(SEC_USER_AGENT); both are respected here, over one pooled connection (sources/http.py).

Returns Facts (a figure for a period) only: what they mean, e.g. twelve-month EPS, is up to
the feature that asked (algorithms/earnings.py).
"""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Callable, Dict, List, NamedTuple, Optional, Sequence

import requests

from ..core import budget
from ..core.errors import Unavailable
from ..core.storage import cached_download
from ..settings import get_settings
from . import http
from .base import SourceError

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
FRAME_URL = "https://data.sec.gov/api/xbrl/frames/us-gaap/{concept}/USD-per-shares/{period}.json"
CONCEPT_URL = "https://data.sec.gov/api/xbrl/companyconcept/CIK{cik:010d}/us-gaap/{concept}.json"
UNIT = "USD/shares"
MIN_INTERVAL = 0.11              # seconds between requests: the SEC allows 10 a second
SHARED_PER_SECOND = 9            # the same limit shared by every server copy (core/budget.py)
WORKERS = 4                      # requests in flight at once (still paced by MIN_INTERVAL)


class Fact(NamedTuple):
    """One figure a company filed, for the period start..end (e.g. EPS for a quarter)."""
    start: date
    end: date
    value: float
    filed: Optional[date] = None     # date of the filing it's from (company_facts only; the
                                     # frames don't say)


class SecIdentityMissing(Unavailable):
    """SEC_USER_AGENT isn't set, so the SEC would refuse the requests (HTTP 503)."""


def sec_ticker(symbol: str) -> str:
    """Alpaca's BRK.B -> the SEC's BRK-B."""
    return symbol.upper().replace(".", "-")


def frame_periods(today: date, quarters: int = 9, years: int = 3) -> List[str]:
    """The SEC frame names that can hold a company's last two years of EPS: the last
    `quarters` finished calendar quarters (CY2026Q3, ...) and the last `years` years (CY2026, ...)."""
    q, y = (today.month - 1) // 3, today.year          # quarters finished so far this year
    out = []
    for _ in range(quarters):
        if q == 0:
            q, y = 4, y - 1
        out.append(f"CY{y}Q{q}")
        q -= 1
    return out + [f"CY{today.year - i}" for i in range(years)]


class SecEdgar:
    name = "U.S. SEC EDGAR"

    def __init__(self, user_agent: Callable[[], str] = lambda: get_settings().sec_user_agent):
        self._user_agent = user_agent
        self._lock = threading.Lock()
        self._next_slot = 0.0
        self.session = http.session(pool_size=WORKERS)

    # ---------------------------------------------------------------- public
    def bulk_facts(self, symbols: Sequence[str], concepts: Sequence[str], today: date,
                   max_age: float) -> Dict[str, List[Fact]]:
        """Facts for many companies from the SEC frames (every company, one period per request)."""
        ciks = self._ciks(max_age)
        jobs = [(c, p) for c in concepts for p in frame_periods(today)]
        with ThreadPoolExecutor(WORKERS) as pool:
            frames = list(pool.map(lambda job: self._frame(*job, max_age), jobs))
        out: Dict[str, List[Fact]] = {}
        for symbol in symbols:
            cik = ciks.get(sec_ticker(symbol))
            if cik is not None:
                # concepts in priority order (callers keep the first figure per period)
                out[symbol] = [_fact(f) for frame in frames for f in frame.get(str(cik), [])]
        return out

    def company_facts(self, symbols: Sequence[str], concepts: Sequence[str],
                      max_age: float) -> Dict[str, List[Fact]]:
        """Every figure each company has filed, with its filing date (one request per company
        and concept)."""
        ciks = self._ciks(max_age)
        wanted = {s: ciks[sec_ticker(s)] for s in symbols if sec_ticker(s) in ciks}
        with ThreadPoolExecutor(WORKERS) as pool:
            facts = list(pool.map(lambda cik: self._company(cik, concepts, max_age), wanted.values()))
        return {s: [_fact(f) for f in fs] for s, fs in zip(wanted, facts)}

    # ---------------------------------------------------------------- cached downloads
    def _ciks(self, max_age: float) -> Dict[str, int]:
        def download():
            data = self._get(TICKERS_URL)
            return {row["ticker"].upper(): int(row["cik_str"]) for row in (data or {}).values()}
        return self._cached("sec/company_tickers.json", max_age, download)

    def _frame(self, concept: str, period: str, max_age: float) -> Dict[str, list]:
        """{cik: [[start, end, value]]} for one concept and period ({} if the SEC has none yet)."""
        def download():
            data = self._get(FRAME_URL.format(concept=concept, period=period)) or {}
            out: Dict[str, list] = {}
            for row in data.get("data", []):
                if "start" in row:
                    out.setdefault(str(row["cik"]), []).append([row["start"], row["end"], row["val"]])
            return out
        return self._cached(f"sec/frames/{concept}/{period}.json", max_age, download)

    def _company(self, cik: int, concepts: Sequence[str], max_age: float) -> list:
        """[[start, end, value, filed]] for one company: concepts in priority order, and for each
        period the most recently filed figure (a later filing may restate it)."""
        def download():
            out = []
            for concept in concepts:
                data = self._get(CONCEPT_URL.format(cik=cik, concept=concept)) or {}
                latest: Dict[tuple, list] = {}
                for row in sorted(data.get("units", {}).get(UNIT, []), key=lambda r: r.get("filed", "")):
                    if "start" in row:
                        latest[(row["start"], row["end"])] = [row["start"], row["end"], row["val"],
                                                              row.get("filed")]
                out += latest.values()
            return out
        return self._cached(f"sec/companies/v2/{cik}.json", max_age, download)

    def _cached(self, key: str, max_age: float, download: Callable[[], object]):
        return cached_download(key, max_age, download).value

    # ---------------------------------------------------------------- HTTP
    def _get(self, url: str) -> Optional[dict]:
        """JSON from the SEC; None if it has nothing there (404: e.g. a period not reported yet)."""
        agent = self._user_agent()
        if not agent:
            raise SecIdentityMissing(
                "Earnings data comes from the SEC, which asks every app to identify itself. "
                'Set SEC_USER_AGENT="<app name> <your email>" in slaptop/.env (or the server\'s '
                "environment) and restart.")
        self._pace()
        try:
            resp = self.session.get(url, headers={"User-Agent": agent})
        except requests.RequestException as e:
            raise SourceError(f"Couldn't reach the SEC: {e}") from e
        if resp.status_code == 404:
            return None
        if resp.status_code != 200:
            raise SourceError(f"The SEC refused a request (HTTP {resp.status_code}).")
        try:
            return resp.json()
        except ValueError as e:
            raise SourceError("The SEC sent data that wasn't JSON.") from e

    def _pace(self) -> None:
        """Stay under the SEC's 10 requests a second. With a shared cache the limit is counted
        across every server copy (the SEC counts per user, not per machine); otherwise keep at
        least MIN_INTERVAL between this process's requests: each request takes the next free
        slot, then waits for it without holding the lock."""
        wait = budget.reserve("sec", [("all", SHARED_PER_SECOND)], 1.0)
        if wait is not None:
            if wait > 0:
                time.sleep(wait)
            return
        with self._lock:
            now = time.monotonic()
            slot = max(now, self._next_slot)
            self._next_slot = slot + MIN_INTERVAL
        if slot > now:
            time.sleep(slot - now)


def _fact(row: Sequence) -> Fact:
    start, end, value = row[:3]
    filed = row[3] if len(row) > 3 else None
    return Fact(date.fromisoformat(start), date.fromisoformat(end), float(value),
                date.fromisoformat(filed) if filed else None)
