"""Health reporting service.

WHY THIS FILE EXISTS
--------------------
A health endpoint must not be a hard-coded `{"status": "ok"}`. That tells a load
balancer nothing and lies when something is actually wrong.

This service collects *facts* about the running process - configuration present,
storage writable, database not configured yet - and derives the verdict from
them. The routers stay thin: they only translate the report into a status code.

WHY IT LIVES IN services/ AND NOT IN THE ROUTER
Because Phase 3 will add "database reachable", Phase 6 "storage writable with a
real write", and Phase 15 "AWS dependency reachable". All of that is business
logic, and all of it must be unit-testable without HTTP.

KANNADA: health endpoint ಕೇವಲ "ok" ಎಂದು ಸುಳ್ಳು ಹೇಳಬಾರದು. ನಿಜವಾದ ಮಾಹಿತಿ
ಸಂಗ್ರಹಿಸಿ (config ಇದೆಯೇ, storage ಬರೆಯಬಹುದೇ, database ಸಿದ್ಧವೇ) ನಂತರ ತೀರ್ಮಾನ
ಕೊಡಬೇಕು.
"""

from __future__ import annotations

import os
import time
from datetime import UTC, datetime

from sqlalchemy import text

from app.core.config import settings
from app.core.logging import get_logger
from app.db.session import engine
from app.schemas.common import HealthCheckItem, HealthReport

logger = get_logger(__name__)

# Monotonic clock: immune to system time changes, correct for measuring elapsed
# time. (datetime is for humans, monotonic is for durations.)
_STARTED_AT = time.monotonic()

# The value shipped in .env.example. Seeing it in production is a real problem.
_PLACEHOLDER_SECRET = "dev-only-insecure-key-change-me"


def uptime_seconds() -> float:
    """Seconds since this process imported the service."""
    return round(time.monotonic() - _STARTED_AT, 3)


def _check_application() -> HealthCheckItem:
    return HealthCheckItem(
        name="application",
        status="ok",
        detail=f"{settings.app_name} is serving requests",
    )


def _check_configuration() -> HealthCheckItem:
    """Is the configuration usable for this environment?

    In development a placeholder secret is acceptable (it is a local-only app).
    In production it is a security failure, so the status becomes degraded.
    """
    placeholder = settings.secret_key == _PLACEHOLDER_SECRET
    if placeholder and settings.is_production:
        return HealthCheckItem(
            name="configuration",
            status="degraded",
            detail="SECRET_KEY is still the development placeholder in production",
        )
    return HealthCheckItem(
        name="configuration",
        status="ok",
        detail="settings loaded from environment"
        + (" (development placeholder secret - fine locally)" if placeholder else ""),
    )


def _check_storage() -> HealthCheckItem:
    """Verify the configured storage backend is usable.

    Two backends, two questions:

      * local - does the evidence folder exist and can this process write to it?
        `os.access` is a cheap permission check. It can lie on network shares, which
        is why check_setup.py performs a real write; a health probe must stay fast,
        so we accept the cheap check here and keep the real write for startup.
      * s3 - does `HeadBucket` answer? A bucket name in the settings proves nothing
        about reachability, and reporting "ok" without a call would be the kind of
        hard-coded health check this module was written to avoid. A failure is
        reported as `degraded` with the exception class only - never the bucket
        policy or a credential in the message.
    """
    if settings.uses_s3:
        try:
            from app.services.s3_storage import build_s3_storage

            build_s3_storage().check()
        except Exception as exc:  # noqa: BLE001 - any failure means "not usable"
            logger.warning("s3 health check failed: %s", exc.__class__.__name__)
            return HealthCheckItem(
                name="storage",
                status="degraded",
                detail=f"s3 bucket not reachable: {exc.__class__.__name__}",
            )
        return HealthCheckItem(
            name="storage",
            status="ok",
            detail=f"s3 bucket reachable ({settings.s3_bucket})",
        )

    target = settings.absolute_storage_dir
    if not target.exists():
        return HealthCheckItem(
            name="storage",
            status="degraded",
            detail=f"evidence directory missing: {target}",
        )
    if not os.access(target, os.W_OK):
        return HealthCheckItem(
            name="storage",
            status="degraded",
            detail=f"evidence directory not writable: {target}",
        )
    return HealthCheckItem(
        name="storage", status="ok", detail="evidence directory is writable"
    )


def _check_database() -> HealthCheckItem:
    """Round-trip `SELECT 1` - the cheapest proof that the database answers.

    Why not "the engine object exists"? Because constructing an engine never
    connects. The object can be perfectly healthy while the database is gone, which
    is exactly the lie a health endpoint must not tell.

    Failure returns `degraded` instead of raising: a probe that throws is
    indistinguishable from a crashed process, and the load balancer learns nothing.
    """
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001 - driver errors vary per dialect
        logger.warning("database health check failed: %s", exc.__class__.__name__)
        return HealthCheckItem(
            name="database",
            status="degraded",
            detail=f"database check failed: {exc.__class__.__name__}",
        )

    return HealthCheckItem(
        name="database",
        status="ok",
        detail=f"connection ok (dialect={engine.dialect.name})",
    )


def build_health_report() -> HealthReport:
    """Collect all checks and derive the overall verdict (pure, testable)."""
    checks = [
        _check_application(),
        _check_configuration(),
        _check_storage(),
        _check_database(),
    ]
    # not_configured does not make the service unhealthy; degraded does.
    healthy = all(check.status != "degraded" for check in checks)

    return HealthReport(
        status="ok" if healthy else "degraded",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        uptime_seconds=uptime_seconds(),
        checks=checks,
        timestamp=datetime.now(UTC),
    )
