"""
Figures companies file with the SEC, from the EDGAR XBRL API: the numbers in their own
10-K and 10-Q reports (today: earnings per share, for the P/E algorithm). Free, no key,
U.S. government data. https://www.sec.gov/os/accessing-edgar-data

    company_tickers.json   ticker -> CIK (the SEC's company number)
    frames                 one EPS figure for EVERY company for one period, e.g. CY2026Q2:
                           ~100 requests cover the whole market's last six years, whatever
                           the fund size
    companyconcept         every EPS figure ONE company has filed: used only for companies
                           the frames can't complete (the frames keep one figure per period)

Everything downloaded is kept in storage (local disk now, S3 on AWS) for max_age seconds,
in a compact form, through core/storage.cached_download: if the SEC can't be reached, the last
copy is used. Frames for periods that ended OLD_FRAME_YEARS ago or more are kept for
old_max_age instead (they almost never change). The frames are merged once a day into one
EPS index (sec/eps-index/<day>.json), so a run reads one file, not a hundred. Unlike fund holdings, that copy isn't marked stale on the page: filings change
once a quarter, so a copy from an earlier day almost always holds the same figures (and a
late filing shows up as "stale_earnings" in the P/E results anyway). The SEC allows 10 requests
a second and asks every client to identify itself (SEC_USER_AGENT); both are respected here,
over one pooled connection (sources/http.py).

Returns Facts (a figure for a period) only: what they mean, e.g. twelve-month EPS, is up to
the feature that asked (algorithms/earnings.py).
"""
from __future__ import annotations

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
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
PER_SECOND = 9                   # requests a second, for the whole site (core/budget.py): the SEC
                                 # allows 10, counted per user, not per machine
WORKERS = 4                      # requests in flight at once (still paced to PER_SECOND)
OLD_FRAME_YEARS = 2              # a frame whose period ended this long ago is kept for old_max_age

log = logging.getLogger(__name__)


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

    def __init__(self, user_agent: Callable[[], str] = lambda: get_settings().sec_user_agent):
        self._user_agent = user_agent
        self.session = http.session(pool_size=WORKERS)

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

    def company_facts(self, symbols: Sequence[str], concepts: Sequence[str], max_age: float,
                      wanted: Callable[[str, List[Fact]], bool]) -> Dict[str, List[Fact]]:
        """Every figure each company has filed, with its filing date: one request per concept,
        in preference order, stopping once wanted(symbol, facts so far) is true."""
        ciks = self._ciks(max_age)
        found = {s: ciks[sec_ticker(s)] for s in symbols if sec_ticker(s) in ciks}

        def lookup(symbol: str) -> List[Fact]:
            return self._company(found[symbol], concepts, max_age, lambda facts: wanted(symbol, facts))
        with ThreadPoolExecutor(WORKERS) as pool:
            return dict(zip(found, pool.map(lookup, found)))

    # ---------------------------------------------------------------- cached downloads
    def _ciks(self, max_age: float) -> Dict[str, int]:
        def download():
            data = self._get(TICKERS_URL)
            return {row["ticker"].upper(): int(row["cik_str"]) for row in (data or {}).values()}
        return cached_download("sec/company_tickers.json", max_age, download).value

    def _eps_index(self, concepts: Sequence[str], today: date, max_age: float, history_years: int,
                   old_max_age: float) -> Dict[str, list]:
        """{cik: [[start, end, value]]}: every frame of the last history_years merged, concepts in
        preference order. Built once a day for the whole site (cached_download's lock)."""
        old = today - timedelta(days=OLD_FRAME_YEARS * 365)

        def build():
            jobs = [(c, p) for c in concepts for p in frame_periods(today, 4 * history_years + 1, history_years + 1)]
            with ThreadPoolExecutor(WORKERS) as pool:
                frames = list(pool.map(
                    lambda job: self._frame(*job, old_max_age if period_end(job[1]) < old else max_age), jobs))
            index: Dict[str, list] = {}
            for frame in frames:
                for cik, rows in frame.items():
                    index.setdefault(cik, []).extend(rows)
            log.info("SEC EPS index for %s: %d companies, %d KB", today, len(index),
                     len(json.dumps(index)) // 1024)
            return index
        return cached_download(f"sec/eps-index/{today.isoformat()}.json", max_age, build).value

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

    def _company(self, cik: int, concepts: Sequence[str], max_age: float,
                 enough: Callable[[List[Fact]], bool]) -> List[Fact]:
        """One company's facts: concepts in preference order until enough(facts so far), and for
        each period the most recently filed figure (a later filing may restate it). Stored as
        [[start, end, value, filed]]."""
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
                if enough([_fact(row) for row in out]):
                    break
            return out
        return [_fact(row) for row in cached_download(f"sec/companies/v3/{cik}.json", max_age, download).value]

    # ---------------------------------------------------------------- HTTP
    def _get(self, url: str) -> Optional[dict]:
        """JSON from the SEC; None if it has nothing there (404: e.g. a period not reported yet)."""
        agent = self._user_agent()
        if not agent:
            raise SecIdentityMissing(
                "Earnings data comes from the SEC, which asks every app to identify itself. "
                'Set SEC_USER_AGENT="<app name> <your email>" in slaptop/.env (or the server\'s '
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
