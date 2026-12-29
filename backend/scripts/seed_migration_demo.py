#!/usr/bin/env python3
"""Seed five SIMULATED migration scenarios for TransitionProof demonstration.

    cd backend
    python scripts/seed_migration_demo.py

Every record is fictional and marked ``is_simulated=True`` with a "[SIMULATED]" project
name. Nothing here contacts a real environment and no real data is read or overwritten:
the script only deletes and recreates projects whose names start with "[SIMULATED]".
"""

from __future__ import annotations

import argparse
import hashlib
import secrets
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.enums import EvidenceCategory, ProjectStatus, UserRole
from app.core.migration_enums import (
    CutoverPhase,
    EnvironmentClass,
    ResourceSide,
    ResourceType,
    RollbackStatus,
)
from app.core.security import hash_password
from app.db.base import Base
from app.db.session import SessionLocal
from app.migration import loader, validation
from app.migration import rollback as rollback_engine
from app.models.evidence import Evidence
from app.models.migration import (
    CutoverValidation,
    InfraDependency,
    InfraResource,
    MigrationBackup,
    RollbackAssessment,
)
from app.models.project import MigrationProject
from app.models.user import User

SIM = "[SIMULATED] "
BACKUP_TYPES = {"server", "vm", "database", "storage"}


def _resource(
    db: Session,
    project: MigrationProject,
    name: str,
    resource_type: str,
    side: str,
    *,
    os_name: str | None = None,
    cpu: int | None = None,
    ram: float | None = None,
    storage: float | None = None,
    network_verified: bool | None = None,
    health: str | None = None,
) -> InfraResource:
    resource = InfraResource(
        project_id=project.id,
        name=name,
        resource_type=ResourceType(resource_type),
        environment=EnvironmentClass.PRODUCTION,
        side=ResourceSide(side),
        os_name=os_name,
        cpu_cores=cpu,
        ram_gb=ram,
        storage_gb=storage,
        ip_address=None,
        location="SIMULATED on-prem DC" if side == "source" else "SIMULATED hybrid cloud",
        encryption_at_rest=True,
        network_verified=network_verified,
        health_status=health,
        is_simulated=True,
        notes="SIMULATED demonstration record - not real infrastructure",
    )
    db.add(resource)
    db.flush()
    return resource


def _dep(db: Session, project: MigrationProject, source: InfraResource, target: InfraResource) -> None:
    db.add(
        InfraDependency(
            project_id=project.id, source_id=source.id, target_id=target.id, dependency_type="network"
        )
    )


def _estate(db: Session, project: MigrationProject, servers: int, *, target_deps: bool = True) -> dict:
    source_servers, target_servers = [], []
    for index in range(1, servers + 1):
        name = f"sim-srv-{index:03d}"
        source_servers.append(
            _resource(db, project, name, "server", "source", os_name="Ubuntu 22.04", cpu=4, ram=16, storage=100)
        )
        target_servers.append(
            _resource(
                db, project, name, "server", "target", os_name="Ubuntu 22.04", cpu=4, ram=16,
                storage=100, network_verified=True, health="healthy",
            )
        )
    src = {
        "app": _resource(db, project, "sim-portal-app", "application", "source"),
        "db": _resource(db, project, "sim-db-01", "database", "source", os_name="PostgreSQL 16", cpu=8, ram=32, storage=500),
        "storage": _resource(db, project, "sim-san-01", "storage", "source", storage=2000),
        "net": _resource(db, project, "sim-fw-01", "network", "source"),
    }
    tgt = {
        "app": _resource(db, project, "sim-portal-app", "application", "target", network_verified=True, health="healthy"),
        "db": _resource(db, project, "sim-db-01", "database", "target", os_name="PostgreSQL 16", cpu=8, ram=32, storage=500, network_verified=True, health="healthy"),
        "storage": _resource(db, project, "sim-san-01", "storage", "target", storage=2000, network_verified=True, health="healthy"),
        "net": _resource(db, project, "sim-fw-01", "network", "target", network_verified=True, health="healthy"),
    }
    for side in (src,):
        _dep(db, project, side["app"], side["db"])
        _dep(db, project, side["app"], side["storage"])
        _dep(db, project, side["db"], side["storage"])
    if target_deps:
        _dep(db, project, tgt["app"], tgt["db"])
        _dep(db, project, tgt["app"], tgt["storage"])
        _dep(db, project, tgt["db"], tgt["storage"])
    db.flush()
    return {"source_servers": source_servers, "target_servers": target_servers, "src": src, "tgt": tgt}


