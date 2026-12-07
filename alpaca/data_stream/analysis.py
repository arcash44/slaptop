"""
Trend and math tools for price data. No API calls here, just pandas math.

Every function accepts either:
  - a price Series (e.g. df["close"], or PriceStream.history("AAPL")), or
  - a bars DataFrame from get_bars() (it uses the "close" column automatically)

    from data_stream import get_bars, sma, rsi, trend
    df = get_bars("AAPL", "1Day", start="1y")
    df["sma50"] = sma(df, 50)
    df["rsi"]   = rsi(df)
    trend(df, 30)          # slope / direction over last 30 bars
"""
from __future__ import annotations

from typing import Union

import numpy as np
import pandas as pd

Prices = Union[pd.Series, pd.DataFrame]

TRADING_DAYS_PER_YEAR = 252


def _close(prices: Prices) -> pd.Series:
    _check_single(prices)
    if isinstance(prices, pd.DataFrame):
        if "close" not in prices:
            raise ValueError("DataFrame needs a 'close' column (use get_bars output or pass a Series).")
        return prices["close"]
    return prices


def _check_single(data):
    """Indicators on multi-symbol data would blend symbols together, so refuse it."""
    if isinstance(data.index, pd.MultiIndex):
        raise ValueError("This has several symbols. Pick one first: df.loc['AAPL'], "
                         "or use get_closes([...]) for side-by-side comparisons.")


def periods_per_year(prices: Prices) -> float:
    """
    Infer how many bars make a year from the spacing of the index:
    daily -> 252, weekly -> 52, monthly -> 12, 1-minute -> 252*390, etc.
    Intraday assumes regular hours (6.5h/day).
    """
    idx = prices.index
    if not isinstance(idx, pd.DatetimeIndex) or len(idx) < 3:
        return TRADING_DAYS_PER_YEAR
    step = pd.Series(idx).diff().median()
    if step >= pd.Timedelta(days=25):
        return 12
    if step >= pd.Timedelta(days=5):
        return 52
    if step >= pd.Timedelta(hours=20):
        return TRADING_DAYS_PER_YEAR
    return TRADING_DAYS_PER_YEAR * (6.5 * 3600) / max(step.total_seconds(), 1)


# ---------------------------------------------------------------- returns
def returns(prices: Prices, periods: int = 1, log: bool = False) -> pd.Series:
    """Percent change per bar (0.01 = +1%). log=True gives log returns."""
    p = _close(prices)
    return np.log(p / p.shift(periods)) if log else p.pct_change(periods)


def total_return(prices: Prices) -> float:
    """First-to-last change as a fraction (0.25 = +25%)."""
    p = _close(prices).dropna()
    return float(p.iloc[-1] / p.iloc[0] - 1)


def cumulative_returns(prices: Prices) -> pd.Series:
    """Running total return from the first bar (great for plotting performance)."""
    p = _close(prices)
    return p / p.dropna().iloc[0] - 1


# ---------------------------------------------------------------- moving averages
def sma(prices: Prices, window: int = 20) -> pd.Series:
    """Simple moving average."""
    return _close(prices).rolling(window).mean()


def ema(prices: Prices, span: int = 20) -> pd.Series:
    """Exponential moving average (reacts faster than SMA)."""
    return _close(prices).ewm(span=span, adjust=False).mean()


def vwap(bars: pd.DataFrame) -> pd.Series:
    """Running volume-weighted average price from bars (needs high, low, close, volume)."""
    _check_single(bars)
    typical = (bars["high"] + bars["low"] + bars["close"]) / 3
    return (typical * bars["volume"]).cumsum() / bars["volume"].cumsum()


# ---------------------------------------------------------------- momentum
def rsi(prices: Prices, window: int = 14) -> pd.Series:
    """Relative Strength Index, 0-100. >70 often called overbought, <30 oversold."""
    delta = _close(prices).diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / window, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / window, adjust=False).mean()
    rs = gain / loss
    return 100 - 100 / (1 + rs)


