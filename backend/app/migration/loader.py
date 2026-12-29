"""Database loaders shared by the API router and the reporting module."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.migration_enums import CutoverPhase
from app.migration import risk_rules
from app.models.evidence import Evidence
from app.models.migration import (
    CutoverValidation,
    InfraDependency,
    InfraResource,
    MigrationBackup,
    RollbackAssessment,
)


def resources(db: Session, project_id: int) -> list[InfraResource]:
    return list(
        db.scalars(
            select(InfraResource)
            .where(InfraResource.project_id == project_id)
            .order_by(InfraResource.name, InfraResource.id)
        )
    )


def dependencies(db: Session, project_id: int) -> list[InfraDependency]:
    return list(
        db.scalars(
            select(InfraDependency)
            .where(InfraDependency.project_id == project_id)
            .order_by(InfraDependency.id)
        )
    )


def backups(db: Session, project_id: int) -> list[MigrationBackup]:
    return list(
        db.scalars(
            select(MigrationBackup)
            .where(MigrationBackup.project_id == project_id)
            .order_by(MigrationBackup.id)
        )
    )


def evidence_count(db: Session, project_id: int) -> int:
    return int(
        db.scalar(select(func.count(Evidence.id)).where(Evidence.project_id == project_id)) or 0
    )


def latest_cutover(
    db: Session, project_id: int, phase: CutoverPhase
) -> CutoverValidation | None:
    return db.scalars(
        select(CutoverValidation)
        .where(CutoverValidation.project_id == project_id, CutoverValidation.phase == phase)
        .order_by(CutoverValidation.created_at.desc(), CutoverValidation.id.desc())
        .limit(1)
    ).first()


def latest_rollback(db: Session, project_id: int) -> RollbackAssessment | None:
    return db.scalars(
        select(RollbackAssessment)
        .where(RollbackAssessment.project_id == project_id)
        .order_by(RollbackAssessment.created_at.desc(), RollbackAssessment.id.desc())
        .limit(1)
    ).first()


def rollback_dict(assessment: RollbackAssessment | None) -> dict | None:
    if assessment is None:
        return None
    checks = assessment.checks or []
    return {
        "id": assessment.id,
        "project_id": assessment.project_id,
        "status": assessment.status.value
        if hasattr(assessment.status, "value")
        else str(assessment.status),
        "checks": checks,
        "missing": [check["code"] for check in checks if not check.get("passed")],
        "notes": assessment.notes,
        "created_at": assessment.created_at,
    }


def project_risk(db: Session, project_id: int) -> dict:
    rollback = rollback_dict(latest_rollback(db, project_id))
    result = risk_rules.evaluate(
        resources(db, project_id),
        dependencies(db, project_id),
        backups(db, project_id),
        evidence_count(db, project_id),
        rollback,
    )
    result["project_id"] = project_id
    return result
