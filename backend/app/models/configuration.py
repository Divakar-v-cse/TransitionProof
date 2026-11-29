"""Configuration snapshots and drift records (Phase 8).

TWO TABLES, TWO JOBS
--------------------
`configuration_snapshots` stores *what someone said the configuration is*. It is
append-only: a corrected export is a new version, never an edit. Editing in place would
make every earlier drift report unexplainable ("compared against what, exactly?").

`drift_records` stores *the differences found between two snapshots*. Also append-only
in spirit: a resolved record keeps its row, and a re-detection after the fix creates a
new record. That is what lets the product answer "when did this go away?".

WHY `side` EXISTS
-----------------
Drift needs two documents. Storing them as one JSON blob with `expected` and `actual`
keys would look simpler, but then a project could hold only ONE pair and could never
keep history. Two rows on two sides - `expected` and `actual` - keep every version.

KANNADA: `configuration_snapshots` = "ನಾವು ಹೇಳಿದ configuration"; append-only, ತಿದ್ದಿದರೆ
ಹೊಸ version. `drift_records` = ಎರಡು snapshot ನಡುವಿನ ವ್ಯತ್ಯಾಸ. ಹಳೆಯದನ್ನು ಅಳಿಸುವುದಿಲ್ಲ.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.assessment_enums import (
    ConfigurationType,
    DriftStatus,
    DriftType,
    Severity,
)
from app.core.time import utcnow
from app.db.base import Base
from app.db.types import UTCDateTime

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.models.project import MigrationProject
    from app.models.user import User

CONFIGURATION_TYPE_COLUMN = SAEnum(
    ConfigurationType,
    name="configuration_type",
    native_enum=False,
    length=20,
    validate_strings=True,
    values_callable=lambda enum_class: [member.value for member in enum_class],
)

DRIFT_TYPE_COLUMN = SAEnum(
    DriftType,
    name="drift_type",
    native_enum=False,
    length=24,
    validate_strings=True,
    values_callable=lambda enum_class: [member.value for member in enum_class],
)

DRIFT_STATUS_COLUMN = SAEnum(
    DriftStatus,
    name="drift_status",
    native_enum=False,
    length=16,
    validate_strings=True,
    values_callable=lambda enum_class: [member.value for member in enum_class],
)

# Reuse the SAME database enum type name as Phase 7 so both tables share one domain
# (`severity`), instead of two identically-valued columns that could drift apart.
DRIFT_SEVERITY_COLUMN = SAEnum(
    Severity,
    name="severity",
    native_enum=False,
    length=12,
    validate_strings=True,
    values_callable=lambda enum_class: [member.value for member in enum_class],
)


class ConfigurationSnapshot(Base):
    """One version of one configuration document, on one side of the comparison."""

    __tablename__ = "configuration_snapshots"

    __table_args__ = (
        # Two uploads cannot claim the same version of the same document: "version 3"
        # has to mean one thing.
        UniqueConstraint(
            "project_id",
            "configuration_name",
            "side",
            "version",
            name="uq_configuration_snapshots_project_id_configuration_name_side_version",
        ),
        # The detection query: newest snapshot per (project, type, side).
        Index(
            "ix_configuration_snapshots_project_id_configuration_type_side",
            "project_id",
            "configuration_type",
            "side",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    project_id: Mapped[int] = mapped_column(
        ForeignKey("migration_projects.id", ondelete="CASCADE"), nullable=False, index=True
    )

    configuration_name: Mapped[str] = mapped_column(String(120), nullable=False)
    configuration_type: Mapped[ConfigurationType] = mapped_column(
        CONFIGURATION_TYPE_COLUMN, nullable=False, index=True
    )

    # "expected" or "actual". A plain two-value string rather than an enum: it is a
    # position in a comparison, not a domain concept, and a typo is caught by the schema.
    side: Mapped[str] = mapped_column(String(10), nullable=False, index=True)

    # Free text, e.g. "aws-ap-south-1" or "on-prem-chennai". Kept for humans and reports.
    environment: Mapped[str] = mapped_column(String(80), nullable=False)
    version: Mapped[int] = mapped_column(nullable=False, default=1)

    configuration_data: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)

    # SHA-256 of the canonical JSON (sorted keys). Lets a drift report prove which exact
    # document it compared, and makes re-uploading an identical file detectable.
    checksum: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    uploaded_by: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)

    project: Mapped[MigrationProject] = relationship(back_populates="configurations")
    uploader: Mapped[User] = relationship("User", foreign_keys=[uploaded_by], lazy="joined")

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"<ConfigurationSnapshot id={self.id} project_id={self.project_id} "
            f"name={self.configuration_name!r} side={self.side} v{self.version}>"
        )


class DriftRecord(Base):
    """One difference found by one detection run."""

    __tablename__ = "drift_records"

    __table_args__ = (
        Index("ix_drift_records_project_id_status_severity", "project_id", "status", "severity"),
        Index("ix_drift_records_run_id", "run_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    # Groups every record produced by one POST /drift-detection call, so a UI can show
    # "run of 29 Nov, 6 differences" instead of 300 unordered rows.
    run_id: Mapped[str] = mapped_column(String(32), nullable=False)

    project_id: Mapped[int] = mapped_column(
        ForeignKey("migration_projects.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # The ACTUAL snapshot the comparison ran against...
    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("configuration_snapshots.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # ...and the EXPECTED one. RESTRICT would block deleting a snapshot someone compared
    # against; CASCADE keeps the pair consistent. Never deleted through the API anyway.
    expected_snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("configuration_snapshots.id", ondelete="CASCADE"), nullable=False, index=True
    )

    configuration_type: Mapped[ConfigurationType] = mapped_column(
        CONFIGURATION_TYPE_COLUMN, nullable=False, index=True
    )

    drift_type: Mapped[DriftType] = mapped_column(DRIFT_TYPE_COLUMN, nullable=False, index=True)

    # The named thing that differs: a resource name, or the top-level object.
    resource_name: Mapped[str] = mapped_column(String(200), nullable=False)
    # The dotted path inside the document, e.g. "storage.encryption_enabled".
    configuration_path: Mapped[str] = mapped_column(String(400), nullable=False, index=True)

    expected_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    actual_value: Mapped[str | None] = mapped_column(Text, nullable=True)

    severity: Mapped[Severity] = mapped_column(DRIFT_SEVERITY_COLUMN, nullable=False, index=True)
    # Which rule produced the severity - so "why is this critical?" is answerable.
    severity_reason: Mapped[str] = mapped_column(String(120), nullable=False)

    status: Mapped[DriftStatus] = mapped_column(
        DRIFT_STATUS_COLUMN,
        nullable=False,
        default=DriftStatus.NEW,
        server_default=DriftStatus.NEW.value,
        index=True,
    )

    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    detected_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utcnow, onupdate=utcnow
    )

    project: Mapped[MigrationProject] = relationship(back_populates="drifts")
    snapshot: Mapped[ConfigurationSnapshot] = relationship(
        foreign_keys=[snapshot_id], lazy="joined"
    )
    expected_snapshot: Mapped[ConfigurationSnapshot] = relationship(
        foreign_keys=[expected_snapshot_id], lazy="joined"
    )
    resolver: Mapped[User | None] = relationship(
        "User", foreign_keys=[resolved_by], lazy="joined"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"<DriftRecord id={self.id} path={self.configuration_path!r} "
            f"type={self.drift_type.value} severity={self.severity.value} "
            f"status={self.status.value}>"
        )
