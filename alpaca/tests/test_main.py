"""python -m data_stream: help text, snapshot table, and the --stream shortcut."""
import runpy
import sys

import data_stream as ds


def run(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["data_stream", *args])
    sys.modules.pop("data_stream.__main__", None)
    runpy.run_module("data_stream", run_name="__main__")


def test_no_arguments_prints_help(monkeypatch, capsys):
    run(monkeypatch)
    assert "python -m data_stream AAPL MSFT" in capsys.readouterr().out


def test_snapshot_table(monkeypatch, capsys):
    run(monkeypatch, "AAPL", "MSFT")
    out = capsys.readouterr().out
    assert out.startswith("Market ") and "AAPL" in out and "prev_close" in out


def test_stream_shortcut(monkeypatch):
    seen = []
    monkeypatch.setattr(ds, "stream_prices", seen.append)
    run(monkeypatch, "--stream")
    run(monkeypatch, "--stream", "TSLA")
    assert seen == [["SPY"], ["TSLA"]]
