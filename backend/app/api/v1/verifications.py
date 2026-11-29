"""Verification endpoints (Phase 7).

SAME SHAPE AS PHASE 6
---------------------
    /projects/{project_id}/verifications   - the checks OF this project
    /verifications/{verification_id}       - THIS check, whichever project it is in

The nested form is used when the project is the context; the flat form when the
caller already holds an id. Two shapes, one rule: every handler authorises against
the project, so an id guessed from another team's migration returns 404.

VERSIONING NOTE
---------------
The brief wrote `/api/projects/...`. The project's convention since Phase 2 is that
every business endpoint lives under `/api/v1`; adding an unversioned tree would mean
two contracts to secure and document. Same decision as Phase 6 (see evidence.py).

KANNADA: `/api/v1` prefix ಯಾವಾಗಲೂ ಇರುತ್ತದೆ - Phase 2 ರಿಂದ ಇದೇ ಪದ್ಧತಿ.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Path, Query, status
from sqlalchemy.orm import Session

from app.api.responses import PROTECTED_RESPONSES
from app.core.assessment_enums import VerificationStatus, VerificationType
from app.core.deps import CurrentUser, EngineerUser
from app.db.session import get_db
from app.schemas.verification import (
    VerificationCreate,
    VerificationEventRead,
    VerificationList,
    VerificationRead,
    VerificationRuleRead,
    VerificationSummary,
    VerificationUpdate,
    verification_to_read,
)
from app.services import verification as verification_service

router = APIRouter(tags=["verifications"], responses=PROTECTED_RESPONSES)


@router.get(
    "/verification-rules",
    response_model=list[VerificationRuleRead],
    summary="List the verification rule book",
    description=(
        "Every rule the engine can execute, with the evidence category it needs and "
        "the exact comparison it makes. A UI should build its create-form from this "
        "list instead of hardcoding rule keys."
    ),
)
def list_rules(actor: CurrentUser) -> list[VerificationRuleRead]:
    return [VerificationRuleRead(**entry) for entry in verification_service.rules_catalogue()]


@router.post(
    "/projects/{project_id}/verifications",
    response_model=VerificationRead,
    status_code=status.HTTP_201_CREATED,
    summary="Register a verification on a project",
    description=(
        "One rule per project. The status starts as `pending`: registering a check is "
        "not evidence that it passes."
    ),
    responses={
        403: {"description": "Read-only access to this project."},
        404: {"description": "No such project, or no access to it."},
        409: {"description": "This rule is already registered for this project."},
        422: {"description": "Unknown rule_key, or evidence from another project."},
    },
)
def create_verification(
    payload: VerificationCreate,
    actor: EngineerUser,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> VerificationRead:
    verification = verification_service.create_verification(db, project_id, payload, actor)
    return verification_to_read(verification)


@router.get(
    "/projects/{project_id}/verifications",
    response_model=VerificationList,
    summary="List a project's verifications",
    responses={404: {"description": "No such project, or no access to it."}},
)
def list_verifications(
    actor: CurrentUser,
    project_id: int = Path(ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    verification_type: VerificationType | None = Query(default=None),
    status_filter: VerificationStatus | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> VerificationList:
    items, total = verification_service.list_verifications(
        db,
        project_id=project_id,
        actor=actor,
        limit=limit,
        offset=offset,
        verification_type=verification_type,
        status=status_filter,
    )
    return VerificationList(
        items=[verification_to_read(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/projects/{project_id}/verification-summary",
    response_model=VerificationSummary,
    summary="Per-category verification roll-up",
    description=(
        "Computed from the stored rows on every request, so a new upload or execution "
        "is reflected immediately. `pass_rate_pct` is null when nothing is registered."
    ),
    responses={404: {"description": "No such project, or no access to it."}},
)
def verification_summary(
    actor: CurrentUser,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> VerificationSummary:
    return verification_service.verification_summary(db, project_id, actor)


@router.get(
    "/verifications/{verification_id}",
    response_model=VerificationRead,
    summary="Get one verification",
    responses={404: {"description": "No such verification, or no access to its project."}},
)
def get_verification(
    actor: CurrentUser,
    verification_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> VerificationRead:
    return verification_to_read(verification_service.get_verification(db, verification_id, actor))


@router.get(
    "/verifications/{verification_id}/history",
    response_model=list[VerificationEventRead],
    summary="Verification history",
    description="Append-only. Oldest first. Never edited in place.",
    responses={404: {"description": "No such verification, or no access."}},
)
def verification_history(
    actor: CurrentUser,
    verification_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> list[VerificationEventRead]:
    events = verification_service.list_events(db, verification_id, actor)
    items = []
    for event in events:
        read = VerificationEventRead.model_validate(event)
        read.actor_username = getattr(event.actor, "username", None)
        items.append(read)
    return items


@router.put(
    "/verifications/{verification_id}",
    response_model=VerificationRead,
    summary="Update a verification",
    description=(
        "Freely writable: `evidence_id`, `verification_name`, `description`, "
        "`severity`, `remarks`. Admin-only: `status` (needs remarks) and `verified_by`. "
        "Ordinary approval happens through /execute, which evaluates real evidence."
    ),
    responses={
        403: {"description": "Read-only project, or a non-admin sending status."},
        404: {"description": "No such verification, or no access."},
        409: {"description": "Illegal status transition."},
        422: {"description": "Override to PASSED without justification."},
    },
)
def update_verification(
    payload: VerificationUpdate,
    actor: EngineerUser,
    verification_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> VerificationRead:
    verification = verification_service.update_verification(db, verification_id, payload, actor)
    return verification_to_read(verification)


@router.post(
    "/verifications/{verification_id}/execute",
    response_model=VerificationRead,
    summary="Execute the verification rule",
    description=(
        "Reads the stored evidence, applies the rule's comparison, and records the "
        "verdict plus a history row. Missing evidence yields `blocked`; unreadable or "
        "silent evidence yields `needs_review`. It never returns `passed` merely "
        "because a file exists."
    ),
    responses={
        403: {"description": "Read-only access to this project."},
        404: {"description": "No such verification, or no access."},
        422: {"description": "Unknown rule."},
    },
)
def execute_verification(
    actor: EngineerUser,
    verification_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> VerificationRead:
    return verification_to_read(verification_service.execute_verification(db, verification_id, actor))
