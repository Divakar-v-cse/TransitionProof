"""Risk and remediation endpoints (Phase 9).

    /projects/{id}/risk-assessment     - run the rules against current findings
    /projects/{id}/risks               - list, filter, sort by score
    /projects/{id}/risk-summary        - counts for a dashboard
    /projects/{id}/remediation-plans   - every action across the project's risks
    /risks/{id}                        - one risk; PUT to assign/mitigate/close/accept
    /risks/{id}/remediation            - turn the recommendation into a task

Every handler authorises against the risk's project (IDOR guard), and the write paths
require edit rights. Closing or accepting a risk additionally requires the admin role -
that is the moment an organisation decides to live with a risk.

KANNADA: ಪ್ರತಿ endpoint project ಅನ್ನು ಪರಿಶೀಲಿಸುತ್ತದೆ. Risk accept/close ಮಾಡಲು admin
ಬೇಕು - ಏಕೆಂದರೆ ಅದು "ಈ ಅಪಾಯದೊಂದಿಗೆ ಬದುಕುತ್ತೇವೆ" ಎಂಬ ಸಂಸ್ಥೆಯ ನಿರ್ಧಾರ.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Path, Query, status
from sqlalchemy.orm import Session

from app.api.responses import PROTECTED_RESPONSES
from app.core.assessment_enums import RiskCategory, RiskLevel, RiskStatus
from app.core.deps import CurrentUser, EngineerUser
from app.db.session import get_db
from app.schemas.risk import (
    RemediationCreate,
    RemediationPlanList,
    RemediationRead,
    RiskAssessmentRequest,
    RiskAssessmentResult,
    RiskList,
    RiskRead,
    RiskSummary,
    RiskUpdate,
    remediation_to_read,
    risk_to_read,
)
from app.services import risk as risk_service

router = APIRouter(tags=["risks"], responses=PROTECTED_RESPONSES)


@router.post(
    "/projects/{project_id}/risk-assessment",
    response_model=RiskAssessmentResult,
    status_code=status.HTTP_201_CREATED,
    summary="Assess the project's risks",
    description=(
        "Derives risks from FAILED / BLOCKED / NEEDS_REVIEW verifications and from open "
        "CRITICAL/HIGH drift. Deterministic rules, no scoring model that learns. Safe to "
        "run repeatedly: an already-open risk is refreshed, a settled one is left alone."
    ),
    responses={
        403: {"description": "Read-only access to this project."},
        404: {"description": "No such project, or no access to it."},
    },
)
def assess_risks(
    actor: EngineerUser,
    project_id: int = Path(ge=1),
    payload: RiskAssessmentRequest | None = None,
    db: Session = Depends(get_db),
) -> RiskAssessmentResult:
    return risk_service.assess_risks(db, project_id, actor)


@router.get(
    "/projects/{project_id}/risks",
    response_model=RiskList,
    summary="List risks",
    description="Highest score first.",
    responses={404: {"description": "No such project, or no access to it."}},
)
def list_risks(
    actor: CurrentUser,
    project_id: int = Path(ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    status_filter: RiskStatus | None = Query(default=None, alias="status"),
    risk_category: RiskCategory | None = Query(default=None),
    risk_level: RiskLevel | None = Query(default=None),
    assigned_to: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
) -> RiskList:
    items, total = risk_service.list_risks(
        db,
        project_id=project_id,
        actor=actor,
        limit=limit,
        offset=offset,
        status=status_filter,
        category=risk_category,
        level=risk_level,
        assigned_to=assigned_to,
    )
    return RiskList(
        items=[risk_to_read(item) for item in items], total=total, limit=limit, offset=offset
    )


@router.get(
    "/projects/{project_id}/risk-summary",
    response_model=RiskSummary,
    summary="Risk counts for a dashboard",
    description="Open counts by level and category, plus the five highest-scoring open risks.",
    responses={404: {"description": "No such project, or no access to it."}},
)
def risk_summary(
    actor: CurrentUser,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> RiskSummary:
    return risk_service.risk_summary(db, project_id, actor)


@router.get(
    "/projects/{project_id}/remediation-plans",
    response_model=RemediationPlanList,
    summary="List remediation tasks across the project",
    responses={404: {"description": "No such project, or no access to it."}},
)
def list_remediation_plans(
    actor: CurrentUser,
    project_id: int = Path(ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    status_filter: RiskStatus | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> RemediationPlanList:
    items, total = risk_service.list_remediation_plans(
        db, project_id=project_id, actor=actor, limit=limit, offset=offset, status=status_filter
    )
    return RemediationPlanList(items=items, total=total, limit=limit, offset=offset)


@router.get(
    "/risks/{risk_id}",
    response_model=RiskRead,
    summary="Get one risk",
    responses={404: {"description": "No such risk, or no access to its project."}},
)
def get_risk(
    actor: CurrentUser,
    risk_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> RiskRead:
    return risk_to_read(risk_service.get_risk(db, risk_id, actor))


@router.put(
    "/risks/{risk_id}",
    response_model=RiskRead,
    summary="Assign, re-score or change the status of a risk",
    description=(
        "`probability` and `impact` may be overridden (1-5); score, level, severity and "
        "priority are then recomputed. Moving to `accepted` or `closed` requires the "
        "admin role and a note."
    ),
    responses={
        403: {"description": "Read-only project, or non-admin sign-off."},
        404: {"description": "No such risk, or no access."},
        409: {"description": "Illegal status transition."},
        422: {"description": "Missing note for accept/close."},
    },
)
def update_risk(
    payload: RiskUpdate,
    actor: EngineerUser,
    risk_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> RiskRead:
    return risk_to_read(risk_service.update_risk(db, risk_id, payload, actor))


@router.post(
    "/risks/{risk_id}/remediation",
    response_model=RemediationRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a remediation task for a risk",
    description=(
        "Fills any omitted field from the risk's own recommendation. This records an "
        "action plan; it never executes infrastructure changes."
    ),
    responses={
        403: {"description": "Read-only access to the project."},
        404: {"description": "No such risk, user or access."},
    },
)
def create_remediation(
    actor: EngineerUser,
    risk_id: int = Path(ge=1),
    payload: RemediationCreate | None = None,
    db: Session = Depends(get_db),
) -> RemediationRead:
    task = risk_service.create_remediation(db, risk_id, payload or RemediationCreate(), actor)
    return remediation_to_read(task)
