"""
Database tables of the algorithms feature (backend/core/db.py: SQLite locally, RDS on AWS).

algorithm_ratings: every stock's 1-5 rating from every scan, so the results can show how a
rating changed since the last scan (rating_service.previous), and other code (e.g. a future
"strongest stock across all algorithms" page) can read them without re-running a scan.

    One row per algorithm, settings, market day and stock (KEY, in the order the reads
    narrow it down: the unique index serves rating_service.previous). A later scan the same
    day replaces that day's row, so a stock checked in several funds is stored once. Rows
    older than RATINGS_KEEP_DAYS (config.py) are deleted by each scheduled precompute
    (rating_service.prune). Only stocks that got a rating are stored (those left out by the
    algorithm have none). Ratings are absolute: each stock is rated on its own, so ratings
    from different scans, funds and days can be compared directly.

    Only facts are stored. The rating's name and the YES / NO follow from (algorithm, rating):
    ALGORITHMS[algorithm].module.RATINGS[rating][0], and YES = rating >= rated.YES_RATING.

    Read the latest ratings like this:
        select(AlgorithmRating).where(AlgorithmRating.algorithm == "fibonacci",
                                      AlgorithmRating.params == "ratio=0.618",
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
    KEY = ("algorithm", "params", "scanned_on", "symbol")     # one row per these
    __table_args__ = (UniqueConstraint(*KEY),)

    id: Mapped[int] = mapped_column(primary_key=True)
    algorithm: Mapped[str] = mapped_column(String(40))    # its key, e.g. "fibonacci"
    params: Mapped[str] = mapped_column(String(80))       # page settings, e.g. "ratio=0.618" ("" = none)
    scanned_on: Mapped[date] = mapped_column(index=True)  # the market day (New York) of the scan;
                                                          # indexed for prune()
    symbol: Mapped[str] = mapped_column(String(16), index=True)   # indexed for per-stock reads
    rating: Mapped[int]                                    # 1 (weak) to 5 (strong)
    price: Mapped[Optional[float]]                         # the close the rating was made on
    rated_at: Mapped[datetime]                             # when (UTC)
