"""
Market time. The market runs on New York time; servers run on UTC (AWS), so every feature
asks this module for "now" and "today" instead of reading the server's clock. Tests that
freeze time patch these functions here, in one place.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

import pandas as pd

MARKET_TZ = "America/New_York"


def market_now() -> pd.Timestamp:
    """Now in New York (time-zone aware)."""
    return pd.Timestamp.now(tz=MARKET_TZ)


def market_wall_clock() -> pd.Timestamp:
    """Now as New York wall-clock time, without a zone (what the chart's session times compare against)."""
    return market_now().tz_localize(None)


def market_today() -> date:
    """Today's date in New York."""
    return market_now().date()


def utc_now() -> datetime:
    """Now in UTC, without a zone (database timestamps)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)
