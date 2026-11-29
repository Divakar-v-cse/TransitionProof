"""Readiness service (Phase 10): gather the inputs, run the pure engine, store the snapshot.

WHY THE SERVICE LOADS EVERYTHING AND THE ENGINE DECIDES
-------------------------------------------------------
The engine must be testable without a database, and it must be *reproducible*: the same
inputs must give the same number. So this module does one job - load the current facts -
and hands them over. It never scores anything itself, and the engine never queries.

STALENESS, CONCRETELY
---------------------
`compute_inputs_fingerprint` hashes every input that can change a score: the evidence
categories present, each verification's id/status/date, each open drift, each open risk.
Comparing it with the stored fingerprint answers "has anything that matters changed?" in
one string comparison, with no timers and no cache invalidation bugs.

KANNADA: ಇಲ್ಲಿ ಕೇವಲ ಮಾಹಿತಿ ಸಂಗ್ರಹ; ಲೆಕ್ಕ ಮಾಡುವುದು `verification/readiness.py` ನಲ್ಲಿ.
`inputs_fingerprint` ಎಲ್ಲಾ ಬದಲಾವಣೆಗಳ hash - ಹೋಲಿಸಿದರೆ "ಅಂಕ ಹಳೆಯದೇ?" ಎಂದು ತಿಳಿಯುತ್ತದೆ.
"""

from __future__ import annotations

import hashlib
import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.assessment_enums import OPEN_DRIFT_STATUSES, OPEN_RISK_STATUSES
from app.core.errors import NotFoundError
from app.core.logging import get_logger
from app.core.time import utcnow
from app.models.configuration import ConfigurationSnapshot, DriftRecord
from app.models.evidence import Evidence
from app.models.project import MigrationProject
from app.models.readiness import ReadinessAssessment
from app.models.risk import Risk
from app.models.user import User
from app.models.verification import Verification
from app.schemas.readiness import (
    DimensionScoreRead,
    ReadinessAssessmentRead,
    ReadinessAssessmentRequest,
    ReadinessHistoryItem,
    ReadinessSummary,
    ReadinessView,
)
from app.services import audit as audit_service
from app.services import projects as project_service
from app.verification.readiness import (
    DIMENSION_KEYS,
    ReadinessInputs,
    ReadinessResult,
    assess,
)
from app.verification.rules import DEFAULT_RULES

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Input gathering
# ---------------------------------------------------------------------------
def _required_rules_by_type() -> dict:
    """How many rules each verification type has. Fixed by the rule book."""
    counts: dict = {}
    for rule in DEFAULT_RULES:
        counts[rule.verification_type] = counts.get(rule.verification_type, 0) + 1
    return counts


def _load_inputs(db: Session, project: MigrationProject) -> tuple[ReadinessInputs, str]:
    evidence_categories = frozenset(
        db.scalars(select(Evidence.category).where(Evidence.project_id == project.id)).unique().all()
    )
    evidence_rows = list(
        db.execute(
            select(Evidence.id, Evidence.checksum, Evidence.category).where(
                Evidence.project_id == project.id
            )
        ).all()
    )
    verifications = list(
        db.scalars(select(Verification).where(Verification.project_id == project.id)).unique().all()
    )
    open_drifts = list(
        db.scalars(
            select(DriftRecord).where(
                DriftRecord.project_id == project.id,
                DriftRecord.status.in_(OPEN_DRIFT_STATUSES),
            )
        )
        .unique()
        .all()
    )
    open_risks = list(
        db.scalars(
            select(Risk).where(
                Risk.project_id == project.id,
                Risk.status.in_(OPEN_RISK_STATUSES),
            )
        )
        .unique()
        .all()
    )
    has_any_drift = (
        db.scalar(
            select(func.count())
            .select_from(DriftRecord)
            .where(DriftRecord.project_id == project.id)
        )
        or 0
    ) > 0
    has_any_assessment = (
        db.scalar(
            select(func.count()).select_from(Risk).where(Risk.project_id == project.id)
        )
        or 0
    ) > 0

    inputs = ReadinessInputs(
        project_status=project.status,
        evidence_categories=evidence_categories,
        verifications=verifications,
        open_drifts=open_drifts,
        open_risks=open_risks,
        has_any_drift=has_any_drift,
        has_any_risk_assessment=has_any_assessment,
        required_rules_by_type=_required_rules_by_type(),
    )

    fingerprint = _fingerprint(
        project=project,
        evidence=evidence_rows,
        verifications=verifications,
        drifts=open_drifts,
        risks=open_risks,
        snapshot_count=db.scalar(
            select(func.count())
            .select_from(ConfigurationSnapshot)
            .where(ConfigurationSnapshot.project_id == project.id)
        )
        or 0,
    )
    return inputs, fingerprint


