"""Backup verification state and backup alerts.

Rules (all deterministic):
  missing_backup     - no backup record for a production source resource that needs one
  backup_failed      - latest backup has status failed or missing
  backup_unverified  - latest backup has no verified SHA-256 checksum
  restore_not_tested - latest backup was never restored as a test
  backup_stale       - latest backup is older than STALE_AFTER_DAYS days
"""

from __future__ import annotations

from datetime import datetime, timedelta

from app.core.migration_enums import BACKUP_REQUIRED_TYPES, BackupStatus
from app.core.time import utcnow
from app.models.migration import MigrationBackup

STALE_AFTER_DAYS = 7


def _value(item: object) -> str:
    return item.value if hasattr(item, "value") else str(item)


def needs_backup(resource) -> bool:
    return (
        _value(resource.side) == "source"
        and _value(resource.environment) == "production"
        and _value(resource.resource_type) in BACKUP_REQUIRED_TYPES
    )


def latest_backup(resource_id: int, backups: list) -> MigrationBackup | None:
    related = [backup for backup in backups if backup.resource_id == resource_id]
    if not related:
        return None
    return max(related, key=lambda backup: (backup.taken_at or backup.created_at))


def backup_alerts(resources: list, backups: list, now: datetime | None = None) -> list[dict]:
    moment = now or utcnow()
    alerts: list[dict] = []
    for resource in resources:
        if not needs_backup(resource):
            continue
        latest = latest_backup(resource.id, backups)
        if latest is None:
            alerts.append(
                {
                    "code": "missing_backup",
                    "severity": "critical"
                    if _value(resource.resource_type) in {"database", "storage"}
                    else "high",
                    "resource_id": resource.id,
                    "resource_name": resource.name,
                    "message": "No backup record exists for this production resource.",
                }
            )
            continue
        status = _value(latest.status)
        if status in {BackupStatus.FAILED.value, BackupStatus.MISSING.value}:
            alerts.append(
                {
                    "code": "backup_failed",
                    "severity": "critical"
                    if _value(resource.resource_type) in {"database", "storage"}
                    else "high",
                    "resource_id": resource.id,
                    "resource_name": resource.name,
                    "message": f"Latest backup '{latest.backup_name}' has status {status}.",
                }
            )
            continue
        if status == BackupStatus.UNVERIFIED.value or latest.verified_at is None or not latest.checksum_sha256:
            alerts.append(
                {
                    "code": "backup_unverified",
                    "severity": "medium",
                    "resource_id": resource.id,
                    "resource_name": resource.name,
                    "message": "Latest backup has no verified SHA-256 checksum.",
                }
            )
        if not latest.restore_tested:
            alerts.append(
                {
                    "code": "restore_not_tested",
                    "severity": "medium",
                    "resource_id": resource.id,
                    "resource_name": resource.name,
                    "message": "Latest backup has never been restore-tested.",
                }
            )
        taken = latest.taken_at
        if taken is not None:
            if taken.tzinfo is None and moment.tzinfo is not None:
                taken = taken.replace(tzinfo=moment.tzinfo)
            if moment - taken > timedelta(days=STALE_AFTER_DAYS):
                alerts.append(
                    {
                        "code": "backup_stale",
                        "severity": "medium",
                        "resource_id": resource.id,
                        "resource_name": resource.name,
                        "message": f"Latest backup is older than {STALE_AFTER_DAYS} days.",
                    }
                )
    return alerts


def backup_verification_status(resources: list, backups: list, now: datetime | None = None) -> dict:
    """Per-resource state summary used by the dashboard and the executive report."""
    verified = unverified = missing_or_failed = 0
    for resource in resources:
        if not needs_backup(resource):
            continue
        latest = latest_backup(resource.id, backups)
        if latest is None or _value(latest.status) in {
            BackupStatus.FAILED.value,
            BackupStatus.MISSING.value,
        }:
            missing_or_failed += 1
        elif (
            _value(latest.status) == BackupStatus.VALID.value
            and latest.verified_at is not None
            and latest.checksum_sha256
        ):
            verified += 1
        else:
            unverified += 1
    return {
        "verified": verified,
        "unverified": unverified,
        "missing_or_failed": missing_or_failed,
        "total": verified + unverified + missing_or_failed,
    }


def normalise_checksum(value: str | None) -> str:
    """Lower-case hex SHA-256 or an empty string when the value is not one."""
    text = (value or "").strip().lower()
    if len(text) != 64 or any(character not in "0123456789abcdef" for character in text):
        return ""
    return text
