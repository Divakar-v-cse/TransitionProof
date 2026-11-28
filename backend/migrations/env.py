"""Alembic environment: how migrations find the database and the models.

TWO THINGS THIS FILE MUST GET RIGHT

1. **The URL comes from the application settings**, never from `alembic.ini`.
   A database password in a committed INI file is the same mistake as a password
   in source code. `alembic.ini` therefore has `sqlalchemy.url` left empty, and
   this file asks `settings.database_url` - which reads `.env` locally and real
   environment variables in Docker/CI.

2. **`target_metadata` must contain every model.** `import app.models` is what
   registers the tables on `Base.metadata`. Without it, autogenerate sees an empty
   metadata object and proposes to DROP every table.

KANNADA: Alembic ಗೆ database ಎಲ್ಲಿದೆ ಮತ್ತು ಯಾವ tables ಇವೆ ಎಂದು ಇಲ್ಲಿ ತಿಳಿಸುತ್ತೇವೆ.
URL ಅನ್ನು `.env` ನಿಂದ ಓದುತ್ತೇವೆ - alembic.ini ನಲ್ಲಿ ಗುಪ್ತಪದ ಬರೆಯುವುದಿಲ್ಲ.
"""

from __future__ import annotations

import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import engine_from_config, pool

# Make `import app...` work no matter where alembic is invoked from.
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import app.models  # noqa: F401  - registers every table on Base.metadata
from app.core.config import settings
from app.db.base import Base
from app.db.types import UTCDateTime

config = context.config

# Feed the runtime URL into Alembic's config object. `%` is escaped because
# ConfigParser treats it as interpolation syntax, and passwords contain it.
config.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def render_item(type_: str, obj: object, autogen_context: object) -> str | bool:
    """Teach autogenerate how to write our custom column type.

    Without this hook Alembic emits `app.db.types.UTCDateTime(...)` but never adds
    the import, so the migration fails with NameError the first time it runs. This
    hook writes `UTCDateTime()` and registers the import itself.

    Returning False means "I have nothing special to say, use the default".
    """
    if type_ == "type" and isinstance(obj, UTCDateTime):
        autogen_context.imports.add("from app.db.types import UTCDateTime")  # type: ignore[attr-defined]
        return "UTCDateTime()"
    return False


def run_migrations_offline() -> None:
    """Emit SQL to stdout without connecting (used to review a change in a PR)."""
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Connect and apply migrations."""
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            # These two make autogenerate catch real drift instead of ignoring it.
            compare_type=True,
            compare_server_default=True,
            render_item=render_item,
            # SQLite cannot ALTER most things; batch mode rewrites the table.
            render_as_batch=settings.is_sqlite,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

