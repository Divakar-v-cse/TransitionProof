"""MigrationProject table: one row per infrastructure migration being verified.

WHY THIS TABLE IS THE CENTRE OF THE PRODUCT
-------------------------------------------
Everything else hangs off it: evidence belongs to a project, verification runs
belong to a project, risks belong to a project. If the project row is wrong, every
report downstream is wrong.

KANNADA: ಒಂದು migration ಕಾರ್ಯಯೋಜನೆ = ಒಂದು ಸಾಲು (row). Evidence, checks, risks,
reports ಎಲ್ಲವೂ ಈ project ಗೆ ಸೇರಿದವು.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import Date, ForeignKey, Index, String, Text
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import ProjectStatus
from app.core.time import utcnow
from app.db.base import Base
from app.db.types import UTCDateTime

if TYPE_CHECKING:  # pragma: no cover - typing only, no runtime import cycle
    from app.models.configuration import ConfigurationSnapshot, DriftRecord
    from app.models.evidence import Evidence
    from app.models.project_member import ProjectMember
    from app.models.readiness import ReadinessAssessment
    from app.models.risk import Risk
    from app.models.user import User
    from app.models.verification import Verification

# A VARCHAR + CHECK constraint, NOT a native ENUM type.
# Native enums (PostgreSQL `CREATE TYPE`) cannot be altered without a migration
# dance, and SQLite has none at all. `native_enum=False` gives identical behaviour
# on both engines while still rejecting values outside the Python enum.
# `values_callable` stores "draft" (the value) instead of "DRAFT" (the name),
# so raw SQL and the API agree.
PROJECT_STATUS_TYPE = SAEnum(
    ProjectStatus,
    name="project_status",
    native_enum=False,
    length=32,
    validate_strings=True,
    values_callable=lambda enum_class: [member.value for member in enum_class],
)


class MigrationProject(Base):
    """A single on-premises-to-cloud migration project."""

    __tablename__ = "migration_projects"

    # Left-margin indexes that exist for real queries, not for symmetry:
    #   (owner_id, status) - "my active projects", the default engineer view
    #   status             - the dashboard filter
    __table_args__ = (
        Index("ix_migration_projects_owner_id_status", "owner_id", "status"),
    )

    # Primary key: unique, never reused, never edited by a user.
    id: Mapped[int] = mapped_column(primary_key=True)

    # Unique: two migrations with the same name are indistinguishable in a
    # dashboard and in an audit report. A duplicate now returns 409 instead of
    # silently creating a second "Production cutover".
    project_name: Mapped[str] = mapped_column(
        String(120), unique=True, index=True, nullable=False
    )

    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    source_environment: Mapped[str] = mapped_column(String(80), nullable=False)
    target_environment: Mapped[str] = mapped_column(String(80), nullable=False)
    cloud_provider: Mapped[str] = mapped_column(
        String(40), nullable=False, default="aws", server_default="aws"
    )
    database_type: Mapped[str] = mapped_column(String(40), nullable=False)

    # The application being migrated ("shop.example.com"), as opposed to the
    # infrastructure it runs on. Nullable at the storage layer because rows created
    # before Phase 5 have no value; the API requires it for anything new.
    application_name: Mapped[str | None] = mapped_column(String(150), nullable=True)

    # A calendar day, not a timestamp: cutover windows are agreed as dates, and a
    # timezone-shifted "2026-03-01T00:00Z" would display as 29 February in IST.
    migration_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    status: Mapped[ProjectStatus] = mapped_column(
        PROJECT_STATUS_TYPE,
        nullable=False,
        default=ProjectStatus.DRAFT,
        server_default=ProjectStatus.DRAFT.value,
        index=True,
    )

    # OWNERSHIP. Every project has exactly one accountable person.
    # RESTRICT: a user who still owns projects cannot be deleted, which protects
    # the audit trail (in practice we deactivate instead of deleting at all).
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    # lazy="joined" because every project response includes the owner's name.
    # Without it, listing 50 projects would issue 50 extra SELECTs (the classic
    # N+1 query bug).
    owner: Mapped[User] = relationship("User", foreign_keys=[owner_id], lazy="joined")

    # Assigned collaborators. The owner is implicit and is NOT stored here, so
    # there is exactly one source of truth for "who owns this".
    members: Mapped[list[ProjectMember]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        passive_deletes=False,
    )

    # Evidence rows (Phase 6). `delete-orphan` means the ORM deletes the rows when the
    # project goes; the FILES on disk are removed by `services/projects.delete_project`,
    # because a database cascade cannot reach a filesystem.
    evidence: Mapped[list[Evidence]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        passive_deletes=False,
    )

    # Verification rows (Phase 7). Same rule as evidence: the ORM removes the rows with
    # the project, and their history rows go with them (their own FK is CASCADE).
    verifications: Mapped[list[Verification]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        passive_deletes=False,
    )

    # Phase 8: configuration snapshots and the drift found between them. Deleting a
    # project removes both, because neither has meaning without it.
    configurations: Mapped[list[ConfigurationSnapshot]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        passive_deletes=False,
    )
    drifts: Mapped[list[DriftRecord]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        passive_deletes=False,
    )

    # Phase 9: risks derived from the findings above.
    risks: Mapped[list[Risk]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        passive_deletes=False,
    )

    # Phase 10: append-only readiness snapshots.
    readiness_assessments: Mapped[list[ReadinessAssessment]] = relationship(
        back_populates="project",
        cascade="all, delete-orphan",
        passive_deletes=False,
    )

    # Python-side defaults (microsecond precision) instead of database DEFAULTs:
    # SQLite's CURRENT_TIMESTAMP has one-second resolution, which makes
    # created_at == updated_at in tests and hides real changes.
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utcnow, onupdate=utcnow
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"<MigrationProject id={self.id} name={self.project_name!r} "
            f"status={self.status.value if self.status else None} "
            f"owner_id={self.owner_id}>"
        )
