"""Risk service (Phase 9): run the rules, persist the outcome, honour human decisions.

THE UPSERT RULE, AND WHY IT IS ASYMMETRIC
-----------------------------------------
Re-assessment must be safe to run on every page load. So an assessment:

  * inserts a risk it has never seen (dedupe key not in the table);
  * refreshes an OPEN risk's numbers and text when the underlying finding changed;
  * leaves a MITIGATED / CLOSED / ACCEPTED risk completely alone, even if the finding
    is still present.

That last line is a deliberate asymmetry. A human wrote "we accepted this" - code must
not overrule a recorded decision. If the finding is still there after mitigation, the
readiness engine still counts the *verification* as not passing, so the gap cannot be
hidden behind a closed ticket.

KANNADA: ಮತ್ತೆ assess ಮಾಡಿದಾಗ ಹೊಸ risk ಸೇರುತ್ತದೆ, ತೆರೆದ risk ನ ಸಂಖ್ಯೆ ಬದಲಾದರೆ ಅದು
update ಆಗುತ್ತದೆ, ಆದರೆ ಮನುಷ್ಯ "accept/close" ಮಾಡಿದ risk ಗೆ ಕೋಡ್ ಕೈ ಹಾಕುವುದಿಲ್ಲ.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.assessment_enums import (
    OPEN_DRIFT_STATUSES,
    OPEN_RISK_STATUSES,
    RISK_STATUS_TRANSITIONS,
    RiskCategory,
    RiskLevel,
    RiskStatus,
    risk_transition_allowed,
)
from app.core.enums import UserRole
from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.core.logging import get_logger
from app.core.time import utcnow
from app.models.configuration import DriftRecord
from app.models.risk import RemediationTask, Risk
from app.models.user import User
from app.models.verification import Verification
from app.schemas.risk import (
    RemediationCreate,
    RemediationPlanItem,
    RiskAssessmentResult,
    RiskSummary,
    RiskUpdate,
    remediation_to_read,
    risk_to_read,
)
from app.services import audit as audit_service
from app.services import projects as project_service
from app.verification.risks import (
    PRIORITY_BY_LEVEL,
    SEVERITY_BY_LEVEL,
    drafts_for,
    risk_level_for,
    score_of,
)

logger = get_logger(__name__)

# Statuses a human has settled. Re-assessment never reopens these.
SETTLED_RISK_STATUSES = frozenset({RiskStatus.MITIGATED, RiskStatus.CLOSED, RiskStatus.ACCEPTED})


# ---------------------------------------------------------------------------
# Assessment
# ---------------------------------------------------------------------------
def assess_risks(db: Session, project_id: int, actor: User) -> RiskAssessmentResult:
    """Apply every rule to the project's current findings, then upsert."""
    project = project_service.get_project_for_edit(db, project_id, actor)

    verifications = list(
        db.scalars(select(Verification).where(Verification.project_id == project.id)).unique().all()
    )
    drifts = list(
        db.scalars(
            select(DriftRecord).where(
                DriftRecord.project_id == project.id,
                DriftRecord.status.in_(OPEN_DRIFT_STATUSES),
            )
        )
        .unique()
        .all()
    )

    drafts = drafts_for(verifications, drifts)
    existing = {
        risk.dedupe_key: risk
        for risk in db.scalars(select(Risk).where(Risk.project_id == project.id)).unique().all()
    }

    created = updated = unchanged = skipped = 0

    for draft in drafts:
        current = existing.get(draft.dedupe_key)

        if current is None:
            risk = Risk(
                project_id=project.id,
                risk_name=draft.risk_name,
                risk_category=draft.risk_category,
                description=draft.description,
                source_type=draft.source_type,
                source_id=draft.source_id,
                rule_key=draft.rule_key,
                dedupe_key=draft.dedupe_key,
                probability=draft.probability,
                impact=draft.impact,
                risk_score=draft.risk_score,
                risk_level=draft.risk_level,
                severity=draft.severity,
                status=RiskStatus.OPEN,
                why_it_matters=draft.why_it_matters,
                business_impact=draft.business_impact,
                recommended_action=draft.recommended_action,
                priority=draft.priority,
                responsible_role=draft.responsible_role,
                verification_requirement=draft.verification_requirement,
                detected_at=utcnow(),
                last_seen_at=utcnow(),
            )
            db.add(risk)
            created += 1
            continue

        if current.status in SETTLED_RISK_STATUSES:
            skipped += 1
            continue

        changed = _refresh_from_draft(current, draft)
        if changed:
            updated += 1
        else:
            unchanged += 1

    db.commit()

    risks = list(
        db.scalars(
            select(Risk)
            .where(Risk.project_id == project.id)
            .order_by(Risk.risk_score.desc(), Risk.id)
        )
        .unique()
        .all()
    )

    audit_service.record(
        db,
        action="risk.assessed",
        actor=actor,
        project_id=project.id,
        entity_type="risk_assessment", entity_id=None,
        description=f"Risk assessment: {created} created, {updated} refreshed.",
        payload={"created": created, "updated": updated},
        commit=True,
    )
    logger.info(
        "risk_assessment project_id=%s findings=%s created=%s updated=%s unchanged=%s skipped=%s by=%s",
        project.id,
        len(drafts),
        created,
        updated,
        unchanged,
        skipped,
        actor.id,
    )

    return RiskAssessmentResult(
        project_id=project.id,
        assessed_findings=len(drafts),
        created=created,
        updated=updated,
        unchanged=unchanged,
        skipped_settled=skipped,
        risks=[risk_to_read(risk) for risk in risks],
    )


