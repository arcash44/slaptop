"""
Connors RSI(2) pullback: a short, sharp dip inside a long-term uptrend, rated 1-5 by how deep
and how ready to bounce it is.

From Larry Connors and Cesar Alvarez, "Short Term Trading Strategies That Work" (2008): buy a
stock above its 200-day average when its 2-day RSI drops below 5 (10 for more candidates), and
exit on a close back above its 5-day average.

Fits the pattern (anything else is left out, counted by reason: EXCLUDED, in this order):

    not_enough_data   fewer than trend_sma days of prices
    low_price         close under min_price
    thin_trading      average close x volume over the last volume_days completed days under
                      min_dollar_volume (a partial day's volume is never counted)
    no_uptrend        close at or below its trend_sma-day average: Connors buys only in
                      uptrends, so this isn't a weak setup, it isn't one at all

rate(), the first rule that matches wins:

    5 Deep dip   RSI at or below deep_rsi, RSI of today + yesterday (cumulative RSI) at most
                 deep_cum_rsi, below the exit_sma-day average, and the trend_sma-day average
                 higher than trend_rising_days ago
    4 Oversold   RSI at or below max_rsi, below the exit average: Connors' signal (a YES)
    3 Dipping    RSI at or below dip_rsi, below the exit average
    2 Watch      below the exit average with RSI at most watch_rsi; or oversold in the last
                 recent_days and already back above the exit average (it has bounced)
    1 No setup   anything else: in an uptrend, with no dip to buy

The latest bar is rated even while the market is open (waiting for the close would hide a dip
for a day); `intraday` says so, and the rating can change by the close. report() lists them
best rating first, then most oversold. Pure logic: takes Bars, returns results. No data
fetching, no web.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Mapping, Optional, Sequence

from . import rated
from .bars import Bar
from .indicators import avg_volume, down_streak, rsi_series, sma
from .rated import GROUPS, LAYOUT, RATED, RatedResult, Report

NEEDS = ()                        # prices only

# Reason codes, with the text shown to people. A rated NO gets the one for its rating.
REASONS = {
    "not_enough_data": "Not enough price history",
    "low_price": "Price too low to trade reliably",
    "thin_trading": "Too little trading to rely on",
    "no_uptrend": "Below its 200-day average (no long-term uptrend)",
    "dipping": "Dipping, but not oversold yet",
    "drifting": "Drifting lower, not oversold",
    "bounced": "Already bounced back above its 5-day average",
    "no_dip": "No dip to buy right now",
}
EXCLUDED = ("not_enough_data", "low_price", "thin_trading", "no_uptrend")

# Each rating's name and what it means, shown to people.
RATINGS = {
    5: ("Deep dip", "Deeply oversold after two days of selling, in a rising long-term uptrend"),
    4: ("Oversold", "Oversold and still below its 5-day average: Connors' buy signal"),
    3: ("Dipping", "Dipping toward oversold, still below its 5-day average"),
    2: ("Watch", "Drifting below its 5-day average, or already bounced from oversold"),
    1: ("No setup", "In a long-term uptrend, with no dip to buy"),
}

# Every text the page and the column guides show (the algorithm contract).
TEXTS = {
    "reasons": REASONS,
    "excluded": list(EXCLUDED),
    "ratings": {str(n): {"label": label, "text": text} for n, (label, text) in RATINGS.items()},
    "intraday": "intraday",
}


@dataclass(frozen=True)
class Settings:
    rsi_period: int               # RSI length: Connors uses 2 days
    trend_sma: int                # fits the pattern: close above this moving average
    exit_sma: int                 # the average a bounce usually reaches (the usual exit)
    max_rsi: float                # 4 stars: RSI at or below this
    deep_rsi: float               # 5 stars: RSI at or below this ...
    deep_cum_rsi: float           # ... today's + yesterday's RSI at most this ...
    trend_rising_days: int        # ... and the trend average higher than this many days ago
    dip_rsi: float                # 3 stars: RSI at or below this
    watch_rsi: float              # 2 stars: below the exit average and RSI at most this
    recent_days: int              # 2 stars also: oversold this recently and already bounced
    min_price: float              # close below this: low_price
    min_dollar_volume: float      # average close x volume below this: thin_trading
    volume_days: int              # completed days averaged for the dollar volume

    def __post_init__(self):
        if not self.deep_rsi <= self.max_rsi <= self.dip_rsi <= self.watch_rsi:
            raise ValueError("rsi2_pullback Settings: deep_rsi <= max_rsi <= dip_rsi <= watch_rsi is required")


@dataclass
class Rsi2Result(RatedResult):
    REASONS = REASONS
    RATINGS = RATINGS
    rsi: Optional[float] = None               # RSI today (not rounded: the rating compares it)
    cum_rsi: Optional[float] = None           # RSI today + yesterday
    down_days: Optional[int] = None           # lower closes in a row, up to today
    trend_sma: Optional[float] = None
    above_trend_pct: Optional[float] = None   # close vs. the trend average, %
    exit_sma: Optional[float] = None          # the average a bounce usually reaches
    below_exit: bool = False                  # close under it: hasn't bounced yet
    trend_rising: bool = False                # trend average higher than trend_rising_days ago
    recently_oversold: bool = False           # RSI at or below max_rsi in the recent_days before today
    dollar_volume: Optional[float] = None     # average close x volume, completed days
    intraday: bool = False                    # rated on today's bar while the market is open


def rate(r: Rsi2Result, s: Settings) -> int:
    """1-5 for a stock that fits the pattern (the rules: the module docstring)."""
    if r.below_exit:
        if r.rsi <= s.deep_rsi and r.cum_rsi <= s.deep_cum_rsi and r.trend_rising:
            return 5
        if r.rsi <= s.max_rsi:
            return 4
        if r.rsi <= s.dip_rsi:
            return 3
        if r.rsi <= s.watch_rsi:
            return 2
    elif r.recently_oversold:
        return 2
    return 1


def reason(r: Rsi2Result) -> str:
    """Why a rated stock isn't a YES (one reason per rating; a 2 says which kind)."""
    if r.rating == 3:
        return "dipping"
    if r.rating == 2:
        return "drifting" if r.below_exit else "bounced"
    return "no_dip"


