"""Configuration snapshot + drift service (Phase 8).

IDEMPOTENCE, AND WHY IT IS NOT "DELETE AND RECREATE"
----------------------------------------------------
Re-running detection is normal: a snapshot was corrected, or a fix is being checked.
Deleting last run's records would destroy the history this product exists to keep - and
would silently drop a human's ACKNOWLEDGED decision. So a run:

  * writes a NEW record for a difference nobody has seen yet;
  * REUSES an existing record when the same difference is still open (same path, same
    type, same two values) - the run is a re-observation, not a new problem;
  * never touches a RESOLVED or ACCEPTED_RISK record. If the difference comes back
    after being fixed, that is a *new* record, and the reappearance is visible.

KANNADA: ಮತ್ತೆ detect ಮಾಡಿದಾಗ ಹಳೆಯದನ್ನು ಅಳಿಸುವುದಿಲ್ಲ. ಅದೇ ವ್ಯತ್ಯಾಸ ಇನ್ನೂ ತೆರೆದಿದ್ದರೆ
ಅದೇ record ಬಳಸುತ್ತೇವೆ; ಹೊಸದಾದರೆ ಹೊಸ record. ಒಮ್ಮೆ resolve ಆದ ವ್ಯತ್ಯಾಸ ಮತ್ತೆ ಬಂದರೆ
ಅದು ಹೊಸ record - ಹೀಗೆ "ಮತ್ತೆ ಬಂತು" ಎಂಬುದು ಕಾಣುತ್ತದೆ.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.assessment_enums import (
    DRIFT_STATUS_TRANSITIONS,
    OPEN_DRIFT_STATUSES,
    SEVERITY_ORDER,
    ConfigurationType,
    DriftStatus,
    DriftType,
    Severity,
    drift_transition_allowed,
)
from app.core.errors import ConflictError, NotFoundError
from app.core.logging import get_logger
from app.core.time import utcnow
from app.models.configuration import ConfigurationSnapshot, DriftRecord
from app.models.project import MigrationProject
from app.models.user import User
from app.schemas.configuration import (
    ConfigurationSnapshotCreate,
    DriftDetectionRequest,
    DriftSummary,
    DriftUpdate,
)
from app.services import audit as audit_service
from app.services import projects as project_service
from app.verification.drift import compare_configurations

logger = get_logger(__name__)

EXPECTED = "expected"
ACTUAL = "actual"
SIDES = (EXPECTED, ACTUAL)


# ---------------------------------------------------------------------------
# Snapshots
# ---------------------------------------------------------------------------
def canonical_checksum(data: dict[str, Any]) -> str:
    """SHA-256 over canonical JSON (sorted keys, no whitespace), exactly like Phase 6.

    Two uploads of the same document produce the same hash on any machine, which is what
    makes "same input, same result" checkable.
    """
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def create_snapshot(
    db: Session, project_id: int, payload: ConfigurationSnapshotCreate, actor: User
) -> ConfigurationSnapshot:
    project = project_service.get_project_for_edit(db, project_id, actor)

    version = payload.version
    if version is None:
        version = _next_version(
            db, project.id, payload.configuration_name, payload.side
        )

    duplicate = db.scalar(
        select(ConfigurationSnapshot.id).where(
            ConfigurationSnapshot.project_id == project.id,
            ConfigurationSnapshot.configuration_name == payload.configuration_name,
            ConfigurationSnapshot.side == payload.side,
            ConfigurationSnapshot.version == version,
        )
    )
    if duplicate is not None:
        raise ConflictError(
            f"Version {version} of '{payload.configuration_name}' ({payload.side}) already "
            f"exists as snapshot {duplicate}. Omit `version` to let the server assign the next one."
        )

    snapshot = ConfigurationSnapshot(
        project_id=project.id,
        configuration_name=payload.configuration_name,
        configuration_type=payload.configuration_type,
        side=payload.side,
        environment=payload.environment,
        version=version,
        configuration_data=payload.configuration_data,
        checksum=canonical_checksum(payload.configuration_data),
        uploaded_by=actor.id,
    )
    db.add(snapshot)
    db.commit()
    db.refresh(snapshot)
    audit_service.record(
        db,
        action="configuration.snapshot_created",
        actor=actor,
        project_id=snapshot.project_id,
        entity_type="configuration_snapshot", entity_id=snapshot.id,
        description=f"Snapshot '{snapshot.configuration_name}' v{snapshot.version} stored.",
        payload={"version": snapshot.version},
        commit=True,
    )
    logger.info(
        "configuration_snapshot_created id=%s project_id=%s name=%s side=%s v%s by=%s",
        snapshot.id,
        project.id,
        snapshot.configuration_name,
        snapshot.side,
        snapshot.version,
        actor.id,
    )
    return snapshot


def _next_version(db: Session, project_id: int, name: str, side: str) -> int:
    """Next version number for one (project, name, side). 1 when it is the first."""
    current = db.scalar(
        select(func.max(ConfigurationSnapshot.version)).where(
            ConfigurationSnapshot.project_id == project_id,
            ConfigurationSnapshot.configuration_name == name,
            ConfigurationSnapshot.side == side,
        )
    )
    return (current or 0) + 1


def list_snapshots(
    db: Session,
    *,
    project_id: int,
    actor: User,
    limit: int = 50,
    offset: int = 0,
    configuration_type: ConfigurationType | None = None,
    side: str | None = None,
) -> tuple[list[ConfigurationSnapshot], int]:
    project_service.get_project_for_view(db, project_id, actor)

    filters = [ConfigurationSnapshot.project_id == project_id]
    if configuration_type is not None:
        filters.append(ConfigurationSnapshot.configuration_type == configuration_type)
    if side is not None:
        filters.append(ConfigurationSnapshot.side == side)

    page = (
        select(ConfigurationSnapshot)
        .where(*filters)
        .order_by(ConfigurationSnapshot.created_at.desc(), ConfigurationSnapshot.id.desc())
        .limit(limit)
        .offset(offset)
    )
    total = db.scalar(select(func.count()).select_from(ConfigurationSnapshot).where(*filters)) or 0
    return list(db.scalars(page).unique().all()), total


def get_snapshot(db: Session, snapshot_id: int, actor: User) -> ConfigurationSnapshot:
    """Read one snapshot, if its project is visible. IDOR guard as everywhere."""
    snapshot = db.get(ConfigurationSnapshot, snapshot_id)
    if snapshot is None:
        raise NotFoundError(f"Configuration snapshot {snapshot_id} does not exist.")
    project_service.get_project_for_view(db, snapshot.project_id, actor)
    return snapshot


# ---------------------------------------------------------------------------
# Drift detection
# ---------------------------------------------------------------------------
def detect_drift(
    db: Session, project_id: int, request: DriftDetectionRequest, actor: User
) -> tuple[str, int, int, int, list[DriftRecord]]:
    """Run one detection and return (run_id, pairs, created, reused, records)."""
    project = project_service.get_project_for_edit(db, project_id, actor)

    pairs = _resolve_pairs(db, project, request)
    run_id = uuid.uuid4().hex
    created = 0
    reused = 0
    written: list[DriftRecord] = []

    for expected_snapshot, actual_snapshot in pairs:
        differences = compare_configurations(
            expected_snapshot.configuration_data, actual_snapshot.configuration_data
        )
        for difference in differences:
            existing = _open_twin(db, project.id, difference)
            if existing is not None:
                reused += 1
                written.append(existing)
                continue

            record = DriftRecord(
                run_id=run_id,
                project_id=project.id,
                snapshot_id=actual_snapshot.id,
                expected_snapshot_id=expected_snapshot.id,
                configuration_type=expected_snapshot.configuration_type,
                drift_type=difference.drift_type,
                resource_name=difference.resource_name,
                configuration_path=difference.configuration_path,
                expected_value=difference.expected_value,
                actual_value=difference.actual_value,
                severity=difference.severity,
                severity_reason=difference.severity_reason,
                status=DriftStatus.NEW,
                detected_at=utcnow(),
            )
            db.add(record)
            written.append(record)
            created += 1

    db.commit()
    for record in written:
        db.refresh(record)

    audit_service.record(
        db,
        action="drift.detected",
        actor=actor,
        project_id=project_id,
        entity_type="drift_run", entity_id=None,
        description=f"Drift detection: {created} new, {reused} known.",
        payload={"created": created, "reused": reused},
        commit=True,
    )
    logger.info(
        "drift_detection run_id=%s project_id=%s pairs=%s created=%s reused=%s by=%s",
        run_id,
        project.id,
        len(pairs),
        created,
        reused,
        actor.id,
    )
    return run_id, len(pairs), created, reused, written


def _resolve_pairs(
    db: Session, project: MigrationProject, request: DriftDetectionRequest
) -> list[tuple[ConfigurationSnapshot, ConfigurationSnapshot]]:
    """Decide which two documents to compare, or explain why that is impossible."""
    pins = [request.expected_snapshot_id, request.actual_snapshot_id]
    if any(pin is not None for pin in pins):
        if None in pins:
            raise ConflictError(
                "Provide both expected_snapshot_id and actual_snapshot_id, or neither.",
                code="incomplete_snapshot_pair",
                status_code=422,
            )
        expected_snapshot = _snapshot_of_project(db, request.expected_snapshot_id, project.id)
        actual_snapshot = _snapshot_of_project(db, request.actual_snapshot_id, project.id)
        if expected_snapshot.side != EXPECTED or actual_snapshot.side != ACTUAL:
            raise ConflictError(
                "expected_snapshot_id must point at an `expected` snapshot and "
                "actual_snapshot_id at an `actual` snapshot.",
                code="snapshot_sides_mismatch",
                status_code=422,
            )
        return [(expected_snapshot, actual_snapshot)]

    types = (
        [request.configuration_type]
        if request.configuration_type is not None
        else sorted(
            {
                snapshot.configuration_type
                for snapshot in db.scalars(
                    select(ConfigurationSnapshot).where(
                        ConfigurationSnapshot.project_id == project.id
                    )
                ).unique()
            }
        )
    )

    pairs: list[tuple[ConfigurationSnapshot, ConfigurationSnapshot]] = []
    for configuration_type in types:
        expected_snapshot = _latest(db, project.id, configuration_type, EXPECTED)
        actual_snapshot = _latest(db, project.id, configuration_type, ACTUAL)
        if expected_snapshot is not None and actual_snapshot is not None:
            pairs.append((expected_snapshot, actual_snapshot))

    if not pairs:
        raise ConflictError(
            "Drift detection needs an `expected` and an `actual` snapshot of the same "
            "configuration type. Upload both, then run detection again.",
            code="no_snapshot_pair",
            status_code=422,
        )
    return pairs


def _latest(
    db: Session, project_id: int, configuration_type: ConfigurationType, side: str
) -> ConfigurationSnapshot | None:
    stmt = (
        select(ConfigurationSnapshot)
        .where(
            ConfigurationSnapshot.project_id == project_id,
            ConfigurationSnapshot.configuration_type == configuration_type,
            ConfigurationSnapshot.side == side,
        )
        .order_by(
            ConfigurationSnapshot.version.desc(),
            ConfigurationSnapshot.created_at.desc(),
            ConfigurationSnapshot.id.desc(),
        )
        .limit(1)
    )
    return db.scalars(stmt).first()


def _snapshot_of_project(db: Session, snapshot_id: int, project_id: int) -> ConfigurationSnapshot:
    snapshot = db.get(ConfigurationSnapshot, snapshot_id)
    if snapshot is None or snapshot.project_id != project_id:
        raise NotFoundError(f"Configuration snapshot {snapshot_id} does not exist in this project.")
    return snapshot


def _open_twin(db: Session, project_id: int, difference) -> DriftRecord | None:
    """An already-open record describing exactly this difference, if any."""
    stmt = (
        select(DriftRecord)
        .where(
            DriftRecord.project_id == project_id,
            DriftRecord.configuration_path == difference.configuration_path,
            DriftRecord.drift_type == difference.drift_type,
            DriftRecord.status.in_(OPEN_DRIFT_STATUSES),
        )
        .order_by(DriftRecord.id.desc())
        .limit(1)
    )
    candidate = db.scalars(stmt).first()
    if candidate is None:
        return None
    if (
        candidate.expected_value == difference.expected_value
        and candidate.actual_value == difference.actual_value
    ):
        return candidate
    # Same path but a different value: the situation changed. A new record is the honest
    # representation - the old one described something that no longer exists.
    return None


# ---------------------------------------------------------------------------
# Drift triage
# ---------------------------------------------------------------------------
def list_drifts(
    db: Session,
    *,
    project_id: int,
    actor: User,
    limit: int = 50,
    offset: int = 0,
    status: DriftStatus | None = None,
    severity: Severity | None = None,
    drift_type: DriftType | None = None,
    configuration_type: ConfigurationType | None = None,
    run_id: str | None = None,
) -> tuple[list[DriftRecord], int]:
    project_service.get_project_for_view(db, project_id, actor)

    filters = [DriftRecord.project_id == project_id]
    if status is not None:
        filters.append(DriftRecord.status == status)
    if severity is not None:
        filters.append(DriftRecord.severity == severity)
    if drift_type is not None:
        filters.append(DriftRecord.drift_type == drift_type)
    if configuration_type is not None:
        filters.append(DriftRecord.configuration_type == configuration_type)
    if run_id is not None:
        filters.append(DriftRecord.run_id == run_id)

    page = (
        select(DriftRecord)
        .where(*filters)
        .order_by(DriftRecord.detected_at.desc(), DriftRecord.id.desc())
        .limit(limit)
        .offset(offset)
    )
    total = db.scalar(select(func.count()).select_from(DriftRecord).where(*filters)) or 0
    return list(db.scalars(page).unique().all()), total


def get_drift(db: Session, drift_id: int, actor: User) -> DriftRecord:
    drift = db.get(DriftRecord, drift_id)
    if drift is None:
        raise NotFoundError(f"Drift record {drift_id} does not exist.")
    project_service.get_project_for_view(db, drift.project_id, actor)
    return drift


def update_drift(db: Session, drift_id: int, payload: DriftUpdate, actor: User) -> DriftRecord:
    """Acknowledge, start work, resolve, or accept the risk - with a reason.

    `resolved` and `accepted_risk` require a note. Both are claims someone will rely on
    later ("it was fixed", "we chose to live with it"), and a claim without a reason is
    not an audit record.
    """
    drift = db.get(DriftRecord, drift_id)
    if drift is None:
        raise NotFoundError(f"Drift record {drift_id} does not exist.")
    project_service.get_project_for_edit(db, drift.project_id, actor)

    target = payload.status
    if target is drift.status:
        return drift

    if not drift_transition_allowed(drift.status, target):
        allowed = ", ".join(
            candidate.value
            for candidate in DriftStatus
            if candidate in DRIFT_STATUS_TRANSITIONS[drift.status]
        )
        raise ConflictError(
            f"Invalid drift transition {drift.status.value} -> {target.value}. "
            f"Allowed: {allowed or 'none'}.",
            code="invalid_drift_transition",
        )

    if target in {DriftStatus.RESOLVED, DriftStatus.ACCEPTED_RISK}:
        note = (payload.resolution_note or "").strip()
        if len(note) < 10:
            raise ConflictError(
                f"Moving a drift to '{target.value}' requires a resolution_note of at "
                "least 10 characters (what was done, or why the risk is accepted).",
                code="resolution_note_required",
                status_code=422,
            )
        drift.resolution_note = note

    drift.status = target
    if target is DriftStatus.RESOLVED:
        drift.resolved_at = utcnow()
        drift.resolved_by = actor.id

    db.commit()
    db.refresh(drift)
    audit_service.record(
        db,
        action="drift.status_changed",
        actor=actor,
        project_id=drift.project_id,
        entity_type="drift", entity_id=drift.id,
        description=f"Drift {drift.id} moved to {drift.status.value}.",
        payload={"status": drift.status.value},
        commit=True,
    )
    logger.info(
        "drift_status_changed id=%s status=%s by=%s", drift.id, target.value, actor.id
    )
    return drift


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
def drift_summary(db: Session, project_id: int, actor: User) -> DriftSummary:
    project_service.get_project_for_view(db, project_id, actor)

    rows = list(
        db.scalars(select(DriftRecord).where(DriftRecord.project_id == project_id)).unique().all()
    )
    open_rows = [row for row in rows if row.status in OPEN_DRIFT_STATUSES]

    by_severity = {severity.value: 0 for severity in SEVERITY_ORDER}
    for row in open_rows:
        by_severity[row.severity.value] += 1

    by_status = {status.value: 0 for status in DriftStatus}
    by_type = {drift_type.value: 0 for drift_type in DriftType}
    for row in rows:
        by_status[row.status.value] += 1
        by_type[row.drift_type.value] += 1

    latest = max(rows, key=lambda row: row.detected_at, default=None)

    snapshots = db.scalars(
        select(ConfigurationSnapshot).where(ConfigurationSnapshot.project_id == project_id)
    ).unique()
    versions: dict[str, int] = {}
    for snapshot in snapshots:
        key = f"{snapshot.configuration_type.value}:{snapshot.side}"
        versions[key] = max(versions.get(key, 0), snapshot.version)

    return DriftSummary(
        project_id=project_id,
        total=len(rows),
        open_count=len(open_rows),
        by_severity=by_severity,
        by_status=by_status,
        by_type=by_type,
        open_critical=sum(1 for row in open_rows if row.severity is Severity.CRITICAL),
        last_run_id=latest.run_id if latest else None,
        last_detected_at=latest.detected_at if latest else None,
        latest_snapshot_version=versions,
    )
