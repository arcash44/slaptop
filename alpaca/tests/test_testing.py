"""data_stream_testing: the offline fake itself behaves like Alpaca where data_stream relies on it."""
from datetime import timedelta

import pytest

import data_stream as ds
from data_stream import config, symbols
from data_stream_testing import NEW_LISTINGS, FakeAlpaca, price_at, symbols_with_history


def test_prices_are_deterministic_and_positive():
    from datetime import datetime, timezone
    t = datetime(2025, 6, 2, 15, tzinfo=timezone.utc)
    assert price_at("AAPL", t) == price_at("AAPL", t) > 0
    assert price_at("AAPL", t) != price_at("MSFT", t)


def test_new_listings_have_short_history():
    assert len(ds.get_bars("IPO", "1Day", start="90d")) <= NEW_LISTINGS["IPO"]
    assert "IPO" not in symbols_with_history() and "DEAD" not in symbols_with_history()


def test_ascending_tick_limit_keeps_the_first_rows():
    df = ds.get_trades(["AAPL", "MSFT"], "5d", limit=2)
    assert df.groupby(level="symbol").size().tolist() == [2, 2]


def test_context_manager_installs_and_restores(fake_alpaca):
    saved_clients, saved_cache = dict(config._clients), symbols.CACHE_FILE
    with FakeAlpaca() as fake:
        assert config.stock_client() is fake.stock and symbols.CACHE_FILE != saved_cache
    assert symbols.CACHE_FILE == saved_cache and config._clients == {}
    config.use_clients(**saved_clients)                              # back to the session fake


def test_uninstall_without_install_is_harmless(fake_alpaca):
    saved = dict(config._clients)
    FakeAlpaca().uninstall()
    config.use_clients(**saved)
    assert config.stock_client() is fake_alpaca.stock


def test_trading_client_only_serves_assets():
    with pytest.raises(AssertionError):
        config.trading_client().get("/orders")
