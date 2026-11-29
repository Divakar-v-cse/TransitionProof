"""Request and response schemas for risk and remediation (Phase 9).

WHAT A CLIENT MAY CHANGE
------------------------
`status`, `assigned_to`, `mitigation_plan` - the human decisions.
`probability` and `impact` - allowed, because the brief asks for configurable scoring
and a team may know that a given finding is worse than the default table says. The
service recomputes score, level, severity and priority from them, so the stored fields
can never disagree with the axes.

Nothing may set `risk_score` directly: that would let a caller claim CRITICAL without
stating why, and make the two axes decorative.

KANNADA: client status, ಜವಾಬ್ದಾರಿ, mitigation plan ಬದಲಿಸಬಹುದು; probability/impact
ಸಹ ಬದಲಿಸಬಹುದು (ಆಗ score ಮತ್ತೆ ಲೆಕ್ಕಹಾಕುತ್ತದೆ). ಆದರೆ `risk_score` ನೇರವಾಗಿ ಬರೆಯಲು
ಸಾಧ್ಯವಿಲ್ಲ - ಇಲ್ಲದಿದ್ದರೆ "CRITICAL" ಎಂದು ಸುಮ್ಮನೆ ಹೇಳಬಹುದು.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.core.assessment_enums import (
    RISK_STATUS_TRANSITIONS,
    RiskCategory,
    RiskLevel,
    RiskStatus,
    Severity,
)


class RiskAssessmentRequest(BaseModel):
    """Body of POST /api/v1/projects/{id}/risk-assessment - intentionally empty.

    The inputs are the project's own verifications and drifts. Accepting them from the
    caller would let a client assess a project that does not exist in that state.
    """

    model_config = ConfigDict(extra="forbid")


class RiskRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    risk_name: str
    risk_category: RiskCategory
    description: str
    source_type: str
    source_id: int | None
    rule_key: str
    probability: int = Field(ge=1, le=5)
    impact: int = Field(ge=1, le=5)
    risk_score: int = Field(ge=1, le=25)
    risk_level: RiskLevel
    severity: Severity
    status: RiskStatus
    why_it_matters: str
    business_impact: str
    recommended_action: str
    mitigation_plan: str | None
    priority: str
    responsible_role: str
    verification_requirement: str
    assigned_to: int | None
    assignee_username: str | None = None
    detected_at: datetime
    last_seen_at: datetime
    closed_at: datetime | None
    allowed_transitions: list[RiskStatus] = Field(default_factory=list)


class RiskList(BaseModel):
    items: list[RiskRead]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


class RiskUpdate(BaseModel):
    """Body of PUT /api/v1/risks/{id}."""

    model_config = ConfigDict(extra="forbid")

    status: RiskStatus | None = None
    assigned_to: int | None = Field(default=None, ge=1)
    mitigation_plan: str | None = Field(default=None, max_length=4000)
    probability: int | None = Field(default=None, ge=1, le=5)
    impact: int | None = Field(default=None, ge=1, le=5)
    note: str | None = Field(
        default=None,
        max_length=2000,
        description="Required when accepting or closing a risk.",
    )


class RiskAssessmentResult(BaseModel):
    """What one assessment run did, so a caller can see it changed nothing."""

    project_id: int
    assessed_findings: int = Field(ge=0, description="Drafts produced by the rules.")
    created: int = Field(ge=0)
    updated: int = Field(ge=0, description="Open risks whose score or text changed.")
    unchanged: int = Field(ge=0)
    skipped_settled: int = Field(
        ge=0, description="Findings whose risk is already mitigated/closed/accepted."
    )
    risks: list[RiskRead] = Field(default_factory=list)


class RiskSummary(BaseModel):
    project_id: int
    total: int = Field(ge=0)
    open_count: int = Field(ge=0)
    open_critical: int = Field(ge=0, description="Open risks at CRITICAL level.")
    highest_open_score: int | None = None
    by_category: dict[str, int] = Field(default_factory=dict)
    by_level: dict[str, int] = Field(default_factory=dict)
    by_status: dict[str, int] = Field(default_factory=dict)
    top_open: list[RiskRead] = Field(default_factory=list)


class RemediationCreate(BaseModel):
    """Body of POST /api/v1/risks/{id}/remediation.

    Every field is optional because the risk already carries a recommendation: the server
    fills the gaps from it. A client that only wants to schedule the recommendation can
    send `{}`.
    """

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=240)
    description: str | None = Field(default=None, max_length=4000)
    priority: str | None = Field(default=None, max_length=20)
    owner_role: str | None = Field(default=None, max_length=60)
    verification_requirement: str | None = Field(default=None, max_length=2000)
    assigned_to: int | None = Field(default=None, ge=1)


class RemediationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    risk_id: int
    project_id: int
    title: str
    description: str | None
    priority: str
    owner_role: str
    verification_requirement: str
    status: RiskStatus
    assigned_to: int | None
    created_by: int | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    allowed_transitions: list[RiskStatus] = Field(default_factory=list)


class RemediationPlanItem(RemediationRead):
    """A task plus the risk it mitigates, for one project-wide list."""

    risk_name: str
    risk_level: RiskLevel
    risk_status: RiskStatus


class RemediationPlanList(BaseModel):
    items: list[RemediationPlanItem]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


def risk_to_read(risk) -> RiskRead:
    read = RiskRead.model_validate(risk)
    read.assignee_username = getattr(risk.assignee, "username", None)
    read.allowed_transitions = [
        candidate
        for candidate in RiskStatus
        if candidate in RISK_STATUS_TRANSITIONS[risk.status]
    ]
    return read


def remediation_to_read(task) -> RemediationRead:
    read = RemediationRead.model_validate(task)
    read.allowed_transitions = [
        candidate
        for candidate in RiskStatus
        if candidate in RISK_STATUS_TRANSITIONS[task.status]
    ]
    return read
