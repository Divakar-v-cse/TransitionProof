"""Application logging configuration.

WHY THIS FILE EXISTS
--------------------
`print()` is not acceptable in a real service: output is unstructured, it
cannot be filtered by severity, and it disappears when the terminal closes.
Structured logging gives us:

  * one consistent format on the console and in a file;
  * severity levels (DEBUG < INFO < WARNING < ERROR < CRITICAL);
  * rotating log files that do not grow without limit;
  * log lines that CloudWatch can ingest in Phase 15.

USAGE
-----
    from app.core.logging import get_logger
    logger = get_logger(__name__)
    logger.info("evidence uploaded", extra={"evidence_id": 42})

KANNADA (ಕನ್ನಡ): logging ಎಂದರೆ ಅಪ್ಲಿಕೇಶನ್ ಏನು ಮಾಡುತ್ತಿದೆ ಎಂಬುದನ್ನು
ದಾಖಲಿಸಿಡುವ ವ್ಯವಸ್ಥೆ. ಯಾವ ಸಮಯದಲ್ಲಿ ಏನು ತಪ್ಪಾಯಿತು ಎಂದು ನಂತರ ನೋಡಲು ಸಹಾಯ ಮಾಡುತ್ತದೆ.
"""

from __future__ import annotations

import logging
import logging.handlers
import sys
from pathlib import Path

from app.core.config import BACKEND_DIR, settings

LOG_DIR: Path = BACKEND_DIR / "logs"
LOG_FILE: Path = LOG_DIR / "transitionproof.log"

_LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

# Third-party loggers that are too noisy during development.
_NOISY_LOGGERS = ("uvicorn.access", "sqlalchemy.engine")


def configure_logging() -> None:
    """Attach console + rotating-file handlers to the root logger.

    Called exactly once during application startup.
    """
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    level = getattr(logging, settings.log_level.upper(), logging.INFO)

    root = logging.getLogger()
    root.setLevel(level)

    # Remove handlers from a previous call so reloads do not duplicate lines.
    for handler in list(root.handlers):
        root.removeHandler(handler)

    formatter = logging.Formatter(fmt=_LOG_FORMAT, datefmt=_DATE_FORMAT)

    console = logging.StreamHandler(stream=sys.stdout)
    console.setFormatter(formatter)
    root.addHandler(console)

    # 5 MB per file, keep 5 old files -> at most ~25 MB of logs on disk.
    file_handler = logging.handlers.RotatingFileHandler(
        LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    if not settings.debug:
        # In production, silence per-request access logs; CloudWatch keeps
        # the application-level lines that actually matter.
        for name in _NOISY_LOGGERS:
            logging.getLogger(name).setLevel(logging.WARNING)

    logging.getLogger(__name__).debug("Logging configured (level=%s)", settings.log_level)


def get_logger(name: str) -> logging.Logger:
    """Return a module-scoped logger. Always pass `__name__`."""
    return logging.getLogger(name)
