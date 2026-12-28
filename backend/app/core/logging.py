"""Application logging configuration.

WHY THIS FILE EXISTS
--------------------
`print()` is not acceptable in a real service: output is unstructured, it
cannot be filtered by severity, and it disappears when the terminal closes.
Structured logging gives us:

  * one consistent format on the console and in a file;
  * severity levels (DEBUG < INFO < WARNING < ERROR < CRITICAL);
  * a request id on every line, so "it failed at 14:32" can be traced to one request;
  * the user id and project id on lines where they are known;
  * rotating log files with a configurable size AND a configurable age limit;
  * log lines that CloudWatch can ingest in Phase 15 (JSON format);
  * redaction: passwords, JWTs, API keys and connection strings never reach a line.

THE FOUR PIECES
---------------
1. CONTEXT (`log_context`, `bind_log_context`) - values that belong to the current
   request: `request_id`, `user_id`, `project_id`. Stored in a `ContextVar`.
2. FILTER (`LogContextFilter`) - copies those values onto every `LogRecord`, so a
   formatter can print them without every call site passing them again.
3. FORMATTERS (`TextFormatter`, `JsonFormatter`) - human-readable text for a terminal,
   one JSON object per line for a log shipper. Both redact the final string.
4. HANDLERS - rotating file (bounded by size and by age) and stdout.

WHY THE CONTEXT IS A MUTABLE DICT INSIDE THE CONTEXTVAR
-------------------------------------------------------
FastAPI runs `def` dependencies (like `get_current_user`) in a worker thread using a
*copy* of the current context. `ContextVar.set()` inside that thread only changes the
thread's copy, so an id bound there would vanish before the middleware writes the
access line. A copied context still points at the *same dict object*, so mutating the
dict in place is visible to the request task. `bind_log_context` therefore mutates;
`log_context` creates a fresh dict per request and resets the token afterwards, so
nothing leaks from one request into the next.

WHAT IS NEVER LOGGED
--------------------
Passwords, password hashes, JWTs, API keys, authorization headers and the *contents*
of uploaded evidence. Evidence logging records metadata only - id, size, category,
checksum status - never bytes or extracted text. Redaction here is the second line of
defence, not a licence to log secrets.

KANNADA (ಕನ್ನಡ): logging ಎಂದರೆ ಅಪ್ಲಿಕೇಶನ್ ಏನು ಮಾಡುತ್ತಿದೆ ಎಂಬುದನ್ನು ದಾಖಲಿಸಿಡುವ
ವ್ಯವಸ್ಥೆ. ಪ್ರತಿ request ಗೆ ಒಂದು id, ಯಾರು ಕೇಳಿದರು (user id), ಯಾವ project (project id) -
ಇವು ಪ್ರತಿ ಸಾಲಿನಲ್ಲೂ ಇರುತ್ತವೆ. ಗುಪ್ತಪದ, JWT ಟೋಕನ್, ಕೀಗಳು ಎಂದಿಗೂ ಲಾಗ್ ಗೆ ಬರುವುದಿಲ್ಲ;
ಬಂದರೂ redaction ಅವನ್ನು ತಡೆದು [REDACTED] ಎಂದು ಬರೆಯುತ್ತದೆ. ಫೈಲ್ ಗಾತ್ರ ಮತ್ತು ದಿನಗಳ
ಮಿತಿ ಎರಡೂ ಸೆಟ್ಟಿಂಗ್ಸ್ ನಿಂದ ಬದಲಾಯಿಸಬಹುದು.

USAGE
-----
    from app.core.logging import get_logger, bind_log_context
    logger = get_logger(__name__)
    bind_log_context(project_id=42)
    logger.info("evidence uploaded", extra={"evidence_id": 7})
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import re
import sys
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.core.config import settings

# ---------------------------------------------------------------------------
# Names kept for backwards compatibility with earlier phases.
# ---------------------------------------------------------------------------
LOG_DIR: Path = settings.absolute_log_dir
LOG_FILE: Path = LOG_DIR / "transitionproof.log"

_LOG_FORMAT = (
    "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
    " | request_id=%(request_id)s user_id=%(user_id)s project_id=%(project_id)s"
)
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

# Third-party loggers that are too noisy during development.
_NOISY_LOGGERS = ("uvicorn.access", "sqlalchemy.engine")

# Fields the context filter fills in when the caller did not pass them explicitly.
_CONTEXT_FIELDS = ("request_id", "user_id", "project_id")
_MISSING = "-"

# Attribute names every LogRecord already has; anything else is an `extra`.
_STANDARD_RECORD_ATTRS = frozenset(logging.makeLogRecord({}).__dict__) | {
    "message",
    "asctime",
    *_CONTEXT_FIELDS,
}


# ---------------------------------------------------------------------------
# 1. Request-scoped context
# ---------------------------------------------------------------------------
_context: ContextVar[dict[str, str] | None] = ContextVar(
    "transitionproof_log_context", default=None
)


def bind_log_context(**values: object) -> None:
    """Add values to the context of the current request.

    A no-op outside a `log_context` scope (a CLI script or a bare unit test has no
    request to attach to). Values that are `None` are ignored so a caller can pass
    an optional id without an `if`.
    """
    current = _context.get()
    if current is None:
        return
    for key, value in values.items():
        if value is not None:
            current[key] = str(value)


def current_log_context() -> dict[str, str]:
    """Return a copy of the log context (for tests and for diagnostics)."""
    current = _context.get()
    return dict(current) if current else {}


@contextmanager
def log_context(**values: object) -> Iterator[dict[str, str]]:
    """Open a fresh logging context for the duration of the `with` block.

    A brand-new dict each time is what prevents leakage between requests. The token
    reset in `finally` restores whatever context surrounded the block.
    """
    fresh = {key: str(value) for key, value in values.items() if value is not None}
    token = _context.set(fresh)
    try:
        yield fresh
    finally:
        _context.reset(token)


# ---------------------------------------------------------------------------
# 2. Redaction
# ---------------------------------------------------------------------------
REDACTED = "[REDACTED]"

# Keys (in `extra`, or the name part of a `key=value` pair) whose value is secret.
_SENSITIVE_KEY = re.compile(
    r"(?i)^(password|passwd|pwd|passphrase|password_hash|hashed_password|secret|secret_key"
    r"|client_secret|token|access_token|refresh_token|jwt|api[_-]?key|apikey|x-api-key"
    r"|access[_-]?key|private[_-]?key|authorization|credential|credentials|cookie"
    r"|set-cookie)$"
)

# `-----BEGIN ... PRIVATE KEY----- ... -----END ... PRIVATE KEY-----`
_PRIVATE_KEY_BLOCK = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.DOTALL
)
# `scheme://user:password@host` - only the password part is replaced.
_URL_CREDENTIALS = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://[^:/\s@]+:)([^@\s]+)(@)")
# `Bearer eyJ...` / `Basic dXNlcjpwYXNz` anywhere in the text.
_AUTH_SCHEME = re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{8,}")
# A JSON Web Token: three base64url segments, the header always starts with `eyJ`.
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\b")
# AWS access key ids.
_AWS_KEY = re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")
# `password=...`, `Authorization: Bearer ...`, `"api_key": "..."` and friends.
_KEY_VALUE = re.compile(
    r"(?i)\b(password|passwd|pwd|passphrase|secret|secret_key|client_secret|token"
    r"|access_token|refresh_token|api[_-]?key|apikey|x-api-key|authorization|private_key"
    r"|credentials?)\b"
    r"(\s*[=:]\s*)"
    r"((?:(?:Bearer|Basic)\s+)?(?:\"[^\"]*\"|'[^']*'|\[[^\]]*\]|[^\s,;]+))"
)


def redact(text: str) -> str:
    """Return `text` with secrets replaced by a placeholder.

    Order matters and is asserted by the tests:

    1. private-key blocks (multi-line, would otherwise break the line-based rules);
    2. credentials embedded in a URL (``postgresql://user:pw@host``);
    3. `Bearer <token>` / `Basic <token>`;
    4. JWTs;
    5. AWS access key ids;
    6. `key=value` / `key: value` pairs, including a `Bearer` prefix inside the value.

    The replacement is a plain token with no brackets of its own, so running the
    function twice is a no-op (idempotent) - important because two handlers may both
    format the same record.
    """
    if not text:
        return text

    text = _PRIVATE_KEY_BLOCK.sub("[REDACTED_PRIVATE_KEY]", text)
    text = _URL_CREDENTIALS.sub(lambda m: f"{m.group(1)}{REDACTED}{m.group(3)}", text)
    text = _AUTH_SCHEME.sub(lambda m: f"{m.group(1)} {REDACTED}", text)
    text = _JWT.sub("[REDACTED_JWT]", text)
    text = _AWS_KEY.sub("[REDACTED_AWS_KEY]", text)
    text = _KEY_VALUE.sub(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}", text)
    return text


def _redact_value(key: str, value: Any) -> Any:
    """Redact one structured value: by key name, then by content, recursively."""
    if _SENSITIVE_KEY.match(key):
        return REDACTED
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, Mapping):
        return {k: _redact_value(str(k), v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact_value(key, item) for item in value]
    return value


# ---------------------------------------------------------------------------
# 3. Filter and formatters
# ---------------------------------------------------------------------------
class LogContextFilter(logging.Filter):
    """Attach request_id / user_id / project_id to every record.

    A value passed explicitly through `extra={"user_id": 7}` wins over the context,
    so a background job that fans out per user can still say which user it means.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        context = _context.get() or {}
        for field in _CONTEXT_FIELDS:
            if not hasattr(record, field):
                setattr(record, field, context.get(field, _MISSING))
        return True


class TextFormatter(logging.Formatter):
    """The line format a human reads in a terminal or a file. Redacted."""

    def __init__(self) -> None:
        super().__init__(fmt=_LOG_FORMAT, datefmt=_DATE_FORMAT)

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


class JsonFormatter(logging.Formatter):
    """One JSON object per line - the shape CloudWatch Logs Insights queries.

    Unknown `extra` keys are included as top-level fields, with sensitive names
    dropped and string values redacted, so `logger.info("x", extra={"evidence_id": 7})`
    becomes searchable as `evidence_id = 7` without a second logging call.
    """

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "message": redact(record.getMessage()),
            "request_id": getattr(record, "request_id", _MISSING),
            "user_id": getattr(record, "user_id", _MISSING),
            "project_id": getattr(record, "project_id", _MISSING),
        }

        for key, value in record.__dict__.items():
            if key in _STANDARD_RECORD_ATTRS or key in payload:
                continue
            payload[key] = _redact_value(key, value)

        if record.exc_info:
            payload["exception"] = redact(self.formatException(record.exc_info))
        if record.stack_info:
            payload["stack"] = redact(self.formatStack(record.stack_info))

        return json.dumps(payload, ensure_ascii=False, default=str)