def _backups(db: Session, project: MigrationProject, resources: list, *, status: str = "valid", verified: bool = True, restore: bool = True) -> None:
    now = datetime.now(UTC)
    for resource in resources:
        checksum = hashlib.sha256(f"simulated-backup-{project.id}-{resource.name}".encode()).hexdigest()
        db.add(
            MigrationBackup(
                project_id=project.id,
                resource_id=resource.id,
                backup_name=f"sim-nightly-{resource.name}",
                status=status,
                size_bytes=50 * 1024 * 1024,
                checksum_sha256=checksum if status == "valid" else None,
                taken_at=now,
                verified_at=now if (verified and status == "valid") else None,
                restore_tested=restore and status == "valid",
                restore_tested_at=now if (restore and status == "valid") else None,
                is_simulated=True,
                notes="SIMULATED backup record",
            )
        )
    db.flush()


def _evidence(db: Session, project: MigrationProject, owner: User) -> None:
    categories = [
        EvidenceCategory.SOURCE_INFRASTRUCTURE,
        EvidenceCategory.BACKUP_AND_RECOVERY,
        EvidenceCategory.VALIDATION_REPORT,
    ]
    for index, category in enumerate(categories):
        db.add(
            Evidence(
                project_id=project.id,
                uploaded_by=owner.id,
                file_name=f"simulated-{category.value}.txt",
                storage_key=f"evidence/{project.id}/simulated-{uuid4().hex}.txt",
                file_type="text/plain",
                file_size=128,
                category=category,
                checksum=hashlib.sha256(f"sim-evidence-{project.id}-{index}".encode()).hexdigest(),
                description="SIMULATED demonstration evidence metadata (no real file stored).",
            )
        )
    db.flush()


def _rollback(db: Session, project: MigrationProject, owner: User, *, ready: bool = True) -> RollbackAssessment:
    flags = {
        "rollback_plan_documented": ready,
        "previous_configuration_available": ready,
        "backup_available": ready,
        "recovery_procedure_documented": ready,
        "dependencies_identified": True,
        "recovery_verified": ready,
    }
    result = rollback_engine.evaluate_rollback(flags)
    assessment = RollbackAssessment(
        project_id=project.id,
        status=RollbackStatus(result["status"]),
        checks=result["checks"],
        notes="SIMULATED rollback assessment",
        created_by=owner.id,
    )
    db.add(assessment)
    db.flush()
    return assessment


def _store(db: Session, project: MigrationProject, owner: User, phase: CutoverPhase, result: dict) -> None:
    db.add(
        CutoverValidation(
            project_id=project.id,
            phase=phase,
            outcome=result["outcome"],
            checks=result["checks"],
            created_by=owner.id,
        )
    )
    db.flush()


def _run_pre(db: Session, project: MigrationProject) -> dict:
    risk = loader.project_risk(db, project.id)
    return validation.evaluate_pre_cutover(
        loader.resources(db, project.id),
        loader.dependencies(db, project.id),
        loader.backups(db, project.id),
        loader.evidence_count(db, project.id),
        loader.rollback_dict(loader.latest_rollback(db, project.id)),
        risk,
    )


def _new_project(db: Session, owner: User, label: str) -> MigrationProject:
    project = MigrationProject(
        project_name=SIM + label,
        description="SIMULATED demonstration scenario - fictional data, not a real customer environment.",
        source_environment="On-Premises Datacenter (SIMULATED)",
        target_environment="Hybrid Cloud (SIMULATED)",
        cloud_provider="aws",
        database_type="PostgreSQL",
        application_name="sim-portal.example",
        status=ProjectStatus.IN_PROGRESS,
        owner_id=owner.id,
    )
    db.add(project)
    db.flush()
    return project


def scenario_1_successful(db: Session, owner: User) -> dict:
    project = _new_project(db, owner, "Scenario 1 - successful migration of 100 servers")
    estate = _estate(db, project, 100)
    required = estate["source_servers"] + [estate["src"]["db"], estate["src"]["storage"]]
    _backups(db, project, required)
    _backups(db, project, [estate["tgt"]["db"], estate["tgt"]["storage"]])
    _evidence(db, project, owner)
    _rollback(db, project, owner, ready=True)
    pre = _run_pre(db, project)
    post = validation.evaluate_post_cutover(
        loader.resources(db, project.id), loader.dependencies(db, project.id), loader.backups(db, project.id)
    )
    _store(db, project, owner, CutoverPhase.PRE_CUTOVER, pre)
    _store(db, project, owner, CutoverPhase.POST_CUTOVER, post)
    return {"project": project, "pre": pre, "post": post}


def scenario_2_missing_backup(db: Session, owner: User) -> dict:
    project = _new_project(db, owner, "Scenario 2 - blocked, missing database backup")
    estate = _estate(db, project, 12)
    # Servers are backed up; the database and storage are not.
    _backups(db, project, estate["source_servers"])
    _evidence(db, project, owner)
    _rollback(db, project, owner, ready=True)
    pre = _run_pre(db, project)
    _store(db, project, owner, CutoverPhase.PRE_CUTOVER, pre)
    return {"project": project, "pre": pre, "post": None}


