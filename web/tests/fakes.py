"""Stand-ins for the outside sources in backend/sources/ (Alpaca's fake: data_stream_testing),
for a feature's config, and for a request to a page."""
import types
from datetime import date, timedelta

from backend.core.storage import cached_download
from backend.sources import Fact, Holding, HoldingsSnapshot, SourceError

# Fund -> [(ticker, name, weight%)]. Includes a cash line (no ticker) and a ticker
# that isn't in the symbol list, to exercise both "no page" cases.
HOLDINGS = {
    "SPY": [("AAPL", "Apple Inc.", 7.1), ("MSFT", "Microsoft Corp", 6.5), ("NVDA", "Nvidia Corp", 6.2),
            ("AMZN", "Amazon.Com Inc", 3.9), ("META", "Meta Platforms Inc", 2.6), ("GOOGL", "Alphabet Inc A", 2.1),
            ("GOOG", "Alphabet Inc C", 1.8), ("BRK.B", "Berkshire Hathaway B", 1.7), ("TSLA", "Tesla Inc", 1.6),
            ("JPM", "Jpmorgan Chase", 1.4), ("GS", "Goldman Sachs", 0.7), ("CAT", "Caterpillar", 0.6),
            ("ROST", "Ross Stores", 0.2), ("XOM", "Exxon Mobil", 0.9), ("IPO", "Brand New Listing", 0.05),
            ("ZZZZ", "Not Listed Co", 0.01), ("", "Us Dollar", 0.1), ("ESZ6", "S&P500 Emini Fut Dec26", 0.3)],
    "DIA": [("GS", "Goldman Sachs", 9.8), ("CAT", "Caterpillar", 6.9), ("MSFT", "Microsoft Corp", 5.4),
            ("AAPL", "Apple Inc.", 3.8), ("JPM", "Jpmorgan Chase", 3.0)],
    "XLK": [("NVDA", "Nvidia Corp", 14.0), ("AAPL", "Apple Inc.", 13.0), ("MSFT", "Microsoft Corp", 12.0)],
}
# GICS sectors as the issuer gives them; IPO has none (shown as OTHER_SECTOR).
SECTORS = {"AAPL": "Information Technology", "MSFT": "Information Technology", "NVDA": "Information Technology",
           "AMZN": "Consumer Discretionary", "TSLA": "Consumer Discretionary", "ROST": "Consumer Discretionary",
           "META": "Communication Services", "GOOGL": "Communication Services", "GOOG": "Communication Services",
           "BRK.B": "Financials", "JPM": "Financials", "GS": "Financials", "CAT": "Industrials", "XOM": "Energy"}


class FakeHoldingsSource:
    """Behaves like sources/ssga.py: downloads go through storage (cached_download)."""
    name = "Fake Issuer"

    def __init__(self):
        self.calls = 0
        self.failing = set()          # funds whose download fails (the stored copy, if any, is used)

    def fetch(self, fund_symbol: str, max_age: float) -> HoldingsSnapshot:
        got = cached_download(f"funds/v2/{fund_symbol.upper()}.json", max_age,
                              lambda: self.download(fund_symbol).to_dict())
        return HoldingsSnapshot.from_dict(got.value, stale=got.stale)

    def download(self, fund_symbol: str) -> HoldingsSnapshot:
        self.calls += 1
        if fund_symbol not in HOLDINGS or fund_symbol in self.failing:
            raise SourceError(f"Fake issuer has no file for {fund_symbol}")
        return HoldingsSnapshot(
            fund_symbol=fund_symbol, as_of="2026-12-03", source=self.name,
            source_url=f"https://issuer.example/{fund_symbol}.xlsx",
            holdings=[Holding(sym, name, w, SECTORS.get(sym)) for sym, name, w in HOLDINGS[fund_symbol]])


# ---------------------------------------------------------------- SEC earnings
def _days_ago(n: int) -> date:
    return date.today() - timedelta(days=n)


