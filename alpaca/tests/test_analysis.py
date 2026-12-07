"""data_stream.analysis: indicators and stats on price Series and bar DataFrames (pure pandas)."""
import math

import numpy as np
import pandas as pd
import pytest

import data_stream as ds
from data_stream import analysis


def series(values, freq="D"):
    return pd.Series(values, index=pd.date_range("2025-01-01", periods=len(values), freq=freq), dtype=float)


def bars(values, freq="D"):
    s = series(values, freq)
    return pd.DataFrame({"open": s, "high": s + 1, "low": s - 1, "close": s, "volume": 100.0})


UP = series(range(1, 101))


def test_close_input_rules():
    assert analysis._close(bars([1, 2])).tolist() == [1, 2]
    with pytest.raises(ValueError, match="'close' column"):
        analysis._close(pd.DataFrame({"x": [1]}))
    multi = pd.DataFrame({"close": [1, 2]}, index=pd.MultiIndex.from_tuples([("A", 1), ("B", 1)]))
    with pytest.raises(ValueError, match="several symbols"):
        ds.rsi(multi)


@pytest.mark.parametrize("freq,expected", [("MS", 12), ("W", 52), ("D", 252), ("h", 252 * 6.5)])
def test_periods_per_year(freq, expected):
    assert ds.periods_per_year(series(range(10), freq)) == pytest.approx(expected)


def test_periods_per_year_defaults():
    assert ds.periods_per_year(pd.Series([1.0, 2.0])) == 252
    assert ds.periods_per_year(series([1, 2])) == 252


def test_returns():
    s = series([100, 110, 99])
    assert ds.returns(s).round(4).tolist()[1:] == [0.1, -0.1]
    assert ds.returns(s, log=True).iloc[1] == pytest.approx(math.log(1.1))
    assert ds.total_return(s) == pytest.approx(-0.01)
    assert ds.cumulative_returns(s).round(2).tolist() == [0, 0.1, -0.01]


def test_moving_averages_and_vwap():
    assert ds.sma(UP, 3).iloc[-1] == 99
    assert ds.ema(UP, 3).iloc[-1] < 100
    v = ds.vwap(bars([10, 20]))
    assert v.tolist() == [10, 15]


def test_momentum_indicators():
    assert ds.rsi(UP).iloc[-1] == 100                               # never fell
    m = ds.macd(UP)
    assert list(m.columns) == ["macd", "signal", "hist"] and m["macd"].iloc[-1] > 0
    assert ds.momentum(UP, 10).iloc[-1] == pytest.approx(100 / 90 - 1)


def test_risk_measures():
    wave = series([100 + 10 * math.sin(i / 3) for i in range(200)])
    b = ds.bollinger(wave)
    assert (b["upper"] > b["lower"])[b["upper"].notna()].all() and b["pct_b"].dropna().between(-1, 2).all()
    assert ds.volatility(wave) > 0 and ds.volatility(wave, window=20).dropna().gt(0).all()
    assert ds.volatility(wave, annualize_by=1) < ds.volatility(wave)
    assert ds.atr(bars([10, 12, 11])).iloc[-1] > 0
    assert ds.max_drawdown(series([100, 50, 75])) == -0.5
    assert ds.drawdown(series([100, 50])).tolist() == [0, -0.5]
    assert ds.sharpe(wave) == pytest.approx(ds.sharpe(wave, annualize_by=252))
    assert math.isnan(ds.sharpe(series([1, 1, 1])))                 # no variation: undefined


def test_trend():
    assert ds.trend(UP)["direction"] == "up" and ds.trend(UP)["r2"] == pytest.approx(1)
    assert ds.trend(series(range(100, 0, -1)), last_n=10)["direction"] == "down"
    flat = ds.trend(series([5, 5, 5]))
    assert flat["direction"] == "flat" and flat["r2"] == 0.0 and abs(flat["slope"]) < 1e-9
    assert ds.trend(series([1]))["slope"] is None


def test_crossover_and_correlation():
    fast, slow = series([1, 3, 1]), series([2, 2, 2])
    assert ds.crossover(fast, slow).tolist() == [0, 1, -1]
    closes = pd.DataFrame({"A": [1, 2, 3, 5.0], "B": [2, 4, 6, 10.0]})
    assert ds.correlation(closes).loc["A", "B"] == pytest.approx(1)


def test_summary_and_add_indicators():
    s = ds.summary(UP)
    assert s["last"] == 100 and s["high"] == 100 and s["trend"] == "up"
    df = ds.add_indicators(bars(np.linspace(50, 100, 80)))
    assert {"sma20", "sma50", "ema20", "rsi14", "macd", "bb_upper", "atr14"} <= set(df.columns)
    plain = ds.add_indicators(pd.DataFrame({"close": UP}))
    assert "atr14" not in plain                                     # needs high/low/volume
