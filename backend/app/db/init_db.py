"""Create tables at startup - development convenience only.

THE PROBLEM
-----------
"Ensure the application can start without manually creating database tables."
Two ways to satisfy that:

  1. `Base.metadata.create_all()` at startup. Instant, but it cannot express
     changes: renaming a column or adding a NOT NULL field silently produces a
     schema that does not match the models.
  2. `alembic upgrade head` at startup or in a deploy step. Correct, versioned,
     reversible - but requires the migration tooling to be present.

THE DECISION
------------
Development uses (1) so `uvicorn app.main:app` just works - no setup step to forget.
Production must use (2): `AUTO_CREATE_TABLES=false`, and the deploy pipeline runs
`alembic upgrade head` (Phase 14 wires this into the container entrypoint).

`create_all()` is idempotent: it creates missing tables and never drops or alters
existing ones. That is why it is safe here and dangerous as a migration strategy.

KANNADA: ಅಭಿವೃದ್ಧಿಯಲ್ಲಿ (development) tables ತಾನಾಗಿಯೇ ಆಗುತ್ತವೆ. ಉತ್ಪಾದನೆಯಲ್ಲಿ
(production) `AUTO_CREATE_TABLES=false` ಇಡಬೇಕು ಮತ್ತು Alembic ಮುಖಾಂತರ ಬದಲಾವಣೆ
ಮಾಡಬೇಕು - ಏಕೆಂದರೆ create_all ಬದಲಾವಣೆಗಳನ್ನು ನಿರ್ವಹಿಸಲಾರದು.
"""

from __future__ import annotations

from app.core.config import settings
from app.core.logging import get_logger
from app.db.base import Base
from app.db.session import engine

logger = get_logger(__name__)


def init_db() -> None:
    """Create missing tables when allowed, otherwise log what to run."""
    if not settings.auto_create_tables:
        logger.info(
            "auto_create_tables disabled - schema is managed by Alembic "
            "(run: alembic upgrade head)"
        )
        return

    # Importing the models package registers every table on Base.metadata.
    # Without this import, create_all() would create nothing at all.
    import app.models  # noqa: F401  (side effect: registers tables)

    Base.metadata.create_all(bind=engine)
    logger.info(
        "database ready dialect=%s tables=%s",
        engine.dialect.name,
        sorted(Base.metadata.tables),
    )
