"""
Database access (SQLAlchemy): the one entry point every feature's tables go through.

Where data lives is chosen by DATABASE_URL:
    sqlite:///web/.data/slaptop.db            (default) a local file, zero setup
    postgresql+psycopg://user:pw@host/db      AWS RDS / Aurora Postgres (psycopg is in
                                              cloud/requirements.txt; postgres://... works too)

How a feature uses it (only its services do: routes never touch the database):

    # backend/features/watchlist/models.py
    from backend.core.db import Base
    from sqlalchemy.orm import Mapped, mapped_column

    class WatchlistItem(Base):
        __tablename__ = "watchlist_items"
        id: Mapped[int] = mapped_column(primary_key=True)
        symbol: Mapped[str]

    # backend/features/watchlist/service.py
    from backend.core import db

    class WatchlistService:
        def items(self) -> List[str]:
            with db.session() as s:
                return list(s.scalars(select(WatchlistItem.symbol)))

Any feature with a models.py is imported at startup (and before scheduled jobs run,
server/warm.py), and its tables are created if missing (init_db). create_all() only adds missing
tables; once a deployed table's columns need to change, add Alembic migrations (one migrations
folder, run on deploy).
"""
from __future__ import annotations

import importlib
import logging
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, List, Sequence

from sqlalchemy import create_engine
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from ..settings import get_settings

log = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """Parent class for every table in every feature."""


_engine = None
_SessionLocal = None

# Short URL forms that AWS consoles and secrets often hand out -> the driver this app installs.
_URL_ALIASES = {"postgres://": "postgresql+psycopg://", "postgresql://": "postgresql+psycopg://"}


def normalize_url(url: str) -> str:
    """postgres://... (as RDS / Secrets Manager often give it) -> postgresql+psycopg://..."""
    for short, full in _URL_ALIASES.items():
        if url.startswith(short):
            return full + url[len(short):]
    return url


def engine():
    """Created on first use, so the app starts fine even with no database."""
    global _engine, _SessionLocal
    if _engine is None:
        url = normalize_url(get_settings().database_url)
        if url.startswith("sqlite:///"):
            Path(url.replace("sqlite:///", "")).parent.mkdir(parents=True, exist_ok=True)
        _engine = create_engine(url, pool_pre_ping=True, future=True)
        _SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine


def reset() -> None:
    """Dispose of the engine (the next use re-reads DATABASE_URL). For tests and reconfiguration."""
    global _engine, _SessionLocal
    if _engine is not None:
        _engine.dispose()
    _engine = _SessionLocal = None


@contextmanager
def session() -> Iterator[Session]:
    """A session that commits at the end of the block (rolls back on error) and always closes."""
    engine()
    with _SessionLocal() as s, s.begin():
        yield s


# Each database's INSERT ... ON CONFLICT DO UPDATE.
_INSERTS = {"sqlite": sqlite.insert, "postgresql": postgresql.insert}
UPSERT_ROWS = 1000      # rows per statement: databases cap the values in one statement
                        # (SQLite 32,766, Postgres 65,535), so 1,000 rows leave room for 30 columns


def upsert(s: Session, model, rows: List[dict], key: Sequence[str]) -> None:
    """
    Insert rows; a row whose `key` columns match an existing row (a unique constraint) replaces
    its other columns instead. Each statement does this atomically, so concurrent writers never
    race; rows go UPSERT_ROWS at a time, in the caller's one transaction.
    """
    insert = _INSERTS[s.get_bind().dialect.name]
    for start in range(0, len(rows), UPSERT_ROWS):
        stmt = insert(model).values(rows[start:start + UPSERT_ROWS])
        s.execute(stmt.on_conflict_do_update(index_elements=list(key),
                                             set_={c: stmt.excluded[c] for c in rows[0] if c not in key}))


def init_db(features) -> None:
    """
    Import each feature's models.py (if it has one) and create missing tables. Runs at startup
    in every server process, which is safe because create_all only adds what's missing. Once a
    table holds real data, changes to it go through Alembic migrations run as a deploy step
    (once, before the new version starts), not here: several processes migrating at once race.
    """
    has_models = False
    for f in features:
        if (f.package_dir / "models.py").exists():
            importlib.import_module(f"{f.module}.models")
            has_models = True
    if has_models:
        Base.metadata.create_all(engine())
        log.info("Database ready: %d tables", len(Base.metadata.tables))