def _refresh_from_draft(risk: Risk, draft) -> bool:
    """Update the observed facts, never the human ones. Returns True if anything moved."""
    changed = False

    candidates = {
        "risk_name": draft.risk_name,
        "description": draft.description,
        "probability": draft.probability,
        "impact": draft.impact,
        "risk_score": draft.risk_score,
        "risk_level": draft.risk_level,
        "severity": draft.severity,
        "recommended_action": draft.recommended_action,
        "verification_requirement": draft.verification_requirement,
    }
    for field, value in candidates.items():
        if getattr(risk, field) != value:
            setattr(risk, field, value)
            changed = True

    priority = PRIORITY_BY_LEVEL[draft.risk_level]
    if risk.priority != priority:
        risk.priority = priority
        changed = True

    risk.last_seen_at = utcnow()
    return changed


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------
def list_risks(
    db: Session,
    *,
    project_id: int,
    actor: User,
    limit: int = 50,
    offset: int = 0,
    status: RiskStatus | None = None,
    category: RiskCategory | None = None,
    level: RiskLevel | None = None,
    assigned_to: int | None = None,
) -> tuple[list[Risk], int]:
    project_service.get_project_for_view(db, project_id, actor)

    filters = [Risk.project_id == project_id]
    if status is not None:
        filters.append(Risk.status == status)
    if category is not None:
        filters.append(Risk.risk_category == category)
    if level is not None:
        filters.append(Risk.risk_level == level)
    if assigned_to is not None:
        filters.append(Risk.assigned_to == assigned_to)

    page = (
        select(Risk)
        .where(*filters)
        .order_by(Risk.risk_score.desc(), Risk.id)
        .limit(limit)
        .offset(offset)
    )
    total = db.scalar(select(func.count()).select_from(Risk).where(*filters)) or 0
    return list(db.scalars(page).unique().all()), total


def get_risk(db: Session, risk_id: int, actor: User) -> Risk:
    risk = db.get(Risk, risk_id)
    if risk is None:
        raise NotFoundError(f"Risk {risk_id} does not exist.")
    project_service.get_project_for_view(db, risk.project_id, actor)
    return risk


