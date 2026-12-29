"""Migration Assurance tables: inventory, dependencies, backups, validations, rollback.

These five tables extend the existing project-centred schema. They follow the same rules as
the earlier models: integer primary keys, ``UTCDateTime`` timestamps, string enums stored
as VARCHAR (``native_enum=False``), foreign keys into ``migration_projects`` with CASCADE so
deleting a project removes everything that only made sense inside it.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.core.migration_enums import (
    BackupStatus,
    CutoverPhase,
    EnvironmentClass,
    ResourceSide,
    ResourceType,
    RollbackStatus,
)
from app.core.time import utcnow
from app.db.base import Base
from app.db.types import UTCDateTime


def _enum(enum_cls: type, name: str, length: int) -> SAEnum:
    return SAEnum(
        enum_cls,
        name=name,
        native_enum=False,
        length=length,
        validate_strings=True,
        values_callable=lambda members: [member.value for member in members],
    )


class InfraResource(Base):
    """One inventory record: a server, VM, application, database, storage or network item.

    ``side`` separates the source estate from the target estate inside one project, which
    is what lets the validation modules pair ``srv-001`` on-premises with ``srv-001`` in
    the cloud and compare them.
    """

    __tablename__ = "infra_resources"
    __table_args__ = (
        UniqueConstraint("project_id", "side", "name", name="uq_infra_resources_project_side_name"),
        Index("ix_infra_resources_project_type", "project_id", "resource_type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("migration_projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    resource_type: Mapped[ResourceType] = mapped_column(
        _enum(ResourceType, "infra_resource_type", 30), nullable=False
    )
    environment: Mapped[EnvironmentClass] = mapped_column(
        _enum(EnvironmentClass, "infra_environment_class", 20),
        nullable=False,
        default=EnvironmentClass.PRODUCTION,
    )
    side: Mapped[ResourceSide] = mapped_column(
        _enum(ResourceSide, "infra_resource_side", 10), nullable=False
    )
    os_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    cpu_cores: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ram_gb: Mapped[float | None] = mapped_column(Float, nullable=True)
    storage_gb: Mapped[float | None] = mapped_column(Float, nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    location: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # Three nullable "facts": None means not verified yet and is reported as unverified,
    # never as passed.
    encryption_at_rest: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    network_verified: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    health_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utcnow, onupdate=utcnow
    )


class InfraDependency(Base):
    """``source_id`` depends on ``target_id`` (web server -> application -> database)."""

    __tablename__ = "infra_dependencies"
    __table_args__ = (
        UniqueConstraint("source_id", "target_id", name="uq_infra_dependencies_source_target"),
        Index("ix_infra_dependencies_project", "project_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("migration_projects.id", ondelete="CASCADE"), nullable=False
    )
    source_id: Mapped[int] = mapped_column(
        ForeignKey("infra_resources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target_id: Mapped[int] = mapped_column(
        ForeignKey("infra_resources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    dependency_type: Mapped[str] = mapped_column(
        String(30), nullable=False, default="network", server_default="network"
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)


class MigrationBackup(Base):
    """A backup record for one infrastructure resource (real or clearly labelled simulated)."""

    __tablename__ = "migration_backups"
    __table_args__ = (Index("ix_migration_backups_project_resource", "project_id", "resource_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("migration_projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    resource_id: Mapped[int] = mapped_column(
        ForeignKey("infra_resources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    backup_name: Mapped[str] = mapped_column(String(150), nullable=False)
    backup_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default="full", server_default="full"
    )
    status: Mapped[BackupStatus] = mapped_column(
        _enum(BackupStatus, "backup_status", 20),
        nullable=False,
        default=BackupStatus.VALID,
    )
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    checksum_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    taken_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    restore_tested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    restore_tested_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)


class CutoverValidation(Base):
    """An append-only record of one pre-cutover or post-cutover validation run."""

    __tablename__ = "cutover_validations"
    __table_args__ = (
        Index("ix_cutover_validations_project_phase", "project_id", "phase", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("migration_projects.id", ondelete="CASCADE"), nullable=False
    )
    phase: Mapped[CutoverPhase] = mapped_column(
        _enum(CutoverPhase, "cutover_phase", 20), nullable=False
    )
    # "go" / "go_with_conditions" / "no_go" for pre-cutover; "passed" / "passed_with_warnings"
    # / "failed" / "unverified" for post-cutover.
    outcome: Mapped[str] = mapped_column(String(30), nullable=False)
    checks: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)


class RollbackAssessment(Base):
    """An append-only rollback readiness assessment."""

    __tablename__ = "rollback_assessments"
    __table_args__ = (Index("ix_rollback_assessments_project", "project_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("migration_projects.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[RollbackStatus] = mapped_column(
        _enum(RollbackStatus, "rollback_status", 20), nullable=False
    )
    checks: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
