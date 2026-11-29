"""Readiness assessment table (Phase 10).

APPEND-ONLY BY DESIGN
---------------------
There is no `updated_at` column. An assessment is a statement about a moment: "on 29
November, with this evidence and these findings, the project scored 62.5 and was NOT
READY, because of these four things." Rewriting it later would make the history a lie,
and the history is the artefact a change board reads.

`inputs_fingerprint` is what makes staleness detectable: it is a hash of the inputs that
produced the number. When the live inputs hash differently, the dashboard can say
"this score is out of date" instead of quietly showing an old figure - which is exactly
the failure mode the brief calls out.

KANNADA: ಇದು ಒಂದು ಕ್ಷಣದ ಹೇಳಿಕೆ - "ಇವತ್ತು ಈ ಪುರಾವೆಗಳಿಂದ 62.5, ಮತ್ತು ಏಕೆ". ಹಳೆಯದನ್ನು
ಬದಲಿಸುವುದಿಲ್ಲ. `inputs_fingerprint` ನಿಂದ "ಈ ಅಂಕ ಹಳೆಯದು" ಎಂದು ಗೊತ್ತಾಗುತ್ತದೆ.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, Float, ForeignKey, Index, String, Text
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.assessment_enums import ReadinessLevel
from app.core.time import utcnow
from app.db.base import Base
from app.db.types import UTCDateTime

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.models.project import MigrationProject
    from app.models.user import User

READINESS_LEVEL_COLUMN = SAEnum(
    ReadinessLevel,
    name="readiness_level",
    native_enum=False,
    length=24,
    validate_strings=True,
    values_callable=lambda enum_class: [member.value for member in enum_class],
)


class ReadinessAssessment(Base):
    """One immutable readiness snapshot."""

    __tablename__ = "readiness_assessments"

    __table_args__ = (
        # History view: a project's assessments, newest first.
        Index("ix_readiness_assessments_project_id_created_at", "project_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    project_id: Mapped[int] = mapped_column(
        ForeignKey("migration_projects.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # 0-100, two decimals. Float is honest here: the value is a computed percentage, not
    # money, and the rounding happens once in the engine.
    overall_score: Mapped[float] = mapped_column(Float, nullable=False)
    readiness_level: Mapped[ReadinessLevel] = mapped_column(
        READINESS_LEVEL_COLUMN, nullable=False, index=True
    )

    # [{"dimension": ..., "weight": ..., "score": ..., "weighted_points": ..., "detail": ...}]
    # Stored, not recomputed: a report must show the numbers the engineer saw.
    dimension_scores: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    # Plain sentences, in a stable order. The reason a level was capped.
    blocking_reasons: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    # Counts (failed checks, open critical drifts, ...) and the weights actually applied.
    counts: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    weights: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)

    # SHA-256 over the inputs at assessment time (see the module docstring).
    inputs_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    assessed_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)

    project: Mapped[MigrationProject] = relationship(back_populates="readiness_assessments")
    assessor: Mapped[User | None] = relationship(
        "User", foreign_keys=[assessed_by], lazy="joined"
    )

    def __repr__(self) -> str:  # pragma: no cover
        return (
            f"<ReadinessAssessment id={self.id} project_id={self.project_id} "
            f"score={self.overall_score} level={self.readiness_level.value}>"
        )
