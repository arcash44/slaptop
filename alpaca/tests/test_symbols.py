"""data_stream.symbols: normalizing, the cached asset list, and the search ranking rules."""
import json
import os
import time

import pytest

import data_stream as ds
from data_stream import symbols


@pytest.mark.parametrize("query,expected", [
    ("AAPL", "AAPL"), ("$aapl", "AAPL"), ("brk b", "BRK.B"), ("brk-b", "BRK.B"),   # ticker
    ("google", "GOOGL"),                                                           # alias
    ("apple", "AAPL"),                                                             # name (not the warrant)
    ("berkshire", "BRK.B"),                                                        # name starts with
    ("hathaway berk", "BRK.B"),                                                    # all words
    ("morgan", "JPM"),                                                             # name contains
    ("nvidea", "NVDA"), ("microsft", "MSFT"),                                      # typos
])
def test_resolve(query, expected):
    assert ds.resolve_symbol(query) == expected


def test_search_ranking_details():
    goo = ds.search_symbols("goo", limit=2)
    assert [m["symbol"] for m in goo] == ["GOOG", "GOOGL"] and goo[0]["match"] == "ticker starts with"
    assert ds.search_symbols("  ") == [] and ds.resolve_symbol("qqqqzzzzxxxx") is None
    apple = {m["symbol"]: m for m in ds.search_symbols("apple", limit=10)}
    assert apple["AAPL"]["score"] > apple["APLEW"]["score"]        # warrants rank lower
    assert apple["AAPL"]["score"] > apple["APPLX"]["score"]        # OTC ranks lower
    assert ds.search_symbols("a.b.c d")[0]["match"] != "ticker"    # punctuation + spaces: not a ticker


def test_fund_search_and_where():
    funds = ds.search_funds("qqq", limit=5)
    assert [f["symbol"] for f in funds][:2] == ["QQQ", "TQQQ"]     # plain fund above leveraged one
    assert all(ds.is_fund(ds.get_company(f["symbol"])) for f in funds)
    only_nyse = ds.search_symbols("c", where=lambda a: a["exchange"] == "NYSE")
    assert all(m["exchange"] == "NYSE" for m in only_nyse)


def test_helpers():
    assert symbols.normalize_name("Amazon.com, Inc.") == "amazon"
    assert symbols.normalize_name("The Company") == "the company"   # all noise: keep the words
    assert symbols.display_name("Apple Inc. Common Stock") == "Apple Inc."
    assert symbols.display_name("") == ""
    assert ds.is_fund("SPDR S&P 500 ETF Trust") and not ds.is_fund(None)
    assert symbols.is_leveraged({"name": "ProShares UltraPro QQQ"}) and not symbols.is_leveraged(None)
    assert ds.is_valid_symbol("brk.b") and not ds.is_valid_symbol("NOPE")
    company = ds.get_company("aapl")
    assert company["display_name"] == "Apple Inc." and not any(k.startswith("_") for k in company)
    assert ds.get_company("NOPE") is None


def test_asset_list_is_cached_on_disk(fake_alpaca, monkeypatch):
    symbols.load_assets(refresh=True)
    assert symbols.CACHE_FILE.exists()
    calls = []
    monkeypatch.setattr(fake_alpaca.trading, "get", lambda *a: calls.append(a) or [])
    symbols._assets = None
    assert len(symbols.load_assets()) > 10 and calls == []          # read from the file
    old = time.time() - symbols.CACHE_MAX_AGE_SECONDS - 10
    os.utime(symbols.CACHE_FILE, (old, old))
    symbols._assets = None
    assert symbols.load_assets() == [] and len(calls) == 1          # stale file: downloaded again
    monkeypatch.undo()
    symbols.load_assets(refresh=True)


def test_missing_alias_file(monkeypatch, tmp_path):
    monkeypatch.setattr(symbols, "ALIASES_FILE", tmp_path / "none.json")
    symbols.load_assets(refresh=True)
    assert symbols._aliases == {}
    monkeypatch.undo()
    symbols.load_assets(refresh=True)
    assert symbols._aliases["google"] == "GOOGL"


def test_fuzzy_skips_empty_and_distant_names():
    asset = {"symbol": "X", "_norm": "", "_secondary": False}
    assert symbols._fuzzy(asset, "", "something") == (0, "")
    long = {"symbol": "ABCD", "_norm": "alpha beta gamma delta epsilon", "_secondary": False}
    assert symbols._fuzzy(long, "", "alpha") == (int(60), "fuzzy")


def test_a_day_old_list_is_refreshed_in_the_background(fake_alpaca, monkeypatch):
    """A long-running server keeps answering from the old list while a new one downloads."""
    symbols.load_assets(refresh=True)
    assert symbols.is_loaded()
    old_list = symbols._assets
    monkeypatch.setattr(symbols, "_loaded_at", time.time() - symbols.CACHE_MAX_AGE_SECONDS - 1)
    assert symbols.load_assets() is old_list                         # answered at once, from the old list
    symbols._refresh_thread.join(5)
    assert symbols._assets is not old_list and time.time() - symbols._loaded_at < 60
    first = symbols._refresh_thread
    monkeypatch.setattr(symbols, "_loaded_at", 0.0)
    symbols.load_assets()
    symbols.load_assets()                                            # one refresh at a time
    assert symbols._refresh_thread is not first
    symbols._refresh_thread.join(5)


def test_a_failed_refresh_keeps_the_old_list(fake_alpaca, monkeypatch, caplog):
    symbols.load_assets(refresh=True)
    old_list = symbols._assets
    monkeypatch.setattr(fake_alpaca.trading, "get", lambda *a: (_ for _ in ()).throw(ConnectionError("down")))
    symbols._refresh()
    assert symbols._assets is old_list and "keeping the old list" in caplog.text
    age = time.time() - symbols._loaded_at                            # tried again in a few minutes
    assert symbols.CACHE_MAX_AGE_SECONDS - symbols.RETRY_AFTER_FAILURE_SECONDS - 5 < age < symbols.CACHE_MAX_AGE_SECONDS


def test_fund_flags_are_worked_out_once():
    asset = next(a for a in symbols.load_assets() if a["symbol"] == "SPY")
    assert asset["_fund"] is True and symbols.is_fund(asset) and not symbols.is_leveraged(asset)
    assert symbols.is_leveraged({"name": "ProShares UltraPro QQQ"})            # a plain dict: by name
    assert symbols.is_leveraged("Direxion Daily 3x Bull") and not symbols.is_leveraged(None)