def _build_formatter() -> logging.Formatter:
    """Pick the formatter from `LOG_FORMAT`; anything unknown means text."""
    if settings.log_format.strip().lower() == "json":
        return JsonFormatter()
    return TextFormatter()


# ---------------------------------------------------------------------------
# 4. Retention
# ---------------------------------------------------------------------------
def prune_expired_logs(
    directory: Path,
    retention_days: int,
    *,
    now: datetime | None = None,
) -> list[Path]:
    """Delete log files in `directory` whose last write is older than the limit.

    Rotation caps the *size* of the log set (`LOG_MAX_BYTES` x `LOG_BACKUP_COUNT`).
    Age is the other half of retention: a service that logs little would otherwise keep
    a file containing year-old events forever. `retention_days <= 0` disables the age
    limit and returns an empty list.

    Only `*.log*` files directly inside the directory are considered, so this can never
    walk into unrelated folders. A file that cannot be stat-ed or removed (locked by
    another process) is skipped rather than failing startup.
    """
    if retention_days <= 0 or not directory.is_dir():
        return []

    cutoff = (now or datetime.now(UTC)).timestamp() - retention_days * 86_400
    removed: list[Path] = []
    for path in sorted(directory.glob("*.log*")):
        try:
            if path.is_file() and path.stat().st_mtime < cutoff:
                path.unlink()
                removed.append(path)
        except OSError:  # pragma: no cover - depends on the host filesystem
            continue
    return removed