def _fingerprint(
    *,
    project: MigrationProject,
    evidence,
    verifications,
    drifts,
    risks,
    snapshot_count: int,
) -> str:
    """SHA-256 over everything that can move the score.

    Sorted, so an unchanged set always hashes the same regardless of query order.
    """
    payload = {
        "project_status": project.status.value,
        "evidence": sorted(
            [row.id, row.checksum, row.category.value] for row in evidence
        ),
        "verifications": sorted(
            [
                row.id,
                row.status.value,
                row.verification_date.isoformat() if row.verification_date else None,
                row.severity.value,
            ]
            for row in verifications
        ),
        "drifts": sorted([row.id, row.status.value, row.severity.value] for row in drifts),
        "risks": sorted([row.id, row.status.value, row.risk_level.value] for row in risks),
        "snapshots": snapshot_count,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def current_fingerprint(db: Session, project: MigrationProject) -> str:
    """Fingerprint of the inputs as they are right now (used for `is_stale`)."""
    _, fingerprint = _load_inputs(db, project)
    return fingerprint


# ---------------------------------------------------------------------------
# Assess
# ---------------------------------------------------------------------------
def run_assessment(
    db: Session, project_id: int, payload: ReadinessAssessmentRequest, actor: User
) -> ReadinessAssessment:
    """Compute and store one immutable assessment."""
    project = project_service.get_project_for_edit(db, project_id, actor)
    inputs, fingerprint = _load_inputs(db, project)

    result: ReadinessResult = assess(inputs, payload.weights)

    assessment = ReadinessAssessment(
        project_id=project.id,
        overall_score=result.overall_score,
        readiness_level=result.readiness_level,
        dimension_scores=[item.as_dict() for item in result.dimensions],
        blocking_reasons=result.blocking_reasons,
        counts=result.counts,
        weights=result.weights,
        inputs_fingerprint=fingerprint,
        assessed_by=actor.id,
        note=payload.note,
        created_at=utcnow(),
    )
    db.add(assessment)
    db.commit()
    db.refresh(assessment)
    audit_service.record(
        db,
        action="readiness.assessed",
        actor=actor,
        project_id=project.id,
        entity_type="readiness_assessment", entity_id=assessment.id,
        description=f"Readiness assessed at {assessment.overall_score}.",
        payload={"score": float(assessment.overall_score)},
        commit=True,
    )
    logger.info(
        "readiness_assessed id=%s project_id=%s score=%s level=%s blockers=%s by=%s",
        assessment.id,
        project.id,
        assessment.overall_score,
        assessment.readiness_level.value,
        len(assessment.blocking_reasons),
        actor.id,
    )
    return assessment


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------
def _latest(db: Session, project_id: int) -> ReadinessAssessment | None:
    stmt = (
        select(ReadinessAssessment)
        .where(ReadinessAssessment.project_id == project_id)
        .order_by(ReadinessAssessment.created_at.desc(), ReadinessAssessment.id.desc())
        .limit(1)
    )
    return db.scalars(stmt).first()


def assessment_to_read(assessment: ReadinessAssessment) -> ReadinessAssessmentRead:
    read = ReadinessAssessmentRead.model_validate(assessment)
    read.assessor_username = getattr(assessment.assessor, "username", None)
    read.dimension_scores = [
        DimensionScoreRead(**item) for item in assessment.dimension_scores
    ]
    return read


def readiness_view(db: Session, project_id: int, actor: User) -> ReadinessView:
    project = project_service.get_project_for_view(db, project_id, actor)
    latest = _latest(db, project.id)
    fingerprint = current_fingerprint(db, project)
    history_count = (
        db.scalar(
            select(func.count())
            .select_from(ReadinessAssessment)
            .where(ReadinessAssessment.project_id == project.id)
        )
        or 0
    )

    return ReadinessView(
        project_id=project.id,
        latest=assessment_to_read(latest) if latest else None,
        is_stale=bool(latest and latest.inputs_fingerprint != fingerprint),
        current_inputs_fingerprint=fingerprint,
        history_count=history_count,
    )


def get_assessment(db: Session, assessment_id: int, actor: User) -> ReadinessAssessment:
    assessment = db.get(ReadinessAssessment, assessment_id)
    if assessment is None:
        raise NotFoundError(f"Readiness assessment {assessment_id} does not exist.")
    project_service.get_project_for_view(db, assessment.project_id, actor)
    return assessment


def readiness_history(
    db: Session, project_id: int, actor: User, *, limit: int = 20, offset: int = 0
) -> tuple[list[ReadinessHistoryItem], int]:
    project_service.get_project_for_view(db, project_id, actor)

    rows = list(
        db.scalars(
            select(ReadinessAssessment)
            .where(ReadinessAssessment.project_id == project_id)
            .order_by(ReadinessAssessment.created_at.desc(), ReadinessAssessment.id.desc())
            .limit(limit)
            .offset(offset)
        )
        .unique()
        .all()
    )
    total = (
        db.scalar(
            select(func.count())
            .select_from(ReadinessAssessment)
            .where(ReadinessAssessment.project_id == project_id)
        )
        or 0
    )
    items = [
        ReadinessHistoryItem(
            id=row.id,
            overall_score=row.overall_score,
            readiness_level=row.readiness_level,
            blocking_count=len(row.blocking_reasons or []),
            created_at=row.created_at,
        )
        for row in rows
    ]
    return items, total


def readiness_summary(db: Session, project_id: int, actor: User) -> ReadinessSummary:
    project = project_service.get_project_for_view(db, project_id, actor)
    latest = _latest(db, project.id)
    history, _ = readiness_history(db, project.id, actor, limit=10, offset=0)

    if latest is None:
        return ReadinessSummary(
            project_id=project.id,
            latest=None,
            is_stale=False,
            dimension_scores=[],
            blocking_reasons=[],
        )

    read = assessment_to_read(latest)
    return ReadinessSummary(
        project_id=project.id,
        latest=read,
        is_stale=latest.inputs_fingerprint != current_fingerprint(db, project),
        # Oldest -> newest, so a chart reads left to right.
        trend=list(reversed(history)),
        dimension_scores=read.dimension_scores,
        blocking_reasons=read.blocking_reasons,
        counts=read.counts,
        weights=read.weights,
    )


def dimension_keys() -> tuple[str, ...]:
    return DIMENSION_KEYS