def macd(prices: Prices, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    """MACD line, signal line, and histogram."""
    p = _close(prices)
    line = ema(p, fast) - ema(p, slow)
    sig = line.ewm(span=signal, adjust=False).mean()
    return pd.DataFrame({"macd": line, "signal": sig, "hist": line - sig})


def momentum(prices: Prices, periods: int = 10) -> pd.Series:
    """Percent change over the last `periods` bars."""
    return _close(prices).pct_change(periods)


# ---------------------------------------------------------------- volatility / risk
def bollinger(prices: Prices, window: int = 20, num_std: float = 2.0) -> pd.DataFrame:
    """Bollinger Bands: middle (SMA), upper, lower, and %b (where price sits in the band, 0-1)."""
    p = _close(prices)
    mid = p.rolling(window).mean()
    sd = p.rolling(window).std()
    upper, lower = mid + num_std * sd, mid - num_std * sd
    return pd.DataFrame({"middle": mid, "upper": upper, "lower": lower, "pct_b": (p - lower) / (upper - lower)})


def volatility(prices: Prices, window: int = None, annualize_by: float = None):
    """
    Annualized volatility of returns (0.25 = 25%/year). With window=None returns one
    number; with window=20 returns a rolling Series. Bar size is detected automatically
    (daily, minute, ...); override with annualize_by=<bars per year>.
    """
    r = returns(prices)
    n = annualize_by or periods_per_year(r)
    if window:
        return r.rolling(window).std() * np.sqrt(n)
    return float(r.std() * np.sqrt(n))


def atr(bars: pd.DataFrame, window: int = 14) -> pd.Series:
    """Average True Range: typical bar-to-bar price swing in dollars."""
    _check_single(bars)
    prev = bars["close"].shift()
    tr = pd.concat([bars["high"] - bars["low"], (bars["high"] - prev).abs(), (bars["low"] - prev).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / window, adjust=False).mean()


def drawdown(prices: Prices) -> pd.Series:
    """How far below its running peak the price is at each point (-0.1 = 10% below peak)."""
    p = _close(prices)
    return p / p.cummax() - 1


def max_drawdown(prices: Prices) -> float:
    """Worst peak-to-trough drop as a fraction (-0.35 = fell 35%)."""
    return float(drawdown(prices).min())


def sharpe(prices: Prices, risk_free_rate: float = 0.0, annualize_by: float = None) -> float:
    """Annualized Sharpe ratio (return per unit of risk). Bar size detected automatically."""
    n = annualize_by or periods_per_year(_close(prices))
    r = returns(prices).dropna() - risk_free_rate / n
    return float(r.mean() / r.std() * np.sqrt(n)) if r.std() else float("nan")


# ---------------------------------------------------------------- trend
def trend(prices: Prices, last_n: int = None) -> dict:
    """
    Straight-line fit through the prices (optionally just the last N bars).
    -> {"slope": $/bar, "slope_pct": %/bar, "r2": fit quality 0-1, "direction": "up"/"down"/"flat"}
    r2 near 1 means a clean, steady trend; near 0 means choppy/noisy.
    """
    p = _close(prices).dropna()
    if last_n:
        p = p.iloc[-last_n:]
    if len(p) < 2:
        return {"slope": None, "slope_pct": None, "r2": None, "direction": None}
    x = np.arange(len(p))
    slope, intercept = np.polyfit(x, p.values, 1)
    fitted = slope * x + intercept
    ss_res = ((p.values - fitted) ** 2).sum()
    ss_tot = ((p.values - p.values.mean()) ** 2).sum()
    r2 = 1 - ss_res / ss_tot if ss_tot else 0.0
    slope_pct = slope / p.mean() * 100
    direction = "flat" if abs(slope_pct) < 0.01 else ("up" if slope > 0 else "down")
    return {"slope": float(slope), "slope_pct": float(slope_pct), "r2": float(r2), "direction": direction}


def crossover(fast: pd.Series, slow: pd.Series) -> pd.Series:
    """
    +1 where `fast` crosses above `slow`, -1 where it crosses below, 0 otherwise.
    e.g. golden/death cross: crossover(sma(df, 50), sma(df, 200))
    """
    above = (fast > slow).astype(int)
    return above.diff().fillna(0).astype(int)


def correlation(closes: pd.DataFrame) -> pd.DataFrame:
    """Correlation of returns between columns (use get_closes([...]) as input)."""
    return closes.pct_change().corr()


def summary(prices: Prices) -> dict:
    """Quick stats card: last price, total return, volatility, max drawdown, Sharpe, trend."""
    p = _close(prices).dropna()
    return {
        "last": float(p.iloc[-1]),
        "high": float(p.max()),
        "low": float(p.min()),
        "total_return": total_return(p),
        "volatility": volatility(p),
        "max_drawdown": max_drawdown(p),
        "sharpe": sharpe(p),
        "trend": trend(p)["direction"],
    }


def add_indicators(bars: pd.DataFrame) -> pd.DataFrame:
    """Return a copy of bars with common indicator columns added (sma20/50, ema20, rsi, macd, bands)."""
    _check_single(bars)
    df = bars.copy()
    df["return"] = returns(df)
    df["sma20"] = sma(df, 20)
    df["sma50"] = sma(df, 50)
    df["ema20"] = ema(df, 20)
    df["rsi14"] = rsi(df, 14)
    df = df.join(macd(df))
    df = df.join(bollinger(df).add_prefix("bb_"))
    if {"high", "low", "volume"} <= set(df.columns):
        df["atr14"] = atr(df)
    return df
