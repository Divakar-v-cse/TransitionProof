"""Configuration snapshot and drift endpoints (Phase 8).

    /projects/{id}/configurations       - upload / list snapshots of this project
    /projects/{id}/drift-detection      - run a comparison
    /projects/{id}/drifts               - the differences found
    /projects/{id}/drift-summary        - counts for a dashboard
    /configurations/{id}                - one snapshot (with its document)
    /drifts/{id}                        - one difference; PUT to triage it

Versioning note: as in Phases 2-7, every route lives under `/api/v1`.

KANNADA: `/api/v1` prefix ಯಾವಾಗಲೂ ಇರುತ್ತದೆ; ಪ್ರತಿ endpoint ತನ್ನ project ಅನ್ನು ಪರಿಶೀಲಿಸುತ್ತದೆ.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Path, Query, status
from sqlalchemy.orm import Session

from app.api.responses import PROTECTED_RESPONSES
from app.core.assessment_enums import (
    ConfigurationType,
    DriftStatus,
    DriftType,
    Severity,
)
from app.core.deps import CurrentUser, EngineerUser
from app.db.session import get_db
from app.schemas.configuration import (
    ConfigurationSnapshotCreate,
    ConfigurationSnapshotList,
    ConfigurationSnapshotListItem,
    ConfigurationSnapshotRead,
    DriftDetectionRequest,
    DriftDetectionResult,
    DriftList,
    DriftRead,
    DriftSummary,
    DriftUpdate,
    drift_to_read,
)
from app.services import configuration as configuration_service

router = APIRouter(tags=["configurations"], responses=PROTECTED_RESPONSES)


# ---------------------------------------------------------------------------
# Snapshots
# ---------------------------------------------------------------------------
@router.post(
    "/projects/{project_id}/configurations",
    response_model=ConfigurationSnapshotRead,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a configuration snapshot",
    description=(
        "Send `side: expected` for the requirement and `side: actual` for what the "
        "platform reports. Omit `version` to get the next one automatically. The "
        "response carries a SHA-256 checksum of the canonical document."
    ),
    responses={
        403: {"description": "Read-only access to this project."},
        404: {"description": "No such project, or no access to it."},
        409: {"description": "That version already exists."},
        422: {"description": "Empty document rejected."},
    },
)
def create_configuration(
    payload: ConfigurationSnapshotCreate,
    actor: EngineerUser,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> ConfigurationSnapshotRead:
    snapshot = configuration_service.create_snapshot(db, project_id, payload, actor)
    read = ConfigurationSnapshotRead.model_validate(snapshot)
    read.uploader_username = getattr(snapshot.uploader, "username", None)
    return read


@router.get(
    "/projects/{project_id}/configurations",
    response_model=ConfigurationSnapshotList,
    summary="List configuration snapshots (metadata only)",
    responses={404: {"description": "No such project, or no access to it."}},
)
def list_configurations(
    actor: CurrentUser,
    project_id: int = Path(ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    configuration_type: ConfigurationType | None = Query(default=None),
    side: str | None = Query(default=None, pattern="^(expected|actual)$"),
    db: Session = Depends(get_db),
) -> ConfigurationSnapshotList:
    items, total = configuration_service.list_snapshots(
        db,
        project_id=project_id,
        actor=actor,
        limit=limit,
        offset=offset,
        configuration_type=configuration_type,
        side=side,
    )
    rows = []
    for item in items:
        row = ConfigurationSnapshotListItem.model_validate(item)
        row.uploader_username = getattr(item.uploader, "username", None)
        rows.append(row)
    return ConfigurationSnapshotList(items=rows, total=total, limit=limit, offset=offset)


@router.get(
    "/configurations/{configuration_id}",
    response_model=ConfigurationSnapshotRead,
    summary="Get one snapshot, including its document",
    responses={404: {"description": "No such snapshot, or no access to its project."}},
)
def get_configuration(
    actor: CurrentUser,
    configuration_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> ConfigurationSnapshotRead:
    snapshot = configuration_service.get_snapshot(db, configuration_id, actor)
    read = ConfigurationSnapshotRead.model_validate(snapshot)
    read.uploader_username = getattr(snapshot.uploader, "username", None)
    return read


# ---------------------------------------------------------------------------
# Detection
# ---------------------------------------------------------------------------
@router.post(
    "/projects/{project_id}/drift-detection",
    response_model=DriftDetectionResult,
    status_code=status.HTTP_201_CREATED,
    summary="Compare expected against actual",
    description=(
        "With an empty body, compares the newest `expected` and newest `actual` snapshot "
        "of every configuration type that has both. Differences already open are reused, "
        "not duplicated; resolved ones are never modified."
    ),
    responses={
        403: {"description": "Read-only access to this project."},
        404: {"description": "No such project or snapshot."},
        422: {"description": "No comparable pair, or mixed-up snapshot sides."},
    },
)
def detect_drift(
    actor: EngineerUser,
    project_id: int = Path(ge=1),
    payload: DriftDetectionRequest | None = None,
    db: Session = Depends(get_db),
) -> DriftDetectionResult:
    run_id, pairs, created, reused, records = configuration_service.detect_drift(
        db, project_id, payload or DriftDetectionRequest(), actor
    )
    return DriftDetectionResult(
        run_id=run_id,
        compared_pairs=pairs,
        created=created,
        reused=reused,
        drifts=[drift_to_read(record) for record in records],
    )


@router.get(
    "/projects/{project_id}/drifts",
    response_model=DriftList,
    summary="List drift records",
    description="Newest first. Filter by status, severity, type or a specific run.",
    responses={404: {"description": "No such project, or no access to it."}},
)
def list_drifts(
    actor: CurrentUser,
    project_id: int = Path(ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    status_filter: DriftStatus | None = Query(default=None, alias="status"),
    severity: Severity | None = Query(default=None),
    drift_type: DriftType | None = Query(default=None),
    configuration_type: ConfigurationType | None = Query(default=None),
    run_id: str | None = Query(default=None, max_length=32),
    db: Session = Depends(get_db),
) -> DriftList:
    items, total = configuration_service.list_drifts(
        db,
        project_id=project_id,
        actor=actor,
        limit=limit,
        offset=offset,
        status=status_filter,
        severity=severity,
        drift_type=drift_type,
        configuration_type=configuration_type,
        run_id=run_id,
    )
    return DriftList(
        items=[drift_to_read(item) for item in items], total=total, limit=limit, offset=offset
    )


@router.get(
    "/projects/{project_id}/drift-summary",
    response_model=DriftSummary,
    summary="Drift counts for a dashboard",
    description="Open counts by severity, all-time counts by status and type, last run.",
    responses={404: {"description": "No such project, or no access to it."}},
)
def drift_summary(
    actor: CurrentUser,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> DriftSummary:
    return configuration_service.drift_summary(db, project_id, actor)


@router.get(
    "/drifts/{drift_id}",
    response_model=DriftRead,
    summary="Get one drift record",
    responses={404: {"description": "No such drift, or no access to its project."}},
)
def get_drift(
    actor: CurrentUser,
    drift_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> DriftRead:
    return drift_to_read(configuration_service.get_drift(db, drift_id, actor))


@router.put(
    "/drifts/{drift_id}",
    response_model=DriftRead,
    summary="Acknowledge, resolve or accept a drift",
    description=(
        "`resolved` and `accepted_risk` require a resolution_note of at least 10 "
        "characters. Records are never deleted; a settled record stays as history."
    ),
    responses={
        403: {"description": "Read-only access to this project."},
        404: {"description": "No such drift, or no access."},
        409: {"description": "Illegal drift transition."},
        422: {"description": "Missing resolution note."},
    },
)
def update_drift(
    payload: DriftUpdate,
    actor: EngineerUser,
    drift_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> DriftRead:
    return drift_to_read(configuration_service.update_drift(db, drift_id, payload, actor))
