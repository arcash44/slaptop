"""State Street holdings source (backend/sources/ssga.py): spreadsheet parsing and download, no network."""
import io

import pytest
import requests

from backend.core import config as site
from backend.sources import SourceError
from backend.sources.ssga import URL, Ssga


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


def test_ssga_parse_the_current_format_without_sectors():
    """State Street's files today: a Sector column holding "-" on every row (all but MDY's). That
    really is no sector (the funds feature looks it up elsewhere), not a parsing problem."""
    rows = GOOD[:3] + [HEADER, ["APPLE INC", "AAPL", "x", "x", 8.04, "-", 175806786, "USD"],
                       ["MICROSOFT CORP", "MSFT", "x", "x", 6.5, "-", 90000000, "USD"]]
    snap = Ssga().parse(_ssga_xlsx(rows), "SPY")
    assert [h.symbol for h in snap.holdings] == ["AAPL", "MSFT"]
    assert all(h.sector is None for h in snap.holdings)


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
    assert seen[0] == URL.format(ticker="dia") and len(snap.holdings) == 3 and not snap.stale
    assert source.fetch("dia", max_age=3600).holdings == snap.holdings and len(seen) == 1   # kept in storage
    assert storage().read_text("funds/v2/DIA.json") and storage().read_text("funds/DIA.json") is None

    def down(url, **kw):
        raise requests.ConnectionError("no route")
    monkeypatch.setattr(source.session, "get", down)
    stale = source.fetch("DIA", max_age=0)                    # too old, download fails: last copy
    assert stale.stale and stale.holdings == snap.holdings
    with pytest.raises(SourceError, match="Couldn't download XLK"):
        source.fetch("XLK", max_age=3600)                     # nothing kept: the error


def test_the_holdings_address_is_state_streets_current_one():
    """The old /us/en/intermediary/ address answers 301 to this one (checked 2026-12-15)."""
    assert URL.format(ticker="spy") == ("https://www.ssga.com/library-content/products/fund-data/etfs/"
                                        "us/holdings-daily-us-en-spy.xlsx")


@pytest.mark.parametrize("contact,sent", [
    ("slaptop owner@example.com", "slaptop owner@example.com"),   # who we are, when it's set
    ("", f"{site.APP_NAME}/0.1 (fund holdings viewer)"),          # not required: holdings still work
])
def test_state_street_is_told_who_we_are(monkeypatch, contact, sent):
    source = Ssga(user_agent=lambda: contact)
    headers = []
    monkeypatch.setattr(source.session, "get", lambda url, **kw: headers.append(kw["headers"]) or _Resp())
    source.download("DIA")
    assert headers == [{"User-Agent": sent}]


def test_the_default_identity_comes_from_settings(monkeypatch):
    from backend.sources import ssga
    monkeypatch.setattr(ssga, "get_settings", lambda: type("S", (), {"contact_user_agent": "app me@x.org"})())
    assert Ssga()._user_agent() == "app me@x.org"