# ---------------------------------------------------------------------------
# Update
# ---------------------------------------------------------------------------
def update_risk(db: Session, risk_id: int, payload: RiskUpdate, actor: User) -> Risk:
    """Assign, re-score, mitigate, close or accept - with the admin gate where it belongs."""
    risk = db.get(Risk, risk_id)
    if risk is None:
        raise NotFoundError(f"Risk {risk_id} does not exist.")
    project_service.get_project_for_edit(db, risk.project_id, actor)

    changes = payload.model_dump(exclude_unset=True)
    changes.pop("note", None)
    target_status = changes.pop("status", None)

    if "assigned_to" in changes and changes["assigned_to"] is not None:
        _require_user(db, changes["assigned_to"])
        if target_status is None and risk.status is RiskStatus.OPEN:
            # Assigning someone is what "ASSIGNED" means; do not make the client send both.
            target_status = RiskStatus.ASSIGNED

    if target_status is not None and target_status is not risk.status:
        _apply_status(db, risk, target_status, payload.note, actor)

    if "probability" in changes or "impact" in changes:
        probability = changes.pop("probability", None) or risk.probability
        impact = changes.pop("impact", None) or risk.impact
        _rescore(risk, probability, impact)

    for field, value in changes.items():
        if field in {"probability", "impact"}:
            continue
        setattr(risk, field, value)

    db.commit()
    db.refresh(risk)
    audit_service.record(
        db,
        action="risk.updated",
        actor=actor,
        project_id=risk.project_id,
        entity_type="risk", entity_id=risk.id,
        description=f"Risk '{risk.risk_name}' updated.",
        payload={"fields": sorted(changes)},
        commit=True,
    )
    logger.info("risk_updated id=%s by=%s", risk.id, actor.id)
    return risk


def _rescore(risk: Risk, probability: int, impact: int) -> None:
    """Recompute every derived field from the two axes. Never store a stale score."""
    score = score_of(probability, impact)
    level = risk_level_for(score)
    risk.probability = probability
    risk.impact = impact
    risk.risk_score = score
    risk.risk_level = level
    risk.severity = SEVERITY_BY_LEVEL[level]
    risk.priority = PRIORITY_BY_LEVEL[level]


def _apply_status(
    db: Session, risk: Risk, target: RiskStatus, note: str | None, actor: User
) -> None:
    if not risk_transition_allowed(risk.status, target):
        allowed = ", ".join(
            candidate.value
            for candidate in RiskStatus
            if candidate in RISK_STATUS_TRANSITIONS[risk.status]
        )
        raise ConflictError(
            f"Invalid risk transition {risk.status.value} -> {target.value}. "
            f"Allowed: {allowed or 'none'}.",
            code="invalid_risk_transition",
        )

    # Accepting or closing is a business decision, not an engineering one: it is the
    # moment the organisation says "we will live with this". Admin only, with a reason.
    if target in {RiskStatus.ACCEPTED, RiskStatus.CLOSED}:
        if actor.role is not UserRole.ADMIN:
            raise ForbiddenError(
                f"Only an admin may move a risk to '{target.value}'.",
                code="risk_signoff_requires_admin",
            )
        if not note or len(note.strip()) < 10:
            raise ConflictError(
                f"Moving a risk to '{target.value}' requires a note of at least 10 "
                "characters explaining the decision.",
                code="risk_note_required",
                status_code=422,
            )

    risk.status = target
    if target in {RiskStatus.CLOSED, RiskStatus.ACCEPTED}:
        risk.closed_at = utcnow()


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
def risk_summary(db: Session, project_id: int, actor: User) -> RiskSummary:
    project_service.get_project_for_view(db, project_id, actor)

    rows = list(
        db.scalars(
            select(Risk).where(Risk.project_id == project_id).order_by(Risk.risk_score.desc(), Risk.id)
        )
        .unique()
        .all()
    )
    open_rows = [row for row in rows if row.status in OPEN_RISK_STATUSES]

    by_category = {category.value: 0 for category in RiskCategory}
    by_level = {level.value: 0 for level in RiskLevel}
    by_status = {status.value: 0 for status in RiskStatus}
    for row in rows:
        by_category[row.risk_category.value] += 1
        by_level[row.risk_level.value] += 1
        by_status[row.status.value] += 1

    return RiskSummary(
        project_id=project_id,
        total=len(rows),
        open_count=len(open_rows),
        open_critical=sum(1 for row in open_rows if row.risk_level is RiskLevel.CRITICAL),
        highest_open_score=max((row.risk_score for row in open_rows), default=None),
        by_category=by_category,
        by_level=by_level,
        by_status=by_status,
        top_open=[risk_to_read(row) for row in open_rows[:5]],
    )


