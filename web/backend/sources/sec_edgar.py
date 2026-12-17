"""
Figures companies file with the SEC, from the EDGAR XBRL API: the numbers in their own
10-K and 10-Q reports (today: earnings per share, for the P/E algorithm). Free, no key,
U.S. government data. https://www.sec.gov/os/accessing-edgar-data

    company_tickers.json   ticker -> CIK (the SEC's company number)
    frames                 one EPS figure for EVERY company for one period, e.g. CY2026Q2:
                           ~100 requests cover the whole market's last six years, whatever
                           the fund size
    companyconcept         every figure ONE company has filed for one concept (e.g. diluted
                           EPS): used only for companies the frames can't complete (the frames
                           keep one figure per period)

Everything downloaded is kept in storage (local disk now, S3 on AWS) for max_age seconds,
in a compact form, through core/storage.cached_download (one download at a time for the whole
site): if the SEC can't be reached, the last copy is used. Frames for periods that ended
OLD_FRAME_YEARS ago or more are kept for old_max_age instead (they almost never change). The
frames are merged into one EPS index (sec/eps-index.json, rebuilt once max_age old), so a run
reads one file, not a hundred; it and the ticker list are also remembered in this process for
MEMORY_SECONDS, so a run doesn't re-read megabytes from storage. Unlike fund holdings, that
copy isn't marked stale on the page: filings change once a quarter, so a copy from an earlier
day almost always holds the same figures (and a late filing shows up as "stale_earnings" in the
P/E results anyway). The SEC allows 10 requests a second and asks every client to identify
itself (CONTACT_USER_AGENT); both are respected here, over one pooled connection (sources/http.py).

Returns Facts (a figure for a period) only: what they mean, e.g. twelve-month EPS, and when a
company has enough of them, is up to the feature that asked (algorithms/input_service.py).
"""
from __future__ import annotations

import logging
import math
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple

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
PER_SECOND = 9                   # requests a second, for the whole site (core/budget.py): the SEC
                                 # allows 10, counted per user, not per machine
WORKERS = 4                      # requests in flight at once (still paced to PER_SECOND)
OLD_FRAME_YEARS = 2              # a frame whose period ended this long ago is kept for old_max_age
INDEX_BUILD_SECONDS = 120        # building the EPS index (~100 paced requests) takes up to this:
                                 # how long another server copy waits for it instead of building
MEMORY_SECONDS = 300             # the ticker list and the EPS index are remembered in this process

log = logging.getLogger(__name__)


class Fact(NamedTuple):
    """One figure a company filed, for the period start..end (e.g. EPS for a quarter)."""
    start: date
    end: date
    value: float
    filed: Optional[date] = None     # date of the filing it's from (company_concept only; the
                                     # frames don't say)


class SecIdentityMissing(Unavailable):
    """CONTACT_USER_AGENT isn't set, so the SEC would refuse the requests (HTTP 503)."""


def sec_ticker(symbol: str) -> str:
    """Alpaca's BRK.B -> the SEC's BRK-B."""
    return symbol.upper().replace(".", "-")


# ---------------------------------------------------------------- frames: period names
def frame_periods(today: date, quarters: int, years: int) -> List[str]:
    """The SEC frame names for a company's recent EPS: the last `quarters` finished calendar
    quarters (CY2026Q3, ...) and the last `years` years (CY2026, ...)."""
    q, y = (today.month - 1) // 3, today.year          # quarters finished so far this year
    out = []
    for _ in range(quarters):
        if q == 0:
            q, y = 4, y - 1
        out.append(f"CY{y}Q{q}")
        q -= 1
    return out + [f"CY{today.year - i}" for i in range(years)]


