"""data_stream.config: keys, real client factories (built lazily, rate limited), and use_clients()."""
import pytest

from data_stream import config


@pytest.fixture
def real_clients(monkeypatch):
    """Clear the fakes so the real factories run (they only build objects; nothing connects)."""
    saved = dict(config._clients)
    config.use_clients()
    monkeypatch.setenv("APCA_API_KEY_ID", "test-key")
    monkeypatch.setenv("APCA_API_SECRET_KEY", "test-secret")
    yield
    config.use_clients()
    config.use_clients(**saved)


def test_missing_keys_explain_where_to_put_them(monkeypatch):
    monkeypatch.delenv("APCA_API_KEY_ID", raising=False)
    monkeypatch.delenv("APCA_API_SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError, match=r"APCA_API_KEY_ID.*\.env"):
        config._keys()


def test_real_clients_are_built_once_and_rate_limited(real_clients):
    from alpaca.data.historical import StockHistoricalDataClient
    from alpaca.trading.client import TradingClient
    stock = config.stock_client()
    assert isinstance(stock, StockHistoricalDataClient) and stock is config.stock_client()
    assert stock._session._ds_limited
    assert isinstance(config.trading_client(), TradingClient)
    for factory in (config.screener_client, config.news_client, config.corporate_actions_client):
        assert factory()._session._ds_limited


def test_use_clients_swaps_and_resets(real_clients):
    fake = object()
    config.use_clients(stock=fake)
    assert config.stock_client() is fake
    config.use_clients()
    assert config.stock_client() is not fake


def test_new_stream_picks_the_feed_for_the_plan(real_clients, monkeypatch):
    assert config.new_stream()._endpoint.endswith("/v2/iex")
    monkeypatch.setattr(config, "IS_PAID", True)
    assert config.new_stream()._endpoint.endswith("/v2/sip")
