"""
Database tables of the algorithms feature (backend/core/db.py: SQLite locally, RDS on AWS).

algorithm_ratings: every stock's 1-5 rating from every scan, so the results can show how a
rating changed since the last scan (rating_service.previous), and other code (e.g. a future
"strongest stock across all algorithms" page) can read them without re-running a scan.

    One row per algorithm, settings, stock and market day (KEY). A later scan the same day
    replaces that day's row, so a stock checked in several funds is stored once. Rows older
    than RATINGS_KEEP_DAYS (config.py) are deleted as new ones are saved. Only
    stocks that got a rating are stored (those left out by the algorithm have none).
    Ratings are absolute: each stock is rated on its own, so ratings from different
    scans, funds and days can be compared directly.

    Read the latest ratings like this:
        select(AlgorithmRating).where(AlgorithmRating.algorithm == "fibonacci",
                                      AlgorithmRating.scanned_on == <day>)

Every algorithm's ratings are stored here (rating_service.py; each algorithm's rules are in
its own algorithms/<key>.py).
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy import String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ...core.db import Base


class AlgorithmRating(Base):
    __tablename__ = "algorithm_ratings"
    KEY = ("algorithm", "params", "symbol", "scanned_on")     # one row per these
    __table_args__ = (UniqueConstraint(*KEY),)

    id: Mapped[int] = mapped_column(primary_key=True)
    algorithm: Mapped[str] = mapped_column(String(40), index=True)   # its key, e.g. "fibonacci"
    params: Mapped[str] = mapped_column(String(80))       # page settings, e.g. "ratio=0.618" ("" = none)
    symbol: Mapped[str] = mapped_column(String(16), index=True)
    scanned_on: Mapped[date] = mapped_column(index=True)  # the market day (New York) of the scan
    rating: Mapped[int]                                    # 1 (weak) to 5 (strong)
    label: Mapped[str] = mapped_column(String(20))         # the rating's name, e.g. "Strong"
    signal: Mapped[str] = mapped_column(String(8))         # the algorithm's own YES / NO
    price: Mapped[Optional[float]]                         # the close the rating was made on
    rated_at: Mapped[datetime]                             # when (UTC)