def period_end(period: str) -> date:
    """The last day of a frame's period: CY2026Q3 -> 2026-09-30, CY2025 -> 2025-12-31."""
    year, _, quarter = period[2:].partition("Q")
    month = 3 * int(quarter) if quarter else 12
    return date(int(year) + month // 12, month % 12 + 1, 1) - timedelta(days=1)


class SecEdgar:
    name = "U.S. SEC EDGAR"

    def __init__(self, user_agent: Callable[[], str] = lambda: get_settings().contact_user_agent):
        self._user_agent = user_agent
        self.session = http.session(pool_size=WORKERS)
        self._memory: Dict[str, Tuple[float, Any]] = {}     # storage key -> (read at, value)

    # ---------------------------------------------------------------- public
    def bulk_facts(self, symbols: Sequence[str], concepts: Sequence[str], today: date, max_age: float,
                   history_years: int, old_max_age: float) -> Dict[str, List[Fact]]:
        """Facts for many companies over the last history_years, from the day's EPS index (the
        SEC frames: every company, one period per request), concepts in preference order
        (callers keep the first figure per period)."""
        ciks = self._ciks(max_age)
        index = self._eps_index(concepts, today, max_age, history_years, old_max_age)
        return {symbol: [_fact(row) for row in index.get(str(ciks[sec_ticker(symbol)]), [])]
                for symbol in symbols if sec_ticker(symbol) in ciks}

    def company_concept(self, symbols: Sequence[str], concept: str, max_age: float) -> Dict[str, List[Fact]]:
        """Every figure each company has filed for one concept, with its filing date: one
        request per company (companies the SEC doesn't list are left out)."""
        ciks = self._ciks(max_age)
        found = {s: ciks[sec_ticker(s)] for s in symbols if sec_ticker(s) in ciks}
        with ThreadPoolExecutor(WORKERS) as pool:
            return dict(zip(found, pool.map(lambda symbol: self._concept(found[symbol], concept, max_age), found)))

    # ---------------------------------------------------------------- cached downloads
    def _remembered(self, key: str, max_age: float, download: Callable[[], Any], wait: float = 60) -> Any:
        """cached_download's value, remembered in this process for MEMORY_SECONDS: the
        whole-market files are needed by every P/E run, and reading and parsing megabytes from
        storage (S3) each time would cost more than the run. Per process on purpose: through
        the shared cache those megabytes would cross the network every time instead."""
        now = time.monotonic()
        read_at, value = self._memory.get(key, (-math.inf, None))
        if now - read_at < MEMORY_SECONDS:
            return value
        value = cached_download(key, max_age, download, wait).value
        self._memory[key] = (now, value)
        return value

    def _ciks(self, max_age: float) -> Dict[str, int]:
        def download():
            data = self._get(TICKERS_URL)
            return {row["ticker"].upper(): int(row["cik_str"]) for row in (data or {}).values()}
        return self._remembered("sec/company_tickers.json", max_age, download)

    def _eps_index(self, concepts: Sequence[str], today: date, max_age: float, history_years: int,
                   old_max_age: float) -> Dict[str, list]:
        """{cik: [[start, end, value]]}: every frame of the last history_years merged, concepts in
        preference order. Built once per max_age for the whole site (other copies wait for it)."""
        old = today - timedelta(days=OLD_FRAME_YEARS * 365)

        def build():
            periods = frame_periods(today, 4 * history_years + 1, history_years + 1)
            jobs = [(c, p) for c in concepts for p in periods]
            with ThreadPoolExecutor(WORKERS) as pool:
                frames = list(pool.map(
                    lambda job: self._frame(*job, old_max_age if period_end(job[1]) < old else max_age), jobs))
            index: Dict[str, list] = {}
            for frame in frames:
                for cik, rows in frame.items():
                    index.setdefault(cik, []).extend(rows)
            log.info("SEC EPS index built on %s: %d companies", today, len(index))
            return index
        return self._remembered("sec/eps-index.json", max_age, build, wait=INDEX_BUILD_SECONDS)

    def _frame(self, concept: str, period: str, max_age: float) -> Dict[str, list]:
        """{cik: [[start, end, value]]} for one concept and period ({} if the SEC has none yet)."""
        def download():
            data = self._get(FRAME_URL.format(concept=concept, period=period)) or {}
            out: Dict[str, list] = {}
            for row in data.get("data", []):
                if "start" in row:
                    out.setdefault(str(row["cik"]), []).append([row["start"], row["end"], row["val"]])
            return out
        return cached_download(f"sec/frames/{concept}/{period}.json", max_age, download).value

    def _concept(self, cik: int, concept: str, max_age: float) -> List[Fact]:
        """One company's figures for one concept: for each period the most recently filed one (a
        later filing may restate it). Stored as [[start, end, value, filed]]."""
        def download():
            data = self._get(CONCEPT_URL.format(cik=cik, concept=concept)) or {}
            latest: Dict[tuple, list] = {}
            for row in sorted(data.get("units", {}).get(UNIT, []), key=lambda r: r.get("filed", "")):
                if "start" in row:
                    latest[(row["start"], row["end"])] = [row["start"], row["end"], row["val"], row.get("filed")]
            return list(latest.values())
        kept = cached_download(f"sec/companies/{cik}/{concept}.json", max_age, download)
        return [_fact(row) for row in kept.value]

    # ---------------------------------------------------------------- HTTP
    def _get(self, url: str) -> Optional[dict]:
        """JSON from the SEC; None if it has nothing there (404: e.g. a period not reported yet)."""
        agent = self._user_agent()
        if not agent:
            raise SecIdentityMissing(
                "Earnings data comes from the SEC, which asks every app to identify itself. "
                'Set CONTACT_USER_AGENT="<app name> <your email>" in slaptop/.env (or the server\'s '
                "environment) and restart.")
        time.sleep(budget.reserve("sec", [("all", PER_SECOND)], 1.0))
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


def _fact(row: Sequence) -> Fact:
    start, end, value = row[:3]
    filed = row[3] if len(row) > 3 else None
    return Fact(date.fromisoformat(start), date.fromisoformat(end), float(value),
                date.fromisoformat(filed) if filed else None)
