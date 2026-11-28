"""Database engine, session factory and the FastAPI session dependency.

WHY THIS FILE EXISTS
--------------------
Three different things are easy to confuse:

  * **Engine** - the connection pool for one database URL. Create ONE per process.
  * **Session** - a short-lived unit of work (a transaction). Create one PER REQUEST.
  * **Connection** - a single socket from the pool. The session borrows one.

Creating an engine per request exhausts connections. Reusing one session across
requests leaks state and stale data between users. This module encodes the correct
pattern once.

KANNADA: Engine = ಒಂದು database ಗೆ ಇರುವ connection pool (ಪ್ರಕ್ರಿಯೆಗೆ ಒಂದೇ).
Session = ಒಂದು request ನ ಕೆಲಸ (ಪ್ರತಿ request ಗೆ ಹೊಸದು). ಇವೆರಡನ್ನು ಬೆರೆಸಬಾರದು.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

logger = logging.getLogger(__name__)


@event.listens_for(Engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection: object, _connection_record: object) -> None:
    """Turn ON foreign-key enforcement for SQLite - Phase 5.

    SQLite accepts FOREIGN KEY clauses but **ignores them by default**, per
    connection. That means `owner_id = 999` (no such user) would be stored happily
    and only blow up much later, in a report. PostgreSQL enforces them always, so
    without this pragma the development database is more forgiving than
    production - the worst possible difference between environments.

    Registered on the `Engine` class, so every engine in the process gets it,
    including the per-test engines in `tests/conftest.py`.

    KANNADA: SQLite ನಲ್ಲಿ foreign key ಬರೆದರೂ ಅದನ್ನು default ಆಗಿ ಪರಿಶೀಲಿಸುವುದಿಲ್ಲ.
    ಈ ಒಂದು ಸಾಲು ಅದನ್ನು ಆನ್ ಮಾಡುತ್ತದೆ - ಇಲ್ಲದಿದ್ದರೆ dev ನಲ್ಲಿ ತಪ್ಪು ಡೇಟಾ ಸೇರಿ,
    production ನಲ್ಲಿ ಮಾತ್ರ error ಬರುತ್ತದೆ.
    """
    if dbapi_connection.__class__.__module__.startswith("sqlite3"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def _connect_args() -> dict[str, object]:
    """Engine options that depend on the database dialect.

    SQLite refuses to share a connection across threads unless
    `check_same_thread=False`. FastAPI runs sync endpoints in a thread pool, so
    without this flag every request could fail with
    "SQLite objects created in a thread can only be used in that same thread".

    PostgreSQL needs no such flag, so the dict stays empty there.
    """
    if settings.is_sqlite:
        return {"check_same_thread": False}
    return {}


# One engine per process. `pool_pre_ping` costs one cheap round trip and rescues
# the app from stale connections after a database restart or a network blip.
engine: Engine = create_engine(
    settings.database_url,
    echo=settings.sql_echo,
    pool_pre_ping=True,
    connect_args=_connect_args(),
)

# `expire_on_commit=False` keeps loaded attributes usable after commit, so a
# response model can read `project.id` and `created_at` without triggering a new
# SELECT (or failing after the session closes).
SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, always closed.

    `yield` makes this a generator dependency: FastAPI runs the code before
    `yield`, injects the session into the endpoint, then resumes here after the
    response is produced. The `finally` block is the guarantee that a session is
    returned to the pool even when the endpoint raised.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def dispose_engine() -> None:
    """Close every pooled connection. Called on application shutdown."""
    engine.dispose()
    logger.debug("database engine disposed")
