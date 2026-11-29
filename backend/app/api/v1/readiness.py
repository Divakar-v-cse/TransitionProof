"""Readiness endpoints (Phase 10).

    POST /projects/{id}/readiness-assessment   - compute and store a snapshot
    GET  /projects/{id}/readiness              - the latest snapshot + staleness flag
    GET  /projects/{id}/readiness-history      - every snapshot, newest first
    GET  /projects/{id}/readiness-summary      - dashboard payload (score, trend, blockers)
    GET  /readiness/{assessment_id}            - one stored snapshot
    GET  /readiness-weights                    - the default model, for display

The GET of a project's readiness never recomputes the score: it returns what was
computed and says whether it is still current. Recomputing on read would make a stored
snapshot and a fresh number disagree under the same id, which is how dashboards start
lying. To refresh, POST again.

KANNADA: GET ಎಂದಿಗೂ ಅಂಕವನ್ನು ಮತ್ತೆ ಲೆಕ್ಕ ಮಾಡುವುದಿಲ್ಲ - ಏನು ಲೆಕ್ಕ ಆಗಿತ್ತೋ ಅದನ್ನೇ
ತೋರಿಸುತ್ತದೆ, ಜೊತೆಗೆ "ಹಳೆಯದೇ?" ಎಂದು ಹೇಳುತ್ತದೆ. ಹೊಸ ಅಂಕ ಬೇಕಾದರೆ ಮತ್ತೆ POST ಮಾಡಿ.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Path, Query, status
from sqlalchemy.orm import Session

from app.api.responses import PROTECTED_RESPONSES
from app.core.deps import CurrentUser, EngineerUser
from app.db.session import get_db
from app.schemas.readiness import (
    ReadinessAssessmentRead,
    ReadinessAssessmentRequest,
    ReadinessHistory,
    ReadinessSummary,
    ReadinessView,
    ReadinessWeightsRead,
)
from app.services import readiness as readiness_service
from app.verification.readiness import DEFAULT_WEIGHTS, DIMENSION_KEYS

router = APIRouter(tags=["readiness"], responses=PROTECTED_RESPONSES)


@router.get(
    "/readiness-weights",
    response_model=ReadinessWeightsRead,
    summary="The default scoring model",
    description=(
        "Ten dimensions and their weights, summing to 100. A UI shows this next to the "
        "score so the number is never a black box."
    ),
)
def readiness_weights(actor: CurrentUser) -> ReadinessWeightsRead:
    return ReadinessWeightsRead(
        dimensions=list(DIMENSION_KEYS),
        weights=dict(DEFAULT_WEIGHTS),
        total=round(sum(DEFAULT_WEIGHTS.values()), 2),
    )


@router.post(
    "/projects/{project_id}/readiness-assessment",
    response_model=ReadinessAssessmentRead,
    status_code=status.HTTP_201_CREATED,
    summary="Compute and store a readiness assessment",
    description=(
        "A dimension with no data scores 0, never 100. Gates (open critical security "
        "risk, failed mandatory check, missing mandatory evidence, blocked project) can "
        "only lower the level, never raise it."
    ),
    responses={
        403: {"description": "Read-only access to this project."},
        404: {"description": "No such project, or no access to it."},
        422: {"description": "Weights do not sum to 100 or miss a dimension."},
    },
)
def assess_readiness(
    actor: EngineerUser,
    project_id: int = Path(ge=1),
    payload: ReadinessAssessmentRequest | None = None,
    db: Session = Depends(get_db),
) -> ReadinessAssessmentRead:
    assessment = readiness_service.run_assessment(
        db, project_id, payload or ReadinessAssessmentRequest(), actor
    )
    return readiness_service.assessment_to_read(assessment)


@router.get(
    "/projects/{project_id}/readiness",
    response_model=ReadinessView,
    summary="The latest readiness assessment",
    description=(
        "Returns the stored snapshot, plus `is_stale` computed by re-hashing the live "
        "inputs. `latest` is null when the project has never been assessed."
    ),
    responses={404: {"description": "No such project, or no access to it."}},
)
def get_readiness(
    actor: CurrentUser,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> ReadinessView:
    return readiness_service.readiness_view(db, project_id, actor)


@router.get(
    "/projects/{project_id}/readiness-history",
    response_model=ReadinessHistory,
    summary="Assessment history",
    description="Newest first, never rewritten.",
    responses={404: {"description": "No such project, or no access to it."}},
)
def readiness_history(
    actor: CurrentUser,
    project_id: int = Path(ge=1),
    limit: int = Query(default=20, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> ReadinessHistory:
    items, total = readiness_service.readiness_history(
        db, project_id, actor, limit=limit, offset=offset
    )
    return ReadinessHistory(items=items, total=total, limit=limit, offset=offset)


@router.get(
    "/projects/{project_id}/readiness-summary",
    response_model=ReadinessSummary,
    summary="Dashboard payload",
    description="Latest score, the ten dimensions, the blockers, and the last ten scores.",
    responses={404: {"description": "No such project, or no access to it."}},
)
def readiness_summary(
    actor: CurrentUser,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> ReadinessSummary:
    return readiness_service.readiness_summary(db, project_id, actor)


@router.get(
    "/readiness/{assessment_id}",
    response_model=ReadinessAssessmentRead,
    summary="Get one stored assessment",
    responses={404: {"description": "No such assessment, or no access to its project."}},
)
def get_assessment(
    actor: CurrentUser,
    assessment_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> ReadinessAssessmentRead:
    return readiness_service.assessment_to_read(
        readiness_service.get_assessment(db, assessment_id, actor)
    )
