"""Migration Assurance API: inventory, dependency mapping, risk, cutover validation,
backups, rollback readiness, operations dashboard and the executive report.

All endpoints authorise through the existing project access rules (view for reads, edit
for writes), so RBAC and the IDOR guard are inherited rather than re-implemented.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.api.responses import PROTECTED_RESPONSES
from app.core.deps import CurrentUser, EngineerUser
from app.core.errors import ConflictError, NotFoundError
from app.core.migration_enums import (
    BackupStatus,
    CheckStatus,
    CutoverPhase,
    EnvironmentClass,
    ResourceSide,
    ResourceType,
)
from app.core.time import utcnow
from app.db.session import get_db
from app.migration import graph, loader, reporting, validation
from app.migration import inventory as inventory_csv
from app.migration import rollback as rollback_engine
from app.migration.backups import backup_alerts, normalise_checksum
from app.models.migration import (
    CutoverValidation,
    InfraDependency,
    InfraResource,
    MigrationBackup,
    RollbackAssessment,
)
from app.services import audit as audit_service
from app.services import projects as projects_service

router = APIRouter(tags=["migration-assurance"], responses=PROTECTED_RESPONSES)

READ_NOT_FOUND = {404: {"description": "No such project or resource, or no access to it."}}
WRITE_RESPONSES = {
    403: {"description": "Read-only access."},
    404: {"description": "No such project or resource, or no access to it."},
}


# --------------------------------------------------------------------------- request models
class ResourceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    resource_type: ResourceType
    environment: EnvironmentClass = EnvironmentClass.PRODUCTION
    side: ResourceSide
    os_name: str | None = Field(default=None, max_length=100)
    cpu_cores: int | None = Field(default=None, ge=0, le=4096)
    ram_gb: float | None = Field(default=None, ge=0, le=1_000_000)
    storage_gb: float | None = Field(default=None, ge=0, le=1_000_000)
    ip_address: str | None = Field(default=None, max_length=64)
    location: str | None = Field(default=None, max_length=120)
    encryption_at_rest: bool | None = None
    network_verified: bool | None = None
    health_status: Literal["healthy", "degraded", "down"] | None = None
    is_simulated: bool = False
    notes: str | None = Field(default=None, max_length=2000)


class ResourceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    resource_type: ResourceType | None = None
    environment: EnvironmentClass | None = None
    side: ResourceSide | None = None
    os_name: str | None = Field(default=None, max_length=100)
    cpu_cores: int | None = Field(default=None, ge=0, le=4096)
    ram_gb: float | None = Field(default=None, ge=0, le=1_000_000)
    storage_gb: float | None = Field(default=None, ge=0, le=1_000_000)
    ip_address: str | None = Field(default=None, max_length=64)
    location: str | None = Field(default=None, max_length=120)
    encryption_at_rest: bool | None = None
    network_verified: bool | None = None
    health_status: Literal["healthy", "degraded", "down"] | None = None
    is_simulated: bool | None = None
    notes: str | None = Field(default=None, max_length=2000)


class CsvImportRequest(BaseModel):
    csv: str = Field(min_length=1, max_length=2_000_000)


class DependencyCreate(BaseModel):
    source_id: int = Field(ge=1)
    target_id: int = Field(ge=1)
    dependency_type: str = Field(default="network", max_length=30)
    notes: str | None = Field(default=None, max_length=1000)


class BackupCreate(BaseModel):
    resource_id: int = Field(ge=1)
    backup_name: str = Field(min_length=1, max_length=150)
    backup_type: str = Field(default="full", max_length=20)
    status: BackupStatus = BackupStatus.VALID
    size_bytes: int | None = Field(default=None, ge=0)
    checksum_sha256: str | None = Field(default=None, max_length=64)
    taken_at: datetime | None = None
    restore_tested: bool = False
    is_simulated: bool = False
    notes: str | None = Field(default=None, max_length=1000)


class BackupVerifyRequest(BaseModel):
    checksum: str = Field(min_length=1, max_length=128)


class RollbackCreate(BaseModel):
    rollback_plan_documented: bool = False
    previous_configuration_available: bool = False
    backup_available: bool = False
    recovery_procedure_documented: bool = False
    dependencies_identified: bool = False
    recovery_verified: bool = False
    notes: str | None = Field(default=None, max_length=2000)


# --------------------------------------------------------------------------- helpers
def _value(item: object) -> str:
    return item.value if hasattr(item, "value") else str(item)


def _iso(moment: datetime | None) -> str | None:
    return moment.isoformat() if moment else None


def _resource_dict(resource: InfraResource) -> dict:
    return {
        "id": resource.id,
        "project_id": resource.project_id,
        "name": resource.name,
        "resource_type": _value(resource.resource_type),
        "environment": _value(resource.environment),
        "side": _value(resource.side),
        "os_name": resource.os_name,
        "cpu_cores": resource.cpu_cores,
        "ram_gb": resource.ram_gb,
        "storage_gb": resource.storage_gb,
        "ip_address": resource.ip_address,
        "location": resource.location,
        "encryption_at_rest": resource.encryption_at_rest,
        "network_verified": resource.network_verified,
        "health_status": resource.health_status,
        "is_simulated": resource.is_simulated,
        "notes": resource.notes,
        "created_at": _iso(resource.created_at),
        "updated_at": _iso(resource.updated_at),
    }


def _backup_dict(backup: MigrationBackup) -> dict:
    return {
        "id": backup.id,
        "project_id": backup.project_id,
        "resource_id": backup.resource_id,
        "backup_name": backup.backup_name,
        "backup_type": backup.backup_type,
        "status": _value(backup.status),
        "size_bytes": backup.size_bytes,
        "checksum_sha256": backup.checksum_sha256,
        "taken_at": _iso(backup.taken_at),
        "verified_at": _iso(backup.verified_at),
        "restore_tested": backup.restore_tested,
        "restore_tested_at": _iso(backup.restore_tested_at),
        "is_simulated": backup.is_simulated,
        "notes": backup.notes,
        "created_at": _iso(backup.created_at),
    }


def _validation_dict(row: CutoverValidation) -> dict:
    checks = row.checks or []
    summary = {
        status_value.value: sum(1 for c in checks if c.get("status") == status_value.value)
        for status_value in CheckStatus
    }
    return {
        "id": row.id,
        "project_id": row.project_id,
        "phase": _value(row.phase),
        "outcome": row.outcome,
        "checks": checks,
        "summary": summary,
        "created_at": _iso(row.created_at),
    }


def _audit(
    db: Session,
    action: str,
    actor,
    project_id: int,
    entity_type: str,
    entity_id: int | None,
    description: str,
) -> None:
    audit_service.record(
        db,
        action=action,
        actor=actor,
        project_id=project_id,
        entity_type=entity_type,
        entity_id=entity_id,
        description=description,
        commit=True,
    )


def _resource(db: Session, resource_id: int, actor, *, edit: bool) -> InfraResource:
    resource = db.get(InfraResource, resource_id)
    if resource is None:
        raise NotFoundError("Infrastructure resource not found.")
    if edit:
        projects_service.get_project_for_edit(db, resource.project_id, actor)
    else:
        projects_service.get_project_for_view(db, resource.project_id, actor)
    return resource


# --------------------------------------------------------------------------- inventory
@router.get(
    "/projects/{project_id}/infrastructure",
    summary="List infrastructure inventory",
    description="Filter by resource_type, environment and side. Newest projects first, name order.",
    responses=READ_NOT_FOUND,
)
def list_infrastructure(
    actor: CurrentUser,
    project_id: int = Path(ge=1),
    resource_type: ResourceType | None = None,
    environment: EnvironmentClass | None = None,
    side: ResourceSide | None = None,
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict:
    project = projects_service.get_project_for_view(db, project_id, actor)
    statement = select(InfraResource).where(InfraResource.project_id == project.id)
    if resource_type is not None:
        statement = statement.where(InfraResource.resource_type == resource_type)
    if environment is not None:
        statement = statement.where(InfraResource.environment == environment)
    if side is not None:
        statement = statement.where(InfraResource.side == side)
    rows = list(db.scalars(statement.order_by(InfraResource.name, InfraResource.id)))
    return {
        "total": len(rows),
        "items": [_resource_dict(row) for row in rows[offset : offset + limit]],
    }


@router.post(
    "/projects/{project_id}/infrastructure",
    status_code=status.HTTP_201_CREATED,
    summary="Add an infrastructure resource",
    responses=WRITE_RESPONSES,
)
def create_infrastructure(
    actor: EngineerUser,
    payload: ResourceCreate,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> dict:
    project = projects_service.get_project_for_edit(db, project_id, actor)
    clash = db.scalar(
        select(InfraResource.id).where(
            InfraResource.project_id == project.id,
            InfraResource.side == payload.side,
            InfraResource.name == payload.name,
        )
    )
    if clash is not None:
        raise ConflictError(
            f"Resource '{payload.name}' already exists on the {payload.side.value} side."
        )
    resource = InfraResource(project_id=project.id, **payload.model_dump())
    db.add(resource)
    db.commit()
    db.refresh(resource)
    _audit(
        db,
        "infrastructure.resource_created",
        actor,
        project.id,
        "infra_resource",
        resource.id,
        f"Created {payload.resource_type.value} resource '{resource.name}' on the {payload.side.value} side.",
    )
    return _resource_dict(resource)


@router.post(
    "/projects/{project_id}/infrastructure/import",
    status_code=status.HTTP_201_CREATED,
    summary="Import inventory from CSV",
    description="Header row + data rows. Duplicate (side, name) rows are skipped, not overwritten.",
    responses=WRITE_RESPONSES,
)
def import_infrastructure(
    actor: EngineerUser,
    payload: CsvImportRequest,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> dict:
    project = projects_service.get_project_for_edit(db, project_id, actor)
    try:
        rows = inventory_csv.parse_inventory_csv(payload.csv)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    existing = {
        (_value(resource.side), resource.name) for resource in loader.resources(db, project.id)
    }
    created = 0
    skipped: list[str] = []
    for row in rows:
        key = (row["side"], row["name"])
        if key in existing:
            skipped.append(row["name"])
            continue
        db.add(InfraResource(project_id=project.id, **row))
        existing.add(key)
        created += 1
    db.commit()
    _audit(
        db,
        "infrastructure.inventory_imported",
        actor,
        project.id,
        "infra_resource",
        None,
        f"CSV import: {created} created, {len(skipped)} duplicate(s) skipped.",
    )
    return {"imported": created, "skipped_duplicates": skipped, "total_rows": len(rows)}


@router.get(
    "/projects/{project_id}/infrastructure/export",
    summary="Export inventory as CSV",
    responses=READ_NOT_FOUND,
)
def export_infrastructure(
    actor: CurrentUser,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> Response:
    project = projects_service.get_project_for_view(db, project_id, actor)
    text = inventory_csv.export_inventory_csv(loader.resources(db, project.id))
    return Response(
        content=text,
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="transitionproof-inventory-{project.id}.csv"'
        },
    )


@router.get("/infrastructure/{resource_id}", summary="Get one resource", responses=READ_NOT_FOUND)
def get_infrastructure(
    actor: CurrentUser,
    resource_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> dict:
    return _resource_dict(_resource(db, resource_id, actor, edit=False))


@router.put(
    "/infrastructure/{resource_id}", summary="Edit a resource", responses=WRITE_RESPONSES
)
def update_infrastructure(
    actor: EngineerUser,
    payload: ResourceUpdate,
    resource_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> dict:
    resource = _resource(db, resource_id, actor, edit=True)
    data = payload.model_dump(exclude_unset=True)
    new_name = data.get("name", resource.name)
    new_side = data.get("side", resource.side)
    clash = db.scalar(
        select(InfraResource.id).where(
            InfraResource.project_id == resource.project_id,
            InfraResource.side == new_side,
            InfraResource.name == new_name,
            InfraResource.id != resource.id,
        )
    )
    if clash is not None:
        raise ConflictError(
            f"Resource '{new_name}' already exists on the {_value(new_side)} side."
        )
    for key, value in data.items():
        setattr(resource, key, value)
    db.commit()
    db.refresh(resource)
    _audit(
        db,
        "infrastructure.resource_updated",
        actor,
        resource.project_id,
        "infra_resource",
        resource.id,
        f"Updated resource '{resource.name}' (fields: {', '.join(sorted(data)) or 'none'}).",
    )
    return _resource_dict(resource)


@router.delete(
    "/infrastructure/{resource_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a resource",
    description="Removes the resource, its dependencies and its backup records together.",
    responses=WRITE_RESPONSES,
)
def delete_infrastructure(
    actor: EngineerUser,
    resource_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> Response:
    resource = _resource(db, resource_id, actor, edit=True)
    project_id, name = resource.project_id, resource.name
    db.execute(
        delete(InfraDependency).where(
            or_(InfraDependency.source_id == resource.id, InfraDependency.target_id == resource.id)
        )
    )
    db.execute(delete(MigrationBackup).where(MigrationBackup.resource_id == resource.id))
    db.delete(resource)
    db.commit()
    _audit(
        db,
        "infrastructure.resource_deleted",
        actor,
        project_id,
        "infra_resource",
        resource_id,
        f"Deleted resource '{name}' with its dependency and backup records.",
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --------------------------------------------------------------------------- dependencies
def _dependency_dict(dependency: InfraDependency, names: dict[int, str]) -> dict:
    return {
        "id": dependency.id,
        "project_id": dependency.project_id,
        "source_id": dependency.source_id,
        "target_id": dependency.target_id,
        "source_name": names.get(dependency.source_id),
        "target_name": names.get(dependency.target_id),
        "dependency_type": dependency.dependency_type,
        "notes": dependency.notes,
        "created_at": _iso(dependency.created_at),
    }


@router.get(
    "/projects/{project_id}/dependencies",
    summary="List infrastructure dependencies",
    responses=READ_NOT_FOUND,
)
def list_dependencies(
    actor: CurrentUser,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> dict:
    project = projects_service.get_project_for_view(db, project_id, actor)
    names = {r.id: r.name for r in loader.resources(db, project.id)}
    dependencies = loader.dependencies(db, project.id)
    return {
        "total": len(dependencies),
        "items": [_dependency_dict(dependency, names) for dependency in dependencies],
    }


@router.post(
    "/projects/{project_id}/dependencies",
    status_code=status.HTTP_201_CREATED,
    summary="Add a dependency (source depends on target)",
    responses=WRITE_RESPONSES,
)
def create_dependency(
    actor: EngineerUser,
    payload: DependencyCreate,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> dict:
    project = projects_service.get_project_for_edit(db, project_id, actor)
    if payload.source_id == payload.target_id:
        raise HTTPException(status_code=422, detail="A resource cannot depend on itself.")
    source = db.get(InfraResource, payload.source_id)
    target = db.get(InfraResource, payload.target_id)
    if source is None or target is None or source.project_id != project.id or target.project_id != project.id:
        raise HTTPException(
            status_code=422, detail="Both resources must exist in this project."
        )
    existing = db.scalar(
        select(InfraDependency.id).where(
            InfraDependency.source_id == source.id, InfraDependency.target_id == target.id
        )
    )
    if existing is not None:
        raise ConflictError("This dependency already exists.")
    dependency = InfraDependency(
        project_id=project.id,
        source_id=source.id,
        target_id=target.id,
        dependency_type=payload.dependency_type,
        notes=payload.notes,
    )
    db.add(dependency)
    db.commit()
    db.refresh(dependency)
    _audit(
        db,
        "infrastructure.dependency_created",
        actor,
        project.id,
        "infra_dependency",
        dependency.id,
        f"{source.name} depends on {target.name} ({payload.dependency_type}).",
    )
    return _dependency_dict(dependency, {source.id: source.name, target.id: target.name})


@router.delete(
    "/dependencies/{dependency_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a dependency",
    responses=WRITE_RESPONSES,
)
def delete_dependency(
    actor: EngineerUser,
    dependency_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> Response:
    dependency = db.get(InfraDependency, dependency_id)
    if dependency is None:
        raise NotFoundError("Dependency not found.")
    projects_service.get_project_for_edit(db, dependency.project_id, actor)
    project_id = dependency.project_id
    db.delete(dependency)
    db.commit()
    _audit(
        db,
        "infrastructure.dependency_deleted",
        actor,
        project_id,
        "infra_dependency",
        dependency_id,
        "Dependency removed.",
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/projects/{project_id}/dependency-graph",
    summary="Dependency graph with cycles, missing dependencies and high-impact components",
    responses=READ_NOT_FOUND,
)
def dependency_graph(
    actor: CurrentUser,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> dict:
    project = projects_service.get_project_for_view(db, project_id, actor)
    resources = loader.resources(db, project.id)
    dependencies = loader.dependencies(db, project.id)
    summary = graph.summarise(resources, dependencies)
    summary["nodes"] = [
        {
            "id": resource.id,
            "name": resource.name,
            "resource_type": _value(resource.resource_type),
            "environment": _value(resource.environment),
            "side": _value(resource.side),
        }
        for resource in resources
    ]
    summary["node_count"] = len(resources)
    return summary


@router.get(
    "/infrastructure/{resource_id}/impact",
    summary="Upstream, downstream and failure impact of one resource",
    responses=READ_NOT_FOUND,
)
def resource_impact(
    actor: CurrentUser,
    resource_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> dict:
    resource = _resource(db, resource_id, actor, edit=False)
    resources = loader.resources(db, resource.project_id)
    dependencies = loader.dependencies(db, resource.project_id)
    by_id = {item.id: item for item in resources}
    upstream = graph.upstream_ids(resources, dependencies, resource.id)
    downstream = graph.downstream_ids(resources, dependencies, resource.id)

    def names(ids: set[int]) -> list[dict]:
        return [
            {
                "id": item_id,
                "name": by_id[item_id].name,
                "resource_type": _value(by_id[item_id].resource_type),
                "side": _value(by_id[item_id].side),
            }
            for item_id in sorted(ids)
            if item_id in by_id
        ]

    return {
        "resource_id": resource.id,
        "resource_name": resource.name,
        "depends_on": names(upstream),
        "depended_on_by": names(downstream),
        "failure_impact": names(downstream),
        "failure_impact_count": len(downstream),
    }


# --------------------------------------------------------------------------- risk
@router.get(
    "/projects/{project_id}/migration-risk",
    summary="Migration risk intelligence (rules-based, explainable)",
    responses=READ_NOT_FOUND,
)
def migration_risk(
    actor: CurrentUser,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> dict:
    project = projects_service.get_project_for_view(db, project_id, actor)
    result = loader.project_risk(db, project.id)
    result["generated_at"] = datetime.now(UTC).isoformat()
    return result


# --------------------------------------------------------------------------- cutover validation
def _store_validation(
    db: Session,
    actor,
    project_id: int,
    phase: CutoverPhase,
    result: dict,
) -> CutoverValidation:
    row = CutoverValidation(
        project_id=project_id,
        phase=phase,
        outcome=result["outcome"],
        checks=result["checks"],
        created_by=actor.id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@router.post(
    "/projects/{project_id}/pre-cutover-validation",
    status_code=status.HTTP_201_CREATED,
    summary="Run the pre-cutover validation and get a GO / NO-GO decision",
    description="Any failed check (or a critical risk finding) forces NO-GO. Unverified checks never pass.",
    responses=WRITE_RESPONSES,
)
def pre_cutover_validation(
    actor: EngineerUser,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> dict:
    project = projects_service.get_project_for_edit(db, project_id, actor)
    risk = loader.project_risk(db, project.id)
    result = validation.evaluate_pre_cutover(
        loader.resources(db, project.id),
        loader.dependencies(db, project.id),
        loader.backups(db, project.id),
        loader.evidence_count(db, project.id),
        loader.rollback_dict(loader.latest_rollback(db, project.id)),
        risk,
    )
    row = _store_validation(db, actor, project.id, CutoverPhase.PRE_CUTOVER, result)
    _audit(
        db,
        "migration.pre_cutover_validated",
        actor,
        project.id,
        "cutover_validation",
        row.id,
        f"Pre-cutover validation outcome: {row.outcome}.",
    )
    payload = _validation_dict(row)
    payload["decision_reason"] = result["decision_reason"]
    payload["risk_severity"] = risk["severity"]
    payload["risk_score"] = risk["score"]
    return payload


@router.post(
    "/projects/{project_id}/post-cutover-validation",
    status_code=status.HTTP_201_CREATED,
    summary="Run the post-cutover validation",
    description="Unverified checks are reported as unverified, never as passed.",
    responses=WRITE_RESPONSES,
)
def post_cutover_validation(
    actor: EngineerUser,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> dict:
    project = projects_service.get_project_for_edit(db, project_id, actor)
    result = validation.evaluate_post_cutover(
        loader.resources(db, project.id),
        loader.dependencies(db, project.id),
        loader.backups(db, project.id),
    )
    row = _store_validation(db, actor, project.id, CutoverPhase.POST_CUTOVER, result)
    _audit(
        db,
        "migration.post_cutover_validated",
        actor,
        project.id,
        "cutover_validation",
        row.id,
        f"Post-cutover validation outcome: {row.outcome}.",
    )
    payload = _validation_dict(row)
    payload["decision_reason"] = result["decision_reason"]
    return payload


@router.get(
    "/projects/{project_id}/validations",
    summary="List cutover validations (newest first)",
    responses=READ_NOT_FOUND,
)
def list_validations(
    actor: CurrentUser,
    project_id: int = Path(ge=1),
    phase: CutoverPhase | None = None,
    db: Session = Depends(get_db),
) -> dict:
    project = projects_service.get_project_for_view(db, project_id, actor)
    statement = select(CutoverValidation).where(CutoverValidation.project_id == project.id)
    if phase is not None:
        statement = statement.where(CutoverValidation.phase == phase)
    rows = list(
        db.scalars(
            statement.order_by(CutoverValidation.created_at.desc(), CutoverValidation.id.desc())
        )
    )
    return {"total": len(rows), "items": [_validation_dict(row) for row in rows]}


# --------------------------------------------------------------------------- backups
@router.get(
    "/projects/{project_id}/backups",
    summary="List backup records",
    responses=READ_NOT_FOUND,
)
def list_backups(
    actor: CurrentUser,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> dict:
    project = projects_service.get_project_for_view(db, project_id, actor)
    rows = loader.backups(db, project.id)
    return {"total": len(rows), "items": [_backup_dict(row) for row in rows]}


@router.post(
    "/projects/{project_id}/backups",
    status_code=status.HTTP_201_CREATED,
    summary="Record a backup",
    responses=WRITE_RESPONSES,
)
def create_backup(
    actor: EngineerUser,
    payload: BackupCreate,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> dict:
    project = projects_service.get_project_for_edit(db, project_id, actor)
    resource = db.get(InfraResource, payload.resource_id)
    if resource is None or resource.project_id != project.id:
        raise HTTPException(status_code=422, detail="resource_id must belong to this project.")
    checksum = None
    if payload.checksum_sha256 is not None:
        checksum = normalise_checksum(payload.checksum_sha256)
        if not checksum:
            raise HTTPException(
                status_code=422,
                detail="checksum_sha256 must be a 64-character hexadecimal SHA-256 digest.",
            )
    backup = MigrationBackup(
        project_id=project.id,
        resource_id=resource.id,
        backup_name=payload.backup_name,
        backup_type=payload.backup_type,
        status=payload.status,
        size_bytes=payload.size_bytes,
        checksum_sha256=checksum,
        taken_at=payload.taken_at,
        restore_tested=payload.restore_tested,
        restore_tested_at=utcnow() if payload.restore_tested else None,
        is_simulated=payload.is_simulated,
        notes=payload.notes,
    )
    db.add(backup)
    db.commit()
    db.refresh(backup)
    _audit(
        db,
        "migration.backup_recorded",
        actor,
        project.id,
        "migration_backup",
        backup.id,
        f"Backup '{backup.backup_name}' recorded for {resource.name} (status {_value(backup.status)}).",
    )
    return _backup_dict(backup)


@router.post(
    "/backups/{backup_id}/verify",
    summary="Verify the backup's SHA-256 checksum",
    description="The caller supplies the digest recomputed from the artifact; it must equal the recorded one.",
    responses=WRITE_RESPONSES,
)
def verify_backup(
    actor: EngineerUser,
    payload: BackupVerifyRequest,
    backup_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> dict:
    backup = db.get(MigrationBackup, backup_id)
    if backup is None:
        raise NotFoundError("Backup not found.")
    projects_service.get_project_for_edit(db, backup.project_id, actor)
    recorded = normalise_checksum(backup.checksum_sha256)
    if not recorded:
        raise ConflictError("This backup has no recorded checksum to verify against.")
    supplied = normalise_checksum(payload.checksum)
    if not supplied or supplied != recorded:
        raise ConflictError(
            "Checksum mismatch: the supplied SHA-256 does not match the recorded backup checksum."
        )
    backup.verified_at = utcnow()
    db.commit()
    db.refresh(backup)
    _audit(
        db,
        "migration.backup_verified",
        actor,
        backup.project_id,
        "migration_backup",
        backup.id,
        f"SHA-256 checksum verified for backup '{backup.backup_name}'.",
    )
    return _backup_dict(backup)


@router.post(
    "/backups/{backup_id}/restore-test",
    summary="Record a successful restore test for a backup",
    responses=WRITE_RESPONSES,
)
def restore_test_backup(
    actor: EngineerUser,
    backup_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> dict:
    backup = db.get(MigrationBackup, backup_id)
    if backup is None:
        raise NotFoundError("Backup not found.")
    projects_service.get_project_for_edit(db, backup.project_id, actor)
    backup.restore_tested = True
    backup.restore_tested_at = utcnow()
    db.commit()
    db.refresh(backup)
    _audit(
        db,
        "migration.backup_restore_tested",
        actor,
        backup.project_id,
        "migration_backup",
        backup.id,
        f"Restore test recorded for backup '{backup.backup_name}'.",
    )
    return _backup_dict(backup)


@router.get(
    "/projects/{project_id}/backup-alerts",
    summary="Backup failure and verification alerts",
    responses=READ_NOT_FOUND,
)
def list_backup_alerts(
    actor: CurrentUser,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> dict:
    project = projects_service.get_project_for_view(db, project_id, actor)
    alerts = backup_alerts(loader.resources(db, project.id), loader.backups(db, project.id))
    return {"count": len(alerts), "alerts": alerts}


# --------------------------------------------------------------------------- rollback
@router.post(
    "/projects/{project_id}/rollback-assessments",
    status_code=status.HTTP_201_CREATED,
    summary="Record a rollback readiness assessment",
    description="Six checkboxes; READY only when all six are true. No rollback action is performed.",
    responses=WRITE_RESPONSES,
)
def create_rollback_assessment(
    actor: EngineerUser,
    payload: RollbackCreate,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> dict:
    project = projects_service.get_project_for_edit(db, project_id, actor)
    result = rollback_engine.evaluate_rollback(payload)
    row = RollbackAssessment(
        project_id=project.id,
        status=result["status"],
        checks=result["checks"],
        notes=payload.notes,
        created_by=actor.id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    _audit(
        db,
        "migration.rollback_assessed",
        actor,
        project.id,
        "rollback_assessment",
        row.id,
        f"Rollback readiness: {result['status']}.",
    )
    return {
        "id": row.id,
        "project_id": row.project_id,
        "status": _value(row.status),
        "checks": row.checks,
        "missing": result["missing"],
        "summary": result["summary"],
        "notes": row.notes,
        "created_at": _iso(row.created_at),
    }


@router.get(
    "/projects/{project_id}/rollback-assessment",
    summary="Latest rollback readiness assessment",
    responses=READ_NOT_FOUND,
)
def get_rollback_assessment(
    actor: CurrentUser,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> dict:
    project = projects_service.get_project_for_view(db, project_id, actor)
    assessment = loader.latest_rollback(db, project.id)
    if assessment is None:
        raise NotFoundError("No rollback assessment has been recorded for this project yet.")
    rollback = loader.rollback_dict(assessment)
    return {
        "id": rollback["id"],
        "project_id": rollback["project_id"],
        "status": rollback["status"],
        "checks": rollback["checks"],
        "missing": rollback["missing"],
        "notes": rollback["notes"],
        "created_at": _iso(rollback["created_at"]),
    }


# --------------------------------------------------------------------------- dashboard & report
@router.get(
    "/migration-ops/dashboard",
    summary="Migration operations dashboard",
    description="Aggregated indicators across every project the caller can see.",
)
def migration_operations_dashboard(
    actor: CurrentUser,
    at_risk_only: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict:
    data = reporting.build_dashboard(db, actor)
    if at_risk_only:
        data["projects"] = [row for row in data["projects"] if row["status"] == "at_risk"]
    return data


@router.get(
    "/projects/{project_id}/executive-report",
    summary="Executive migration report (JSON, CSV or PDF)",
    responses=READ_NOT_FOUND,
)
def executive_report(
    actor: CurrentUser,
    project_id: int = Path(ge=1),
    report_format: Literal["json", "pdf", "csv"] = Query(default="json", alias="format"),
    db: Session = Depends(get_db),
) -> Response:
    import json as json_lib

    project = projects_service.get_project_for_view(db, project_id, actor)
    report = reporting.build_executive_report(db, project)
    audit_service.record(
        db,
        action="report.executive_generated",
        actor=actor,
        project_id=project.id,
        entity_type="migration_project",
        entity_id=project.id,
        description=f"Executive migration report generated as {report_format.upper()}.",
        commit=True,
    )
    filename = f"transitionproof-executive-report-project-{project.id}.{report_format}"
    if report_format == "json":
        return Response(
            content=json_lib.dumps(report, default=str),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    if report_format == "csv":
        return Response(
            content=reporting.report_to_csv(report),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    return Response(
        content=reporting.report_to_pdf(report),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
