"""
Database access (SQLAlchemy). Ready for features to use; nothing uses it yet.

Where data lives is chosen by DATABASE_URL:
    sqlite:///web/.data/slaptop.db            (default) a local file, zero setup
    postgresql+psycopg://user:pw@host/db      AWS RDS / Aurora Postgres (psycopg is in
                                              cloud/requirements.txt; postgres://... works too)

How a feature uses it:

    # backend/features/watchlist/models.py
    from backend.core.db import Base
    from sqlalchemy.orm import Mapped, mapped_column

    class WatchlistItem(Base):
        __tablename__ = "watchlist_items"
        id: Mapped[int] = mapped_column(primary_key=True)
        symbol: Mapped[str]

    # backend/features/watchlist/api.py
    from fastapi import Depends
    from backend.core.db import get_session

    @router.get("/watchlist")
    def items(session = Depends(get_session)):
        return session.query(WatchlistItem).all()

Any feature with a models.py is imported at startup, and its tables are created
if missing (init_db). create_all() only adds missing tables; once a deployed table's
columns need to change, add Alembic migrations (one migrations folder, run on deploy).
"""
from __future__ import annotations

import importlib
import logging
from pathlib import Path
from typing import Iterator

from sqlalchemy import create_engine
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


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one session per request, closed afterwards."""
    engine()
    session = _SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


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
