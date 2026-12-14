"""
Each scan's 1-5 ratings, saved to the algorithm_ratings table (models.py), read back to show
how a stock's rating changed since the last scan, and pruned past RATINGS_KEEP_DAYS.
"""
from __future__ import annotations

import logging
from contextlib import AbstractContextManager
from datetime import timedelta
from typing import Callable, Dict, Iterable, Optional, Sequence

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ...core import clock, db
from . import config
from .models import AlgorithmRating
from .run import Run

log = logging.getLogger(__name__)


class RatingService:
    """Each scan's 1-5 ratings, kept in the algorithm_ratings table (models.py)."""

    def __init__(self, session: Callable[[], AbstractContextManager[Session]] = db.session, cfg=config):
        self.session, self.cfg = session, cfg

    def save(self, run: Run, results: Iterable) -> int:
        """
        Today's rating for every rated result of this run's algorithm and settings, replacing an
        earlier one from today. Returns how many were saved. Never raises: a broken database
        must not fail a scan.
        """
        day, now = clock.market_today(), clock.utc_now()
        rows = [{"algorithm": run.algo_key, "params": run.params_text, "scanned_on": day,
                 "symbol": r.symbol, "rating": r.rating, "price": r.price, "rated_at": now}
                for r in results if r.rating is not None]
        try:
            with self.session() as s:
                db.upsert(s, AlgorithmRating, rows, key=AlgorithmRating.KEY)
        except Exception:
            log.exception("Could not save %s ratings (the scan itself is fine)", run.algo_key)
            return 0
        return len(rows)

    def prune(self) -> None:
        """Delete ratings older than RATINGS_KEEP_DAYS. Run by the scheduled precompute, once per
        run rather than on every save. Never raises (the precompute's scans are what matter)."""
        oldest = clock.market_today() - timedelta(days=self.cfg.RATINGS_KEEP_DAYS)
        try:
            with self.session() as s:
                s.execute(delete(AlgorithmRating).where(AlgorithmRating.scanned_on < oldest))
        except Exception:
            log.exception("Could not delete old algorithm ratings")

    def previous(self, run: Run, symbols: Sequence[str]) -> Optional[Dict[str, int]]:
        """
        Each of these stocks' rating on the latest day before today that this algorithm and
        settings were scanned ({} for a stock not rated then). None when there's no earlier
        scan, or the database can't be read: then nothing can be compared. Never raises.
        """
        r = AlgorithmRating
        same_run = (r.algorithm == run.algo_key, r.params == run.params_text)
        try:
            with self.session() as s:
                before_today = r.scanned_on < clock.market_today()
                day = s.scalar(select(func.max(r.scanned_on)).where(*same_run, before_today))
                if day is None:
                    return None
                rows = s.execute(select(r.symbol, r.rating).where(*same_run, r.scanned_on == day,
                                                                  r.symbol.in_(symbols)))
                return {symbol: rating for symbol, rating in rows}
        except Exception:
            log.exception("Could not read earlier %s ratings (the scan itself is fine)", run.algo_key)
            return None


ratings = RatingService()
