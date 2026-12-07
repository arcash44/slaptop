"""data_stream.live: PriceStream over the fake WebSocket: callbacks, history, errors, start/stop."""
import time

import pytest

import data_stream as ds
from data_stream import config
from data_stream.live import PriceStream


def wait_for(cond, seconds=3):
    end = time.time() + seconds
    while time.time() < end and not cond():
        time.sleep(0.01)
    return cond()


@pytest.fixture
def ps():
    s = PriceStream(["aapl", "msft"], quotes=True, bars=True)
    yield s
    s.stop()


def test_background_stream_collects_everything(ps):
    assert ps.price("AAPL") is None and ps.history("AAPL").empty and ps.quotes_df("AAPL").empty
    assert ps.start() is ps and ps.connected and ps.running
    assert ps.start() is ps                                          # already running: no-op
    assert wait_for(lambda: ps.price("MSFT") is not None and not ps.bars_df("MSFT").empty)
    assert set(ps.prices()) == {"AAPL", "MSFT"} and ps.prices()["AAPL"] > 0
    assert ps.quote("aapl")["ask"] > ps.quote("aapl")["bid"]
    assert ps.history("AAPL").name == "AAPL" and len(ps.trades_df("AAPL")) == 1
    assert {"open", "close", "vwap"} <= set(ps.bars_df("AAPL").columns)
    assert len(ps.quotes_df("MSFT")) == 1
    ps.stop()
    assert not ps.running and not ps.connected


def test_callbacks_and_a_broken_callback(fake_alpaca, caplog):
    ps = PriceStream("AAPL", trades=False)
    seen = {"trade": [], "quote": [], "bar": []}

    @ps.on_trade
    def trade(t):
        seen["trade"].append(t)
        raise ZeroDivisionError("bug in user code")                  # logged, stream keeps going
    ps.on_quote(seen["quote"].append)
    ps.on_bar(seen["bar"].append)

    def stop_after_bar(b):
        ps.stop()
    ps.on_bar(stop_after_bar)
    ps.run()                                                        # foreground; returns after stop()
    assert all(len(v) == 1 for v in seen.values()) and seen["trade"][0]["symbol"] == "AAPL"
    assert "Error in your on_trade callback trade" in caplog.text


def test_ctrl_c_stops_the_foreground_stream():
    ps = PriceStream("AAPL")

    def interrupt(t):
        raise KeyboardInterrupt
    ps.on_trade(interrupt)
    ps.run()                                                        # swallowed, returns cleanly


@pytest.mark.parametrize("message,hint", [("auth failed", ""), ("connection limit exceeded", "ONE stream")])
def test_fatal_rejection_stops_instead_of_retrying(fake_alpaca, message, hint):
    fake_alpaca.stream_errors[:] = [message]
    with pytest.raises(RuntimeError, match=f"rejected: {message}.*{hint}"):
        PriceStream("AAPL").run()
    fake_alpaca.stream_errors[:] = [message]
    with pytest.raises(RuntimeError, match="rejected"):
        PriceStream("AAPL").start()


def test_temporary_errors_are_retried(fake_alpaca, ps):
    fake_alpaca.stream_errors[:] = ["temporary hiccup", "another"]
    ps.start()
    assert ps.error is None and wait_for(lambda: ps.price("AAPL") is not None)


def test_start_without_waiting_and_stop_errors(fake_alpaca):
    ps = PriceStream("AAPL")
    ps.stop()                                                       # never started: nothing to do
    ps.start(wait=0)
    stream = fake_alpaca.streams[-1]
    real_stop = stream.stop

    def stop_then_complain():
        real_stop()
        raise RuntimeError("loop already closed")
    stream.stop = stop_then_complain
    ps.stop()                                                       # the error is swallowed
    assert not ps.running


def test_free_plan_symbol_cap(monkeypatch):
    with pytest.raises(ValueError, match="at most 30"):
        PriceStream([f"S{i}" for i in range(31)])
    monkeypatch.setattr(config, "MAX_STREAM_SYMBOLS", None)
    assert len(PriceStream([f"S{i}" for i in range(31)]).symbols) == 31


def test_stream_prices_prints_or_calls_back(capsys):
    got = []

    def once(t):
        got.append(t)
        raise KeyboardInterrupt
    ds.stream_prices("AAPL", once)
    assert got[0]["symbol"] == "AAPL" and "Streaming AAPL" in capsys.readouterr().out


def test_stream_prices_default_printer(monkeypatch, capsys):
    real_run = PriceStream.run

    def run_once(self):
        self.on_trade(lambda t: (_ for _ in ()).throw(KeyboardInterrupt))
        real_run(self)
    monkeypatch.setattr(PriceStream, "run", run_once)
    ds.stream_prices(["AAPL"])
    out = capsys.readouterr().out
    assert "AAPL" in out and "$" in out and "x100" in out
