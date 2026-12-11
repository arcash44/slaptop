"""
Things that happen to a stock besides trading: news and corporate actions
(dividends, splits, mergers, spinoffs). Both are free on every plan.

Useful alongside prices: explaining a sudden move (news), or understanding a
price jump in raw (unadjusted) data (splits/dividends).
"""
from __future__ import annotations

from typing import Dict, Iterable, Optional

import pandas as pd
from alpaca.data.requests import CorporateActionsRequest, NewsRequest

from ._utils import ET, Symbols, TimeLike, as_list, to_utc
from .config import corporate_actions_client, news_client


# ---------------------------------------------------------------- news
def get_news(symbols: Optional[Symbols] = None, start: TimeLike = "7d", end: Optional[TimeLike] = None,
             limit: int = 50, include_content: bool = False) -> pd.DataFrame:
    """
    News articles (newest first). symbols=None gives news across the whole market.
    Columns: headline, summary, source, author, url, symbols, created_at (+ content if asked).
        get_news("NVDA", start="2d")
    Costs 1 API call per 50 articles.
    """
    req = NewsRequest(
        symbols=",".join(as_list(symbols)) if symbols else None,
        start=to_utc(start), end=to_utc(end) if end else None,
        limit=limit, include_content=include_content, sort="desc",
    )
    df = news_client().get_news(req).df
    if df.empty:
        return df
    for col in ("created_at", "updated_at"):
        if col in df:
            df[col] = pd.to_datetime(df[col], utc=True).dt.tz_convert(ET)
    keep = ["created_at", "headline", "summary", "source", "author", "symbols", "url"]
    if include_content:
        keep.append("content")
    return df[[c for c in keep if c in df]].reset_index(drop=True)


# ---------------------------------------------------------------- corporate actions
def get_corporate_actions(symbols: Optional[Symbols], start: TimeLike = "5y", end: Optional[TimeLike] = None,
                          types: Optional[Iterable[str]] = None) -> Dict[str, pd.DataFrame]:
    """
    All corporate actions, grouped by type. -> {"cash_dividends": DataFrame, "forward_splits": ..., ...}
    symbols=None: every company's (splits are rare: a few hundred a year market-wide).
    types: optional filter, e.g. ["cash_dividend", "forward_split", "reverse_split", "spin_off",
           "cash_merger", "stock_merger", "name_change"]
    Every action in the range, oldest first, whatever the count (1 API call per 1,000): the
    client's default would stop at the first 1,000, which market-wide is years before today.
    """
    req = CorporateActionsRequest(
        symbols=as_list(symbols) if symbols else None,
        start=to_utc(start).astimezone(ET).date(),
        end=to_utc(end).astimezone(ET).date() if end else None,
        types=list(types) if types else None,
        limit=None,
    )
    data = corporate_actions_client().get_corporate_actions(req).data
    out = {}
    for kind, items in data.items():
        if items:
            df = pd.DataFrame([i.model_dump() for i in items]).drop(columns=["id"], errors="ignore")
            out[kind] = df.sort_values(df.columns[df.columns.str.endswith("_date")][0], ignore_index=True) \
                if any(df.columns.str.endswith("_date")) else df
    return out


def get_dividends(symbols: Symbols, start: TimeLike = "5y") -> pd.DataFrame:
    """Cash dividends: symbol, rate ($/share), ex_date, payable_date, special."""
    return get_corporate_actions(symbols, start, types=["cash_dividend"]).get("cash_dividends", pd.DataFrame())


def get_splits(symbols: Optional[Symbols], start: TimeLike = "10y") -> pd.DataFrame:
    """Stock splits (forward and reverse): symbol, old_rate, new_rate, ex_date. ratio = new_rate / old_rate.
    symbols=None: every company's splits since `start`."""
    acts = get_corporate_actions(symbols, start, types=["forward_split", "reverse_split"])
    frames = [df.assign(kind=k) for k, df in acts.items() if k in ("forward_splits", "reverse_splits")]
    if not frames:
        return pd.DataFrame()
    df = pd.concat(frames, ignore_index=True)
    df["ratio"] = df["new_rate"] / df["old_rate"]
    return df.sort_values("ex_date", ignore_index=True)
