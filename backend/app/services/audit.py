"""Audit recording and reading (Phase 12).

Two rules hold this module together:

1. Recording must never break the action it describes. A failed audit insert is logged
   and swallowed - the upload already succeeded, and rolling it back to punish the
   bookkeeping would be worse than a missing row.
2. No secret ever reaches this table. Callers pass identifiers and short descriptions;
   the helper strips anything that looks like a token or password key just in case.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.audit import AuditLog
from app.models.user import User

logger = get_logger(__name__)

# Keys that must never be copied into the payload, whatever a caller passes.
_FORBIDDEN_KEYS = (
    "password",
    "password_confirm",
    "hashed_password",
    "token",
    "access_token",
    "refresh_token",
    "authorization",
    "secret",
    "api_key",
    "content",
)


def _scrub(payload: dict[str, Any] | None) -> dict[str, Any] | None:
    if not payload:
        return None
    clean: dict[str, Any] = {}
    for key, value in payload.items():
        if any(bad in key.lower() for bad in _FORBIDDEN_KEYS):
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            clean[key] = value
        elif isinstance(value, (list, tuple)) and all(
            isinstance(item, (str, int, float, bool)) for item in value
        ):
            clean[key] = list(value)
    return clean or None


def record(
    db: Session,
    *,
    action: str,
    actor: User | None = None,
    project_id: int | None = None,
    entity_type: str | None = None,
    entity_id: int | None = None,
    description: str | None = None,
    payload: dict[str, Any] | None = None,
    commit: bool = False,
) -> AuditLog | None:
    """Write one audit row. Never raises: see the module docstring."""
    try:
        entry = AuditLog(
            user_id=actor.id if actor else None,
            username=actor.username if actor else None,
            project_id=project_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            description=description,
            payload=_scrub(payload),
        )
        db.add(entry)
        if commit:
            db.commit()
        else:
            db.flush()
        return entry
    except Exception:  # pragma: no cover - defensive
        logger.exception("audit_record_failed action=%s", action)
        db.rollback()
        return None


def list_audit_logs(
    db: Session,
    *,
    project_id: int,
    limit: int = 50,
    offset: int = 0,
    action: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> tuple[list[AuditLog], int]:
    """One page of a project's history, newest first."""
    filters = [AuditLog.project_id == project_id]
    if action:
        filters.append(AuditLog.action.like(f"{action}%"))
    if since is not None:
        filters.append(AuditLog.timestamp >= since)
    if until is not None:
        filters.append(AuditLog.timestamp <= until)

    page = (
        select(AuditLog)
        .where(*filters)
        .order_by(AuditLog.timestamp.desc(), AuditLog.id.desc())
        .limit(limit)
        .offset(offset)
    )
    total = db.scalar(select(func.count()).select_from(AuditLog).where(*filters)) or 0
    return list(db.scalars(page).all()), total
