"""Risk and remediation tables (Phase 9).

A RISK MUST HAVE A SOURCE
-------------------------
`source_type` + `source_id` + `rule_key` are NOT NULL, and `dedupe_key` is unique per
project. That combination is a promise: every risk points at the verification, drift
record or evidence gap that produced it, and the same finding can never be filed twice.
A risk with no traceable source would be an opinion rendered as data - exactly what the
brief forbids and what this product exists to avoid.

WHY `dedupe_key` IS A COLUMN AND NOT A CONSTRAINT ON THREE COLUMNS
-----------------------------------------------------------------
`source_id` is nullable (an evidence gap has no row id). A database UNIQUE over
(project, rule, type, source_id) would not dedupe NULLs - SQLite and PostgreSQL both
treat NULLs as distinct - so the same missing-evidence risk would multiply on every
assessment. One deterministic text key sidesteps that and makes the rule obvious.

KANNADA: ಪ್ರತಿ risk ಗೆ ಮೂಲ ಇರಬೇಕು (ಯಾವ verification/drift/evidence ಕೊರತೆ). ಒಂದೇ
ಕಾರಣದಿಂದ ಎರಡು risk ಸೃಷ್ಟಿಯಾಗದಂತೆ `dedupe_key` - ಏಕೆಂದರೆ NULL ಬೆಲೆಗಳನ್ನು database
unique ತಡೆಯುವುದಿಲ್ಲ.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.assessment_enums import (
    RISK_SCALE_MAX,
    RISK_SCALE_MIN,
    RiskCategory,
    RiskLevel,
    RiskStatus,
    Severity,
)
from app.core.time import utcnow
from app.db.base import Base
from app.db.types import UTCDateTime

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.models.project import MigrationProject
    from app.models.user import User

RISK_CATEGORY_COLUMN = SAEnum(
    RiskCategory,
    name="risk_category",
    native_enum=False,
    length=24,
    validate_strings=True,
    values_callable=lambda enum_class: [member.value for member in enum_class],
)

RISK_STATUS_COLUMN = SAEnum(
    RiskStatus,
    name="risk_status",
    native_enum=False,
    length=16,
    validate_strings=True,
    values_callable=lambda enum_class: [member.value for member in enum_class],
)

RISK_LEVEL_COLUMN = SAEnum(
    RiskLevel,
    name="risk_level",
    native_enum=False,
    length=20,
    validate_strings=True,
    values_callable=lambda enum_class: [member.value for member in enum_class],
)

RISK_SEVERITY_COLUMN = SAEnum(
    Severity,
    name="severity",
    native_enum=False,
    length=12,
    validate_strings=True,
    values_callable=lambda enum_class: [member.value for member in enum_class],
)


class Risk(Base):
    """One identified risk, its score, its owner and its remediation plan."""

    __tablename__ = "risks"

    __table_args__ = (
        UniqueConstraint("project_id", "dedupe_key", name="uq_risks_project_id_dedupe_key"),
        # The 1-5 scale is a database rule too, not only a Pydantic rule: a migration or a
        # script that bypasses the API must not be able to store probability 9.
        CheckConstraint(
            f"probability >= {RISK_SCALE_MIN} AND probability <= {RISK_SCALE_MAX}",
            name="probability_in_scale",
        ),
        CheckConstraint(
            f"impact >= {RISK_SCALE_MIN} AND impact <= {RISK_SCALE_MAX}",
            name="impact_in_scale",
        ),
        Index("ix_risks_project_id_status", "project_id", "status"),
        Index("ix_risks_project_id_risk_level", "project_id", "risk_level"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    project_id: Mapped[int] = mapped_column(
        ForeignKey("migration_projects.id", ondelete="CASCADE"), nullable=False, index=True
    )

    risk_name: Mapped[str] = mapped_column(String(240), nullable=False)
    risk_category: Mapped[RiskCategory] = mapped_column(
        RISK_CATEGORY_COLUMN, nullable=False, index=True
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)

    # Provenance. `source_id` is null only for evidence-gap risks, which have no row.
    source_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    source_id: Mapped[int | None] = mapped_column(nullable=True)
    rule_key: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    dedupe_key: Mapped[str] = mapped_column(String(160), nullable=False)

    # The two axes, each 1-5, and their product (stored so reports never recompute).
    probability: Mapped[int] = mapped_column(Integer, nullable=False)
    impact: Mapped[int] = mapped_column(Integer, nullable=False)
    risk_score: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    risk_level: Mapped[RiskLevel] = mapped_column(RISK_LEVEL_COLUMN, nullable=False, index=True)

    # Mirrors the worst input severity, so a dashboard can colour a row without deriving.
    severity: Mapped[Severity] = mapped_column(RISK_SEVERITY_COLUMN, nullable=False)

    status: Mapped[RiskStatus] = mapped_column(
        RISK_STATUS_COLUMN,
        nullable=False,
        default=RiskStatus.OPEN,
        server_default=RiskStatus.OPEN.value,
        index=True,
    )

    # Everything the brief asks a remediation recommendation to contain.
    why_it_matters: Mapped[str] = mapped_column(Text, nullable=False)
    business_impact: Mapped[str] = mapped_column(Text, nullable=False)
    recommended_action: Mapped[str] = mapped_column(Text, nullable=False)
    mitigation_plan: Mapped[str | None] = mapped_column(Text, nullable=True)
    priority: Mapped[str] = mapped_column(String(20), nullable=False)
    responsible_role: Mapped[str] = mapped_column(String(60), nullable=False)
    verification_requirement: Mapped[str] = mapped_column(Text, nullable=False)

    assigned_to: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )

    detected_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utcnow, onupdate=utcnow
    )

    project: Mapped[MigrationProject] = relationship(back_populates="risks")
    assignee: Mapped[User | None] = relationship("User", foreign_keys=[assigned_to], lazy="joined")
    remediation_tasks: Mapped[list[RemediationTask]] = relationship(
        back_populates="risk",
        cascade="all, delete-orphan",
        passive_deletes=False,
        order_by="RemediationTask.id",
    )

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"<Risk id={self.id} project_id={self.project_id} name={self.risk_name!r} "
            f"score={self.risk_score} level={self.risk_level.value} status={self.status.value}>"
        )


class RemediationTask(Base):
    """A concrete action that mitigates one risk.

    Separate from `Risk.mitigation_plan` on purpose: the plan is a paragraph, the tasks
    are things that can be assigned, started and finished. A readiness report cares about
    "is anything still open", which is a row count, not a text search.
    """

    __tablename__ = "remediation_tasks"

    __table_args__ = (Index("ix_remediation_tasks_project_id_status", "project_id", "status"),)

    id: Mapped[int] = mapped_column(primary_key=True)

    risk_id: Mapped[int] = mapped_column(
        ForeignKey("risks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[int] = mapped_column(
        ForeignKey("migration_projects.id", ondelete="CASCADE"), nullable=False, index=True
    )

    title: Mapped[str] = mapped_column(String(240), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    priority: Mapped[str] = mapped_column(String(20), nullable=False)
    owner_role: Mapped[str] = mapped_column(String(60), nullable=False)
    verification_requirement: Mapped[str] = mapped_column(Text, nullable=False)

    status: Mapped[RiskStatus] = mapped_column(
        RISK_STATUS_COLUMN,
        nullable=False,
        default=RiskStatus.OPEN,
        server_default=RiskStatus.OPEN.value,
        index=True,
    )

    assigned_to: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utcnow, onupdate=utcnow
    )

    risk: Mapped[Risk] = relationship(back_populates="remediation_tasks")