def year(end_days_ago: int, eps: float) -> Fact:
    """A fiscal year ending end_days_ago days before today."""
    end = _days_ago(end_days_ago)
    return Fact(end - timedelta(days=364), end, eps)


def stretch(end_days_ago: int, days: int, eps: float) -> Fact:
    """A quarter (days=91) or year-to-date (days=182, 273) ending end_days_ago days before today."""
    end = _days_ago(end_days_ago)
    return Fact(end - timedelta(days=days), end, eps)


def earnings_facts():
    """{symbol: [Fact]} covering every way ttm_eps() works and every reason P/E leaves a stock
    out. Built relative to today, like the fake market's prices. Only AAPL has filed long enough
    for a P/E history of its own; the others are rated as young companies."""
    return {
        "AAPL": [year(40, 6.0), year(405, 5.0), year(770, 5.0), year(1135, 4.5)],  # annual
        "MSFT": [year(222, 10.0), stretch(40, 181, 6.0), stretch(405, 181, 5.0)],  # ytd: 11.0
        "NVDA": [stretch(40, 91, 1.0), stretch(131, 91, 1.0), stretch(222, 91, 1.0),
                 year(313, 3.6), stretch(404, 91, 0.9), stretch(495, 91, 0.9),
                 stretch(586, 91, 0.9)],                                           # quarters, Q4 = 0.9
        "AMZN": [year(40, 4.0)], "META": [year(40, 20.0)], "GOOGL": [year(40, 8.0)],
        "GOOG": [year(40, 8.0)], "JPM": [year(40, 18.0)], "CAT": [year(40, 21.0)],
        "ROST": [year(40, 6.0)],
        "TSLA": [year(40, -1.5)],                                                  # losing money
        "XOM": [year(420, 8.0)],                                                   # stale
        # BRK.B, IPO, ZZZZ: nothing filed (no_earnings)
    }


# Companies the bulk source misses but the per-company lookup finds (like the SEC frames' gaps).
COMPANY_ONLY = {"GS": [year(40, 40.0)]}


class FakeSecEdgar:
    name = "Fake SEC"

    def __init__(self):
        self.bulk_calls = []
        self.company_calls = []

    def bulk_facts(self, symbols, concepts, today, max_age, history_years, old_max_age):
        self.bulk_calls.append(list(symbols))
        facts = earnings_facts()
        return {s: facts[s] for s in symbols if s in facts}

    def company_facts(self, symbols, concepts, max_age, wanted):
        """Like the SEC's: each company's figures, offered to wanted() one at a time (a stand-in for
        one concept at a time), stopping once it says they're enough."""
        self.company_calls.append(list(symbols))
        facts = {**earnings_facts(), **COMPANY_ONLY}
        out = {}
        for s in symbols:
            if s in facts:
                out[s] = []
                for f in facts[s]:
                    out[s].append(f)
                    if wanted(s, out[s]):
                        break
        return out


def site_settings(algo_key: str, cls, **changes):
    """An algorithm's Settings or Report as the site runs it (config.py), with some changed."""
    from backend.features.algorithms.algorithms import ALGORITHMS
    from backend.features.algorithms.catalog_service import catalog
    return catalog.settings(ALGORITHMS[algo_key], cls, **changes)


def copy_config(module, **changes) -> types.SimpleNamespace:
    """A feature's settings (its config.py) with some changed, for a service built in a test."""
    values = {name: getattr(module, name) for name in dir(module) if name.isupper()}
    return types.SimpleNamespace(**{**values, **changes})


def page_request(app, path: str, query: str = ""):
    """A GET request for `path` in `app`, for calling a service's page method directly."""
    from starlette.requests import Request
    return Request({"type": "http", "app": app, "method": "GET", "scheme": "http", "path": path,
                    "root_path": "", "query_string": query.encode(), "headers": [],
                    "server": ("testserver", 80)})
