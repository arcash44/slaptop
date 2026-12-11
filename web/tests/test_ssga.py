"""State Street holdings source (backend/sources/ssga.py): spreadsheet parsing and download, no network."""
import io

import pytest
import requests

from backend.sources import SourceError
from backend.sources.ssga import Ssga


def _ssga_xlsx(rows):
    from openpyxl import Workbook
    wb = Workbook()
    for r in rows:
        wb.active.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


HEADER = ["Name", "Ticker", "Identifier", "SEDOL", "Weight", "Sector", "Shares Held", "Local Currency"]
GOOD = [["Fund Name:", "SPDR Dow Jones Industrial Average ETF Trust"],
        ["Holdings:", "As of 03-Dec-2026"], [],
        HEADER,
        ["GOLDMAN SACHS GROUP INC", "GS", "x", "x", 9.77, "Financials", 5000, "USD"],
        ["CATERPILLAR INC", "CAT", "x", "x", 6.91, "Industrials", None, "USD"],
        ["US DOLLAR", "-", "x", "x", 0.12, "-", 100, "USD"],
        [], ["Past performance is not a guarantee of future results."]]


def test_ssga_parse():
    snap = Ssga().parse(_ssga_xlsx(GOOD), "dia", "https://x")
    assert snap.fund_symbol == "DIA" and snap.as_of == "2026-12-03" and snap.source_url == "https://x"
    gs, cat, cash = snap.holdings
    assert (gs.symbol, gs.name, gs.weight, gs.sector) == ("GS", "Goldman Sachs Group Inc", 9.77, "Financials")
    assert cat.sector == "Industrials" and cash.symbol == "" and cash.sector is None
    assert not hasattr(gs, "shares")                                    # read by nothing: not kept


def test_ssga_parse_problems():
    odd_date = [GOOD[0], ["Holdings:", "As of sometime"]] + GOOD[2:]
    assert Ssga().parse(_ssga_xlsx(odd_date), "DIA").as_of == "sometime"
    with pytest.raises(SourceError, match="format changed"):
        Ssga().parse(_ssga_xlsx([["Name", "Something else"]]), "DIA")
    with pytest.raises(SourceError, match="readable spreadsheet"):
        Ssga().parse(b"not a spreadsheet", "DIA")


class _Resp:
    content = _ssga_xlsx(GOOD)

    def raise_for_status(self):
        pass


def test_ssga_download_and_storage(monkeypatch):
    from backend.core.storage import storage
    source = Ssga()
    seen = []
    monkeypatch.setattr(source.session, "get", lambda url, **kw: seen.append(url) or _Resp())
    snap = source.fetch("DIA", max_age=3600)
    assert seen[0].endswith("holdings-daily-us-en-dia.xlsx") and len(snap.holdings) == 3
    assert "slaptop" in source.session.headers["User-Agent"] and not snap.stale
    assert source.fetch("dia", max_age=3600).holdings == snap.holdings and len(seen) == 1   # kept in storage
    assert storage().read_text("funds/v2/DIA.json") and storage().read_text("funds/DIA.json") is None

    def down(url, **kw):
        raise requests.ConnectionError("no route")
    monkeypatch.setattr(source.session, "get", down)
    stale = source.fetch("DIA", max_age=0)                    # too old, download fails: last copy
    assert stale.stale and stale.holdings == snap.holdings
    with pytest.raises(SourceError, match="Couldn't download XLK"):
        source.fetch("XLK", max_age=3600)                     # nothing kept: the error