# ---------------------------------------------------------------------------
# Configure
# ---------------------------------------------------------------------------
def configure_logging() -> None:
    """Attach console + rotating-file handlers to the root logger.

    Called once during application startup, and again by tests that want a different
    directory or format. Safe to call repeatedly: previous handlers are closed and
    removed first, so lines are never duplicated.
    """
    directory = settings.absolute_log_dir
    directory.mkdir(parents=True, exist_ok=True)

    level = getattr(logging, settings.log_level.upper(), logging.INFO)

    root = logging.getLogger()
    root.setLevel(level)

    for handler in list(root.handlers):
        root.removeHandler(handler)
        # A handler whose stream is already closed is not an error: we are replacing it.
        with suppress(Exception):
            handler.close()

    formatter = _build_formatter()
    context_filter = LogContextFilter()

    console = logging.StreamHandler(stream=sys.stdout)
    console.setFormatter(formatter)
    console.addFilter(context_filter)
    root.addHandler(console)

    if settings.log_to_file:
        # Size-limited rotation: at most LOG_MAX_BYTES x (LOG_BACKUP_COUNT + 1) on disk.
        file_handler = logging.handlers.RotatingFileHandler(
            directory / "transitionproof.log",
            maxBytes=settings.log_max_bytes,
            backupCount=settings.log_backup_count,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        file_handler.addFilter(context_filter)
        root.addHandler(file_handler)

    # Age limit on top of the size limit.
    prune_expired_logs(directory, settings.log_retention_days)

    if not settings.debug:
        # In production, silence per-request access logs; CloudWatch keeps
        # the application-level lines that actually matter.
        for name in _NOISY_LOGGERS:
            logging.getLogger(name).setLevel(logging.WARNING)

    logging.getLogger(__name__).debug(
        "Logging configured (level=%s format=%s dir=%s file=%s retention_days=%s)",
        settings.log_level,
        settings.log_format,
        directory,
        settings.log_to_file,
        settings.log_retention_days,
    )


def get_logger(name: str) -> logging.Logger:
    """Return a module-scoped logger. Always pass `__name__`."""
    return logging.getLogger(name)
