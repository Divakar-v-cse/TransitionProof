"""Verification tables: one row per question asked about a migration, plus its history.

WHY A ROW PER QUESTION, NOT PER EXECUTION
-----------------------------------------
A project has a fixed set of questions ("is EBS encryption on?", "was the restore
tested?"). The *verdict* on a question changes as evidence arrives, but the question
does not. So the row is the question, and every execution writes an immutable
`verification_events` row. Using one row per execution would mean "which is the
current verdict?" is a query every caller has to get right, and a report could pick
the wrong run.

`UNIQUE (project_id, rule_key)` makes that structural: one project cannot hold two
competing answers to the same rule.

WHY `evidence_id` IS NULLABLE
-----------------------------
The brief allows it "only when justified". It is justified twice:
  1. a verification can be created before the proof is uploaded - that is the normal
     order of work, and BLOCKED exists precisely to represent it;
  2. the evidence behind a verdict can be deleted later (admin-only). `ON DELETE SET
     NULL` keeps the verdict and its history, and the engine refuses to re-execute a
     rule whose evidence is gone rather than silently verifying nothing.
`rule_key` is NOT NULL: a verification that cannot name the rule it executes is an
opinion, not a check.

KANNADA: ಒಂದು ಪ್ರಶ್ನೆ = ಒಂದು ಸಾಲು. ಪ್ರತಿ ಬಾರಿ ಓಡಿಸಿದಾಗ `verification_events` ನಲ್ಲಿ
ಹೊಸ ಸಾಲು ಬರುತ್ತದೆ (ಅಳಿಸಲಾಗದ ಇತಿಹಾಸ). `evidence_id` null ಆಗಿರಬಹುದು - ಏಕೆಂದರೆ
ಪುರಾವೆ ಬರುವ ಮೊದಲೇ ಪ್ರಶ್ನೆ ಸೃಷ್ಟಿಸಬಹುದು (ಅದಕ್ಕೇ BLOCKED status ಇದೆ).
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.assessment_enums import Severity, VerificationStatus, VerificationType
from app.core.time import utcnow
from app.db.base import Base
from app.db.types import UTCDateTime

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.models.evidence import Evidence
    from app.models.project import MigrationProject
    from app.models.user import User

VERIFICATION_TYPE_COLUMN = SAEnum(
    VerificationType,
    name="verification_type",
    native_enum=False,
    length=40,
    validate_strings=True,
    values_callable=lambda enum_class: [member.value for member in enum_class],
)

VERIFICATION_STATUS_COLUMN = SAEnum(
    VerificationStatus,
    name="verification_status",
    native_enum=False,
    length=20,
    validate_strings=True,
    values_callable=lambda enum_class: [member.value for member in enum_class],
)

SEVERITY_COLUMN = SAEnum(
    Severity,
    name="severity",
    native_enum=False,
    length=12,
    validate_strings=True,
    values_callable=lambda enum_class: [member.value for member in enum_class],
)


class Verification(Base):
    """One rule, applied to one project."""

    __tablename__ = "verifications"

    __table_args__ = (
        # One answer per question per project. The service still pre-checks to return
        # a friendly 409; this constraint is what makes it true under concurrency.
        UniqueConstraint("project_id", "rule_key", name="uq_verifications_project_id_rule_key"),
        # The list endpoint's query: this project's verifications by type.
        Index("ix_verifications_project_id_verification_type", "project_id", "verification_type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    project_id: Mapped[int] = mapped_column(
        ForeignKey("migration_projects.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # PINNED evidence: set only when a caller names a file explicitly. While it is set,
    # every execution uses that file - the caller's choice is honoured.
    evidence_id: Mapped[int | None] = mapped_column(
        ForeignKey("evidence.id", ondelete="SET NULL"), nullable=True, index=True
    )

    # EVIDENCE THE LAST RUN ACTUALLY READ. Written by `execute`, never by a caller.
    #
    # These two columns exist separately because of a bug an integration test caught:
    # the first version wrote the auto-picked file into `evidence_id`, which silently
    # turned "the newest suitable document" into "the document that existed at 10:41".
    # A corrected upload could then never be verified - the exact staleness this product
    # exists to expose. Pin is a decision; last_evidence_id is an observation.
    last_evidence_id: Mapped[int | None] = mapped_column(
        ForeignKey("evidence.id", ondelete="SET NULL"), nullable=True, index=True
    )

    verification_type: Mapped[VerificationType] = mapped_column(
        VERIFICATION_TYPE_COLUMN, nullable=False, index=True
    )

    # Which deterministic rule this row executes. The rule owns the expectation; the
    # row owns the disposition. Without this key, "PASSED" would mean "a human said so".
    rule_key: Mapped[str] = mapped_column(String(80), nullable=False, index=True)

    verification_name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Snapshots taken at execution time: what the rule demanded and what it observed.
    # Stored as text so a two-year-old report reproduces exactly what was compared,
    # even after the rule's wording is improved.
    expected_result: Mapped[str | None] = mapped_column(Text, nullable=True)
    actual_result: Mapped[str | None] = mapped_column(Text, nullable=True)

    status: Mapped[VerificationStatus] = mapped_column(
        VERIFICATION_STATUS_COLUMN,
        nullable=False,
        default=VerificationStatus.PENDING,
        server_default=VerificationStatus.PENDING.value,
        index=True,
    )

    severity: Mapped[Severity] = mapped_column(
        SEVERITY_COLUMN, nullable=False, default=Severity.MEDIUM, server_default=Severity.MEDIUM.value
    )

    # Who last executed it. RESTRICT: history must always name a real person.
    verified_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    verification_date: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Machine-readable output of the last execution: the predicate, the observed
    # value, and a stable `reason` code ("evidence_missing", "field_missing", ...).
    # JSON, not columns, because each rule family records different evidence.
    details: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utcnow, onupdate=utcnow
    )

    project: Mapped[MigrationProject] = relationship(back_populates="verifications")
    evidence: Mapped[Evidence | None] = relationship(
        "Evidence", foreign_keys=[evidence_id], lazy="joined"
    )
    last_evidence: Mapped[Evidence | None] = relationship(
        "Evidence", foreign_keys=[last_evidence_id], lazy="joined"
    )
    verifier: Mapped[User | None] = relationship("User", foreign_keys=[verified_by], lazy="joined")
    events: Mapped[list[VerificationEvent]] = relationship(
        back_populates="verification",
        cascade="all, delete-orphan",
        passive_deletes=False,
        order_by="VerificationEvent.id",
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"<Verification id={self.id} project_id={self.project_id} rule={self.rule_key!r} "
            f"status={self.status.value if self.status else None}>"
        )


class VerificationEvent(Base):
    """Append-only history: every status change, who caused it, and why.

    Never updated, never deleted by the application. A verification's story has to
    survive the row's current value - that is the whole point of an audit product.

    KANNADA: ಇದು ಚರಿತ್ರೆ. ಯಾವಾಗ, ಯಾರು, ಯಾಕೆ status ಬದಲಾಯಿತು ಎಂದು ಪ್ರತಿ ಬಾರಿ ಹೊಸ ಸಾಲು.
    ಹಳೆಯ ಸಾಲನ್ನು ಎಂದಿಗೂ ಬದಲಿಸುವುದಿಲ್ಲ.
    """

    __tablename__ = "verification_events"

    __table_args__ = (
        Index("ix_verification_events_verification_id_id", "verification_id", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    verification_id: Mapped[int] = mapped_column(
        ForeignKey("verifications.id", ondelete="CASCADE"), nullable=False, index=True
    )

    from_status: Mapped[VerificationStatus | None] = mapped_column(
        VERIFICATION_STATUS_COLUMN, nullable=True
    )
    to_status: Mapped[VerificationStatus] = mapped_column(
        VERIFICATION_STATUS_COLUMN, nullable=False
    )

    # "executed", "manual_override", "evidence_missing", ... - a code, plus the text a
    # human needs. SET NULL so history survives a user row's deletion in principle;
    # in practice users are deactivated, never deleted (ADR-011).
    reason: Mapped[str | None] = mapped_column(String(60), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    actor_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)

    verification: Mapped[Verification] = relationship(back_populates="events")
    actor: Mapped[User | None] = relationship("User", foreign_keys=[actor_id], lazy="joined")
