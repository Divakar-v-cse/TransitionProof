"""Request and response schemas for readiness (Phase 10).

`weights` is the one optional input, because the brief asks for a configurable model.
It is validated server-side (every dimension present, non-negative, sum 100) and stored
with the assessment, so a score from last week still explains itself.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.assessment_enums import ReadinessLevel
from app.verification.readiness import DIMENSION_KEYS, validate_weights


class ReadinessAssessmentRequest(BaseModel):
    """Body of POST /api/v1/projects/{id}/readiness-assessment (may be `{}`)."""

    model_config = ConfigDict(extra="forbid")

    weights: dict[str, float] | None = Field(
        default=None,
        description=(
            "Optional weight override. Must contain exactly the ten dimension keys and "
            "sum to 100; anything else is a 422."
        ),
    )
    note: str | None = Field(
        default=None, max_length=2000, description="Optional context stored with the snapshot."
    )

    @field_validator("weights")
    @classmethod
    def _weights_must_be_valid(cls, value: dict[str, float] | None) -> dict[str, float] | None:
        if value is None:
            return None
        try:
            return validate_weights(value)
        except ValueError as exc:
            raise ValueError(f"{exc} Expected keys: {', '.join(DIMENSION_KEYS)}.") from exc


class DimensionScoreRead(BaseModel):
    dimension: str
    weight: float = Field(ge=0, le=100)
    score: float = Field(ge=0, le=100)
    weighted_points: float = Field(ge=0, le=100)
    detail: str


class ReadinessAssessmentRead(BaseModel):
    """One stored assessment, exactly as it was computed."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    overall_score: float = Field(ge=0, le=100)
    readiness_level: ReadinessLevel
    dimension_scores: list[DimensionScoreRead]
    blocking_reasons: list[str]
    counts: dict[str, Any]
    weights: dict[str, float]
    inputs_fingerprint: str
    assessed_by: int | None
    assessor_username: str | None = None
    note: str | None
    created_at: datetime


class ReadinessView(BaseModel):
    """Response for GET /api/v1/projects/{id}/readiness - the current picture.

    `is_stale` is computed live by re-hashing the inputs. A stale assessment is still
    returned (with its timestamp) but flagged, so a UI can say "recalculate" rather than
    presenting an old number as today's.
    """

    project_id: int
    latest: ReadinessAssessmentRead | None
    is_stale: bool
    current_inputs_fingerprint: str
    history_count: int = Field(ge=0)


class ReadinessHistoryItem(BaseModel):
    id: int
    overall_score: float
    readiness_level: ReadinessLevel
    blocking_count: int = Field(ge=0)
    created_at: datetime


class ReadinessHistory(BaseModel):
    items: list[ReadinessHistoryItem]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


class ReadinessSummary(BaseModel):
    """Dashboard payload: latest score, trend, and what blocks it."""

    project_id: int
    latest: ReadinessAssessmentRead | None
    is_stale: bool
    trend: list[ReadinessHistoryItem] = Field(default_factory=list)
    dimension_scores: list[DimensionScoreRead] = Field(default_factory=list)
    blocking_reasons: list[str] = Field(default_factory=list)
    counts: dict[str, Any] = Field(default_factory=dict)
    weights: dict[str, float] = Field(default_factory=dict)


class ReadinessWeightsRead(BaseModel):
    """Response for GET /api/v1/readiness-weights - the defaults a UI can display."""

    dimensions: list[str]
    weights: dict[str, float]
    total: float
