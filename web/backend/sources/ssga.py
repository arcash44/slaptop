"""
State Street (SPDR) fund holdings: the official daily spreadsheet, public on ssga.com.
Works for any SPDR ETF (SPY, XLK, DIA, ...). A holdings source (see holdings.py).

Requests say who we are (CONTACT_USER_AGENT, the same identity the SEC gets), so State Street
can reach us before blocking us.
"""
from __future__ import annotations

import io
from datetime import datetime
from typing import Callable

import pandas as pd
import requests

from ..core import config as site
from ..core.storage import cached_download
from ..settings import get_settings
from . import http
from .base import SourceError
from .holdings import Holding, HoldingsSnapshot

URL = "https://www.ssga.com/library-content/products/fund-data/etfs/us/holdings-daily-us-en-{ticker}.xlsx"
# Sent when CONTACT_USER_AGENT isn't set: State Street doesn't require a contact, so holdings must
# keep working without one.
GENERIC_USER_AGENT = f"{site.APP_NAME}/0.1 (fund holdings viewer)"


class Ssga:
    name = "State Street (SPDR)"

    def __init__(self, user_agent: Callable[[], str] = lambda: get_settings().contact_user_agent):
        self._user_agent = user_agent
        self.session = http.session()

    def fetch(self, fund_symbol: str, max_age: float) -> HoldingsSnapshot:
        """The fund's holdings: kept in storage for max_age seconds (holdings.py)."""
        got = cached_download(f"funds/v2/{fund_symbol.upper()}.json", max_age,
                              lambda: self.download(fund_symbol).to_dict())
        return HoldingsSnapshot.from_dict(got.value, stale=got.stale)

    def download(self, fund_symbol: str) -> HoldingsSnapshot:
        url = URL.format(ticker=fund_symbol.lower())
        try:
            resp = self.session.get(url, headers={"User-Agent": self._user_agent() or GENERIC_USER_AGENT})
            resp.raise_for_status()
        except requests.RequestException as e:
            raise SourceError(f"Couldn't download {fund_symbol} holdings from State Street: {e}") from e
        return self.parse(resp.content, fund_symbol, url)

    def parse(self, content: bytes, fund_symbol: str, url: str = "") -> HoldingsSnapshot:
        """Parse the spreadsheet: a few info rows, a header row starting with 'Name', then holdings."""
        try:
            raw = pd.read_excel(io.BytesIO(content), header=None)
        except Exception as e:
            raise SourceError(f"State Street file for {fund_symbol} wasn't a readable spreadsheet") from e

        as_of = None
        header_row = None
        for i, row in raw.iterrows():
            first = str(row[0]).strip()
            if first.lower().startswith("holdings:"):
                text = str(row[1]).replace("As of", "").strip()
                try:
                    as_of = datetime.strptime(text, "%d-%b-%Y").date().isoformat()
                except ValueError:
                    as_of = text or None
            if first == "Name" and "Weight" in row.values:
                header_row = i
                break
        if header_row is None:
            raise SourceError("State Street file format changed: no 'Name ... Weight' header row")

        table = raw.iloc[header_row + 1:].copy()
        table.columns = [str(c).strip() for c in raw.iloc[header_row]]
        table = table[pd.to_numeric(table["Weight"], errors="coerce").notna()]

        holdings = []
        for _, r in table.iterrows():
            ticker = str(r.get("Ticker", "")).strip()
            holdings.append(Holding(
                symbol="" if ticker in ("", "-", "nan") else ticker,
                name=str(r.get("Name", "")).strip().title(),
                weight=float(r["Weight"]),
                sector=None if str(r.get("Sector", "-")).strip() in ("-", "nan") else str(r["Sector"]).strip(),
            ))
        return HoldingsSnapshot(fund_symbol=fund_symbol.upper(), as_of=as_of, source=self.name,
                                source_url=url, holdings=holdings)
