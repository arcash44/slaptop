"""
Each scan's 1-5 ratings, saved to the algorithm_ratings table (models.py) for other code to read.
"""
from __future__ import annotations

import logging
from contextlib import AbstractContextManager
from datetime import timedelta
from typing import Callable, Iterable

from sqlalchemy import delete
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
        earlier one from today, and dropping ratings older than RATINGS_KEEP_DAYS. Returns how
        many were saved. Never raises: a broken database must not fail a scan.
        """
        if not run.algo.module.RATED:
            return 0
        day, now = clock.market_today(), clock.utc_now()
        rows = [{"algorithm": run.algo_key, "params": run.params_text, "symbol": r.symbol,
                 "scanned_on": day, "rating": r.rating, "label": r.rating_label, "signal": r.signal,
                 "price": r.price, "rated_at": now}
                for r in results if r.rating is not None]
        oldest = day - timedelta(days=self.cfg.RATINGS_KEEP_DAYS)
        try:
            with self.session() as s:
                db.upsert(s, AlgorithmRating, rows, key=AlgorithmRating.KEY)
                s.execute(delete(AlgorithmRating).where(AlgorithmRating.scanned_on < oldest))
        except Exception:
            log.exception("Could not save %s ratings (the scan itself is fine)", run.algo_key)
            return 0
        return len(rows)


ratings = RatingService()