def check(symbol: str, bars: Sequence[Bar], settings: Settings) -> Rsi2Result:
    """One stock: left out (EXCLUDED) or rated, in the order of the module docstring."""
    s, res = settings, Rsi2Result(symbol)
    closes = [b.close for b in bars]
    if len(closes) < max(s.trend_sma, s.exit_sma, s.rsi_period + s.recent_days + 1):
        res.reasons = ["not_enough_data"]
        return res
    price = closes[-1]
    res.price, res.price_date, res.intraday = price, bars[-1].date.isoformat(), bars[-1].volume is None
    dollars = avg_volume(bars, s.volume_days, dollars=True)
    res.dollar_volume = None if dollars is None else round(dollars)
    trend = sma(closes, s.trend_sma)
    res.trend_sma, res.above_trend_pct = round(trend, 2), round((price / trend - 1) * 100, 2)
    if price < s.min_price:
        res.reasons = ["low_price"]
    elif (dollars or 0) < s.min_dollar_volume:
        res.reasons = ["thin_trading"]
    elif price <= trend:
        res.reasons = ["no_uptrend"]
    if res.reasons:
        return res

    exit_ma, past_trend = sma(closes, s.exit_sma), sma(closes, s.trend_sma, ago=s.trend_rising_days)
    series = rsi_series(closes, s.rsi_period)
    res.eligible = True
    res.exit_sma, res.below_exit = round(exit_ma, 2), price < exit_ma
    res.trend_rising = past_trend is not None and trend > past_trend
    res.rsi, res.cum_rsi = float(series[-1]), float(series[-1] + series[-2])
    res.recently_oversold = bool((series[-1 - s.recent_days:-1] <= s.max_rsi).any())
    res.down_days = down_streak(closes)
    res.rating = rate(res, s)
    if res.rating >= 4:
        res.signal = "YES"
    else:
        res.reasons = [reason(res)]
    return res


def check_watchlist(bars_by_symbol: Mapping[str, Sequence[Bar]], settings: Settings) -> List[Rsi2Result]:
    """check() every stock, in the order given (report() decides what's shown, and in what order)."""
    return [check(sym, bars, settings) for sym, bars in bars_by_symbol.items()]


report = rated.reporter(EXCLUDED, tiebreak=lambda r: r.rsi)

__all__ = ["LAYOUT", "GROUPS", "NEEDS", "RATED", "REASONS", "EXCLUDED", "RATINGS", "TEXTS", "Settings",
           "Report", "Rsi2Result", "rate", "reason", "check", "check_watchlist", "report"]