# ---------------------------------------------------------------------------
# Remediation
# ---------------------------------------------------------------------------
def create_remediation(
    db: Session, risk_id: int, payload: RemediationCreate, actor: User
) -> RemediationTask:
    """Turn a recommendation into a trackable action. Never touches infrastructure."""
    risk = db.get(Risk, risk_id)
    if risk is None:
        raise NotFoundError(f"Risk {risk_id} does not exist.")
    project_service.get_project_for_edit(db, risk.project_id, actor)

    if payload.assigned_to is not None:
        _require_user(db, payload.assigned_to)

    task = RemediationTask(
        risk_id=risk.id,
        project_id=risk.project_id,
        title=payload.title or risk.recommended_action[:240],
        description=payload.description or risk.description,
        priority=payload.priority or risk.priority,
        owner_role=payload.owner_role or risk.responsible_role,
        verification_requirement=payload.verification_requirement
        or risk.verification_requirement,
        status=RiskStatus.OPEN,
        assigned_to=payload.assigned_to,
        created_by=actor.id,
    )
    db.add(task)

    if risk.status is RiskStatus.OPEN:
        risk.status = RiskStatus.ASSIGNED

    db.commit()
    db.refresh(task)
    audit_service.record(
        db,
        action="remediation.created",
        actor=actor,
        project_id=risk.project_id,
        entity_type="remediation_plan", entity_id=task.id,
        description=f"Remediation recorded for risk '{risk.risk_name}'.",
        payload={"risk_id": risk.id},
        commit=True,
    )
    logger.info("remediation_created id=%s risk_id=%s by=%s", task.id, risk.id, actor.id)
    return task


def list_remediation_plans(
    db: Session,
    *,
    project_id: int,
    actor: User,
    limit: int = 50,
    offset: int = 0,
    status: RiskStatus | None = None,
) -> tuple[list[RemediationPlanItem], int]:
    project_service.get_project_for_view(db, project_id, actor)

    filters = [RemediationTask.project_id == project_id]
    if status is not None:
        filters.append(RemediationTask.status == status)

    page = (
        select(RemediationTask)
        .where(*filters)
        .order_by(RemediationTask.id.desc())
        .limit(limit)
        .offset(offset)
    )
    total = db.scalar(select(func.count()).select_from(RemediationTask).where(*filters)) or 0

    items: list[RemediationPlanItem] = []
    for task in db.scalars(page).unique().all():
        # Build from the task's own fields plus the risk it belongs to. `model_validate`
        # alone cannot see `risk_name`, which lives on the other table.
        base = remediation_to_read(task).model_dump()
        item = RemediationPlanItem(
            **base,
            risk_name=task.risk.risk_name if task.risk else "",
            risk_level=task.risk.risk_level if task.risk else RiskLevel.LOW,
            risk_status=task.risk.status if task.risk else RiskStatus.OPEN,
        )
        item.allowed_transitions = [
            candidate
            for candidate in RiskStatus
            if candidate in RISK_STATUS_TRANSITIONS[task.status]
        ]
        items.append(item)

    return items, total


def _require_user(db: Session, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise NotFoundError(f"User {user_id} does not exist.")
    return user