def scenario_3_configuration_drift(db: Session, owner: User) -> dict:
    project = _new_project(db, owner, "Scenario 3 - configuration drift on cutover targets")
    estate = _estate(db, project, 8)
    # Three target servers drift from the source baseline.
    drift_os = estate["target_servers"][2]
    drift_os.os_name = "CentOS 7"
    drift_cpu = estate["target_servers"][4]
    drift_cpu.cpu_cores = 2
    drift_cpu.ram_gb = 8
    drift_storage = estate["target_servers"][6]
    drift_storage.storage_gb = 50
    db.flush()
    required = estate["source_servers"] + [estate["src"]["db"], estate["src"]["storage"]]
    _backups(db, project, required)
    _evidence(db, project, owner)
    _rollback(db, project, owner, ready=True)
    pre = _run_pre(db, project)
    _store(db, project, owner, CutoverPhase.PRE_CUTOVER, pre)
    return {"project": project, "pre": pre, "post": None}


def scenario_4_dependency_failure(db: Session, owner: User) -> dict:
    project = _new_project(db, owner, "Scenario 4 - application dependency missing")
    estate = _estate(db, project, 6, target_deps=False)
    required = estate["source_servers"] + [estate["src"]["db"], estate["src"]["storage"]]
    _backups(db, project, required)
    _backups(db, project, [estate["tgt"]["db"]])
    _evidence(db, project, owner)
    _rollback(db, project, owner, ready=True)
    pre = _run_pre(db, project)
    _store(db, project, owner, CutoverPhase.PRE_CUTOVER, pre)
    return {"project": project, "pre": pre, "post": None}


def scenario_5_data_integrity_failure(db: Session, owner: User) -> dict:
    project = _new_project(db, owner, "Scenario 5 - post-cutover data integrity failure")
    estate = _estate(db, project, 10)
    required = estate["source_servers"] + [estate["src"]["db"], estate["src"]["storage"]]
    _backups(db, project, required)
    # Target database backup exists but failed verification on the target side.
    _backups(db, project, [estate["tgt"]["db"]], status="failed", verified=False, restore=False)
    _evidence(db, project, owner)
    _rollback(db, project, owner, ready=True)
    pre = _run_pre(db, project)
    post = validation.evaluate_post_cutover(
        loader.resources(db, project.id), loader.dependencies(db, project.id), loader.backups(db, project.id)
    )
    _store(db, project, owner, CutoverPhase.PRE_CUTOVER, pre)
    _store(db, project, owner, CutoverPhase.POST_CUTOVER, post)
    return {"project": project, "pre": pre, "post": post}


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed SIMULATED migration demo scenarios")
    parser.add_argument("--reset", action="store_true", help="delete existing [SIMULATED] projects first")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        Base.metadata.create_all(bind=db.get_bind())
        if args.reset:
            db.execute(delete(MigrationProject).where(MigrationProject.project_name.like(SIM + "%")))
            db.commit()

        owner = db.scalars(select(User).where(User.role == UserRole.ENGINEER)).first()
        if owner is None:
            owner = db.scalars(select(User)).first()
        if owner is None:
            generated = secrets.token_urlsafe(12)
            owner = User(
                username="demo.engineer",
                email="demo.engineer@example.test",
                password_hash=hash_password(generated),
                role=UserRole.ENGINEER,
                is_active=True,
            )
            db.add(owner)
            db.commit()
            db.refresh(owner)
            print(f"created demo user 'demo.engineer' with generated password: {generated}")
        print(f"owner: {owner.username} (id {owner.id})")

        scenarios = [
            scenario_1_successful,
            scenario_2_missing_backup,
            scenario_3_configuration_drift,
            scenario_4_dependency_failure,
            scenario_5_data_integrity_failure,
        ]
        rows = []
        for builder in scenarios:
            outcome = builder(db, owner)
            db.commit()
            pre, post = outcome["pre"], outcome["post"]
            rows.append(
                (
                    outcome["project"].project_name,
                    pre["outcome"],
                    post["outcome"] if post else "-",
                    f"{pre['summary']['passed']}/{pre['summary']['failed']}",
                )
            )
        print("\nSIMULATED scenarios seeded (pre-cutover outcome / post-cutover outcome / pre passed-failed checks):")
        for name, pre, post, counts in rows:
            print(f"  {name:<62} {pre:<20} {post:<22} {counts}")
        print("\nAll records are marked is_simulated=true and named [SIMULATED].")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
