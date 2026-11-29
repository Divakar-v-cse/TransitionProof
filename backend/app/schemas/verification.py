"""Request and response schemas for the verification engine (Phase 7).

THE DIVISION THAT MATTERS
-------------------------
A client may choose **which rule** to run, **which evidence** to run it on, and may
write `remarks`. A client may NOT write `status`, `expected_result` or `actual_result`:
those are outputs of the engine. If they were inputs, "PASSED" would be a claim the
caller makes about itself, and the whole product would be a form.

The one exception is deliberate and narrow: an ADMIN may override a status, which is
why `VerificationUpdate.status` exists - and the service demands written justification
and records it in the history. Non-admins sending it get a 403.

KANNADA: client ಯಾವ ನಿಯಮ, ಯಾವ ಪುರಾವೆ ಎಂದು ಆಯ್ಕೆ ಮಾಡಬಹುದು; ಆದರೆ status,
expected_result, actual_result ಬರೆಯಲು ಸಾಧ್ಯವಿಲ್ಲ - ಅವು engine ನ ಫಲಿತಾಂಶ.
Admin ಮಾತ್ರ ಕಾರಣ ಬರೆದು status ಬದಲಿಸಬಹುದು, ಮತ್ತು ಅದು ಇತಿಹಾಸದಲ್ಲಿ ಉಳಿಯುತ್ತದೆ.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.core.assessment_enums import (
    Severity,
    VerificationStatus,
    VerificationType,
    allowed_verification_transitions,
)

Remarks = Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=2000)]


class VerificationCreate(BaseModel):
    """Body of POST /api/v1/projects/{project_id}/verifications.

    `rule_key` is required: a verification without a rule cannot be executed, and
    would exist only to hold a human opinion. The name/description/severity default
    from the rule, so the common case is a one-field request.
    """

    model_config = ConfigDict(extra="forbid")

    rule_key: str = Field(examples=["security.tls_enabled"], max_length=80)
    evidence_id: int | None = Field(default=None, ge=1)
    verification_name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    severity: Severity | None = None
    remarks: Remarks | None = None


class VerificationUpdate(BaseModel):
    """Body of PUT /api/v1/verifications/{id}.

    `status` is admin-only and requires `remarks` (the service enforces both).
    """

    model_config = ConfigDict(extra="forbid")

    evidence_id: int | None = Field(default=None, ge=1)
    verification_name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    severity: Severity | None = None
    remarks: str | None = Field(default=None, max_length=2000)
    status: VerificationStatus | None = None
    verified_by: int | None = Field(default=None, ge=1)


class VerificationRead(BaseModel):
    """Response body for one verification.

    `allowed_transitions` is derived on read, exactly like a project's - the UI must
    not re-implement the state machine in TypeScript.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    evidence_id: int | None = Field(
        default=None, description="Pinned evidence, if a caller chose one explicitly."
    )
    last_evidence_id: int | None = Field(
        default=None, description="The evidence the most recent execution actually read."
    )
    verification_type: VerificationType
    rule_key: str
    verification_name: str
    description: str | None
    expected_result: str | None
    actual_result: str | None
    status: VerificationStatus
    severity: Severity
    verified_by: int | None
    verifier_username: str | None = None
    verification_date: datetime | None
    remarks: str | None
    details: dict[str, Any] | None
    explanation: str | None = Field(
        default=None,
        description="One sentence derived from `details`: why this verdict, and what to do.",
    )
    allowed_transitions: list[VerificationStatus] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class VerificationList(BaseModel):
    items: list[VerificationRead]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


class VerificationEventRead(BaseModel):
    """One line of history."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    from_status: VerificationStatus | None
    to_status: VerificationStatus
    reason: str | None
    note: str | None
    actor_id: int | None
    actor_username: str | None = None
    created_at: datetime


class VerificationTypeSummary(BaseModel):
    """Per-category roll-up. Counts, never a guess."""

    verification_type: VerificationType
    total: int = Field(ge=0)
    passed: int = Field(ge=0)
    failed: int = Field(ge=0)
    blocked: int = Field(ge=0)
    needs_review: int = Field(ge=0)
    pending: int = Field(ge=0)


class FailedVerification(BaseModel):
    """What the dashboard shows in the red list."""

    id: int
    rule_key: str
    verification_name: str
    verification_type: VerificationType
    status: VerificationStatus
    severity: Severity
    actual_result: str | None


class VerificationSummary(BaseModel):
    """Response for GET /api/v1/projects/{id}/verification-summary.

    Computed from rows on every request - there is no cached summary that could go
    stale when new evidence arrives.
    """

    project_id: int
    total: int = Field(ge=0, description="Verification rows that exist for this project.")
    by_status: dict[str, int] = Field(default_factory=dict)
    by_type: list[VerificationTypeSummary] = Field(default_factory=list)
    pass_rate_pct: float | None = Field(
        default=None,
        description="passed / total rows. null when no rows exist - not 0, not 100.",
    )
    failed_verifications: list[FailedVerification] = Field(default_factory=list)
    blocking_count: int = Field(
        ge=0, description="Failed + blocked rows: the ones that stop a READY verdict."
    )
    last_executed_at: datetime | None = None


class VerificationRuleRead(BaseModel):
    """One entry of the rule catalogue (`GET /api/v1/verification-rules`).

    The catalogue exists so a UI can offer the real rules instead of a hardcoded list
    that drifts from the engine.
    """

    rule_key: str
    verification_type: VerificationType
    title: str
    description: str
    severity: Severity
    evidence_categories: list[str]
    expected: str
    remediation: str
    mandatory: bool


def verification_to_read(verification) -> VerificationRead:
    """Build the response model from an ORM row, deriving `allowed_transitions`."""
    read = VerificationRead.model_validate(verification)
    read.allowed_transitions = allowed_verification_transitions(verification.status)
    read.verifier_username = getattr(verification.verifier, "username", None)
    read.explanation = (verification.details or {}).get("explanation")
    return read
