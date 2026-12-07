"""
Market-wide info: is the market open, trading calendar, what symbols exist,
and what's moving today. All available on the free plan.
"""
from __future__ import annotations

from typing import List, Optional

import pandas as pd
from alpaca.data.requests import MarketMoversRequest, MostActivesRequest
from alpaca.trading.requests import GetCalendarRequest

from ._utils import TimeLike, model_to_dict
from .config import screener_client, trading_client


# ---------------------------------------------------------------- clock / calendar
def is_market_open() -> bool:
    """True during regular trading hours (9:30am-4pm ET on trading days)."""
    return trading_client().get_clock().is_open


def get_clock() -> dict:
    """-> {"is_open", "timestamp", "next_open", "next_close"} (New York time)."""
    return model_to_dict(trading_client().get_clock())


def get_trading_days(start: TimeLike = "today", end: Optional[TimeLike] = None) -> pd.DataFrame:
    """
    Trading days with open/close times (handles holidays and early closes).
    get_trading_days("2025-12-01", "2025-12-31")
    """
    s = pd.Timestamp(start if start != "today" else pd.Timestamp.now(tz="America/New_York")).date()
    e = pd.Timestamp(end).date() if end else s + pd.Timedelta(days=30)
    days = trading_client().get_calendar(GetCalendarRequest(start=s, end=e))
    return pd.DataFrame([{"date": d.date, "open": d.open, "close": d.close} for d in days]).set_index("date")


# ---------------------------------------------------------------- assets
def get_asset(symbol: str) -> dict:
    """Info about one symbol: name, exchange, tradable, shortable, fractionable, etc."""
    return model_to_dict(trading_client().get_asset(symbol.upper()))


def list_symbols(exchange: Optional[str] = None) -> List[str]:
    """
    Every active, tradable US stock/ETF symbol (~10k+). Optionally filter by
    exchange: "NYSE", "NASDAQ", "ARCA", "AMEX", "BATS", "TXSE".
    """
    # Raw request instead of get_all_assets(): the SDK rejects exchanges it doesn't
    # know yet (e.g. TXSE), which breaks the whole list.
    assets = trading_client().get("/assets", {"status": "active", "asset_class": "us_equity"})
    return sorted(a["symbol"] for a in assets
                  if a.get("tradable") and (exchange is None or a.get("exchange") == exchange.upper()))


# ---------------------------------------------------------------- screeners
def get_most_active(top: int = 20, by: str = "volume") -> pd.DataFrame:
    """Most active stocks today, by "volume" or "trades"."""
    res = screener_client().get_most_actives(MostActivesRequest(top=top, by=by))
    return pd.DataFrame([model_to_dict(m) for m in res.most_actives])


def get_top_movers(top: int = 20) -> dict:
    """Biggest gainers and losers today. -> {"gainers": DataFrame, "losers": DataFrame}"""
    res = screener_client().get_market_movers(MarketMoversRequest(top=top))
    return {
        "gainers": pd.DataFrame([model_to_dict(m) for m in res.gainers]),
        "losers": pd.DataFrame([model_to_dict(m) for m in res.losers]),
    }
