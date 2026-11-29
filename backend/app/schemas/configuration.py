"""Request and response schemas for configuration snapshots and drift (Phase 8).

WHY `configuration_data` IS VALIDATED AS A NON-EMPTY OBJECT
-----------------------------------------------------------
`{}` compares equal to `{}` and reports zero drift, which reads as "perfect match". An
empty document is not a configuration - it is a failed export. Refusing it at the edge
prevents the most misleading possible result.

KANNADA: ಖಾಲಿ JSON ಎಂದರೆ "ಎಲ್ಲ ಸರಿ" ಎಂದು ತೋರಿಸುತ್ತದೆ - ಅದು ಸುಳ್ಳು. ಆದ್ದರಿಂದ ಖಾಲಿ
configuration ಅನ್ನು ಇಲ್ಲಿ ನೇರವಾಗಿ ನಿರಾಕರಿಸುತ್ತೇವೆ.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.core.assessment_enums import (
    DRIFT_STATUS_TRANSITIONS,
    ConfigurationType,
    DriftStatus,
    DriftType,
    Severity,
)

Side = Literal["expected", "actual"]

ConfigName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
EnvironmentLabel = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class ConfigurationSnapshotCreate(BaseModel):
    """Body of POST /api/v1/projects/{id}/configurations."""

    model_config = ConfigDict(extra="forbid")

    configuration_name: ConfigName = Field(examples=["checkout-target"])
    configuration_type: ConfigurationType
    side: Side = Field(
        description="`expected` = the requirement, `actual` = what the platform reports."
    )
    environment: EnvironmentLabel = Field(examples=["aws-ap-south-1"])
    version: int | None = Field(
        default=None,
        ge=1,
        description="Omit to auto-assign the next version for this name and side.",
    )
    configuration_data: dict[str, Any] = Field(
        description="The configuration document itself, as JSON.",
        examples=[{"storage": {"encryption_enabled": True}, "compute": {"instance_type": "t3.medium"}}],
    )

    @field_validator("configuration_data")
    @classmethod
    def _must_not_be_empty(cls, value: dict[str, Any]) -> dict[str, Any]:
        if not value:
            raise ValueError(
                "configuration_data cannot be empty: an empty document would report "
                "zero drift, which is indistinguishable from a perfect match."
            )
        return value


class ConfigurationSnapshotRead(BaseModel):
    """Full snapshot, including the document."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    configuration_name: str
    configuration_type: ConfigurationType
    side: Side
    environment: str
    version: int
    checksum: str
    uploaded_by: int
    uploader_username: str | None = None
    configuration_data: dict[str, Any]
    created_at: datetime


class ConfigurationSnapshotListItem(BaseModel):
    """List row: metadata only. A dashboard does not need every document's bytes."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    configuration_name: str
    configuration_type: ConfigurationType
    side: Side
    environment: str
    version: int
    checksum: str
    uploaded_by: int
    uploader_username: str | None = None
    created_at: datetime


class ConfigurationSnapshotList(BaseModel):
    items: list[ConfigurationSnapshotListItem]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


class DriftDetectionRequest(BaseModel):
    """Body of POST /api/v1/projects/{id}/drift-detection - all fields optional.

    With no body at all, every configuration type that has both sides is compared using
    the newest snapshot on each side. Naming a type restricts the run; naming snapshots
    pins an exact pair (useful for "compare last week's plan with today's reality").
    """

    model_config = ConfigDict(extra="forbid")

    configuration_type: ConfigurationType | None = None
    expected_snapshot_id: int | None = Field(default=None, ge=1)
    actual_snapshot_id: int | None = Field(default=None, ge=1)


class DriftRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    run_id: str
    project_id: int
    snapshot_id: int
    expected_snapshot_id: int
    configuration_type: ConfigurationType
    drift_type: DriftType
    resource_name: str
    configuration_path: str
    expected_value: str | None
    actual_value: str | None
    severity: Severity
    severity_reason: str
    status: DriftStatus
    resolution_note: str | None
    resolved_by: int | None
    resolver_username: str | None = None
    detected_at: datetime
    resolved_at: datetime | None
    allowed_transitions: list[DriftStatus] = Field(default_factory=list)


class DriftList(BaseModel):
    items: list[DriftRead]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


class DriftUpdate(BaseModel):
    """Body of PUT /api/v1/drifts/{id} - the triage call."""

    model_config = ConfigDict(extra="forbid")

    status: DriftStatus
    resolution_note: str | None = Field(
        default=None,
        max_length=2000,
        description="Required for `resolved` (what fixed it) and `accepted_risk` (why).",
    )


class DriftSummary(BaseModel):
    """Response for GET /api/v1/projects/{id}/drift-summary."""

    project_id: int
    total: int = Field(ge=0, description="All drift records ever detected for this project.")
    open_count: int = Field(ge=0)
    by_severity: dict[str, int] = Field(default_factory=dict)
    by_status: dict[str, int] = Field(default_factory=dict)
    by_type: dict[str, int] = Field(default_factory=dict)
    open_critical: int = Field(ge=0, description="Open records at CRITICAL severity.")
    last_run_id: str | None = None
    last_detected_at: datetime | None = None
    latest_snapshot_version: dict[str, int] = Field(
        default_factory=dict,
        description="e.g. {'compute:expected': 3, 'compute:actual': 2}.",
    )


class DriftDetectionResult(BaseModel):
    """What one detection run produced."""

    run_id: str
    compared_pairs: int = Field(ge=0)
    created: int = Field(ge=0, description="New drift records written by this run.")
    reused: int = Field(ge=0, description="Differences already open; not duplicated.")
    drifts: list[DriftRead] = Field(default_factory=list)


def drift_to_read(drift) -> DriftRead:
    read = DriftRead.model_validate(drift)
    read.resolver_username = getattr(drift.resolver, "username", None)
    read.allowed_transitions = [
        candidate
        for candidate in DriftStatus
        if candidate in DRIFT_STATUS_TRANSITIONS[drift.status]
    ]
    return read
