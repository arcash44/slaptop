"""data_stream.config: keys (found, checked with Alpaca, saved), real client factories (built
lazily, rate limited), and use_clients()."""
import json

import pytest
import requests

from data_stream import config

CLOCK = {"timestamp": "2026-12-18T10:00:00-05:00", "is_open": True,
         "next_open": "2026-12-21T09:30:00-05:00", "next_close": "2026-12-18T16:00:00-05:00"}


@pytest.fixture
def no_keys(monkeypatch, tmp_path):
    """No keys in the environment, and ENV_FILE a throwaway path that doesn't exist yet."""
    for name in config.KEY_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(config, "ENV_FILE", tmp_path / ".env")
    return tmp_path / ".env"


def alpaca_answering(monkeypatch, status, body):
    """keys_work() talks to a stand-in Alpaca that answers every request with status and body."""
    build = config._paper_trading_client

    def answer(method, url, **kwargs):
        response = requests.Response()
        response.status_code, response._content, response.url = status, json.dumps(body).encode(), url
        response.request = requests.Request(method, url).prepare()
        return response

    def client(key, secret):
        built = build(key, secret)
        built._session.request = answer
        return built
    monkeypatch.setattr(config, "_paper_trading_client", client)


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


def test_missing_keys_explain_where_to_put_them(no_keys):
    assert not config.has_keys()
    with pytest.raises(config.MissingKeys, match=r"APCA_API_KEY_ID.*\.env"):
        config._keys()


def test_keys_come_from_the_environment_first(no_keys, monkeypatch):
    no_keys.write_text("APCA_API_KEY_ID=file-key\nAPCA_API_SECRET_KEY=file-secret\n")
    monkeypatch.setenv("APCA_API_KEY_ID", "env-key")
    monkeypatch.setenv("APCA_API_SECRET_KEY", "env-secret")
    assert config._keys() == ("env-key", "env-secret")


def test_keys_saved_to_the_file_later_are_found_without_a_restart(no_keys, monkeypatch):
    monkeypatch.setenv("APCA_API_KEY_ID", "")            # an empty line copied from .env.example
    assert not config.has_keys()
    no_keys.write_text("APCA_API_KEY_ID=file-key\nAPCA_API_SECRET_KEY=file-secret\n")  # another process
    assert config.has_keys() and config._keys() == ("file-key", "file-secret")
    no_keys.unlink()
    assert config._keys() == ("file-key", "file-secret")  # kept in the environment: read once


def test_save_keys_writes_the_file_and_uses_them(no_keys):
    no_keys.write_text("ALPACA_PLAN=plus\nAPCA_API_KEY_ID=\n")
    config.save_keys("PKNEW", "secret123")
    assert config._keys() == ("PKNEW", "secret123")
    saved = no_keys.read_text()
    assert "ALPACA_PLAN=plus" in saved and saved.count("APCA_API_KEY_ID") == 1
    assert config.dotenv_values(no_keys) == {"ALPACA_PLAN": "plus", "APCA_API_KEY_ID": "PKNEW",
                                             "APCA_API_SECRET_KEY": "secret123"}


def test_save_keys_creates_a_new_file_readable_only_by_its_owner(no_keys):
    config.save_keys("PKNEW", "secret123")
    assert no_keys.stat().st_mode & 0o077 == 0


def test_save_keys_keeps_the_file_owner_only(no_keys):
    no_keys.write_text("ALPACA_PLAN=plus\n")
    no_keys.chmod(0o644)                         # as copied from .env.example
    config.save_keys("PKNEW", "secret123")
    assert no_keys.stat().st_mode & 0o077 == 0 and config.dotenv_values(no_keys)["ALPACA_PLAN"] == "plus"


def test_keys_work_asks_alpaca(monkeypatch):
    alpaca_answering(monkeypatch, 200, CLOCK)
    assert config.keys_work("PKGOOD", "secret")


@pytest.mark.parametrize("status", config.AUTH_REFUSED)
def test_keys_alpaca_refuses_dont_work(monkeypatch, status):
    alpaca_answering(monkeypatch, status, {"message": "forbidden."})
    assert not config.keys_work("PKBAD", "secret")


def test_other_alpaca_failures_are_errors_not_bad_keys(monkeypatch):
    from alpaca.common.exceptions import APIError
    alpaca_answering(monkeypatch, 404, {"message": "not found"})
    with pytest.raises(APIError):
        config.keys_work("PKGOOD", "secret")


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
