"""Verification service: permissions, transactions and the execution pipeline.

LAYERS, AGAIN
-------------
`app/verification/rules.py` decides *what a value means* (pure functions).
This module decides *who may ask* and *what gets written* (database + policy).
Neither imports the other's concerns: the engine has no session, the service has no
comparison logic.

THE EXECUTION PIPELINE, IN ORDER
--------------------------------
1. permission: the actor must be allowed to edit this project (engineer/admin + access)
2. rule lookup: an unknown `rule_key` is a 422, never a silent skip
3. evidence selection: the named one if set, else the newest of the allowed categories
4. read the bytes (bounded), parse, evaluate
5. move PENDING -> IN_PROGRESS, then -> the verdict, writing one history row each
6. commit once

Step 5 is two writes on purpose. A single jump would skip the state machine that
`update_verification` is required to respect; two rows also mean the history shows
"this ran" even if the verdict is later overridden.

KANNADA: ಯಾರು ಕೇಳಬಹುದು ಮತ್ತು ಏನು ಉಳಿಸಬೇಕು ಎಂಬುದು ಇಲ್ಲಿ. ಹೋಲಿಕೆಯ ತರ್ಕ
`verification/rules.py` ನಲ್ಲಿ. ಒಂದು execute = ಇತಿಹಾಸದಲ್ಲಿ ಎರಡು ಸಾಲು
(IN_PROGRESS, ನಂತರ ಫಲಿತಾಂಶ).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.assessment_enums import (
    SEVERITY_ORDER,
    VerificationStatus,
    VerificationType,
    allowed_verification_transitions,
    verification_transition_allowed,
)
from app.core.enums import UserRole
from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.core.logging import get_logger
from app.core.time import utcnow
from app.models.evidence import Evidence
from app.models.user import User
from app.models.verification import Verification, VerificationEvent
from app.schemas.verification import (
    FailedVerification,
    VerificationCreate,
    VerificationSummary,
    VerificationTypeSummary,
    VerificationUpdate,
)
from app.services import audit as audit_service
from app.services import projects as project_service
from app.services.storage import StorageError, get_storage
from app.verification.rules import (
    RULES,
    RuleOutcome,
    VerificationRule,
    evaluate_document,
    missing_evidence_outcome,
)

logger = get_logger(__name__)

# A JSON or CSV evidence file is capped at 10 MB by Phase 6. Parsing is capped lower:
# a rule needs a value, not a data warehouse, and this keeps memory predictable.
MAX_PARSE_BYTES: int = 5 * 1024 * 1024


# ---------------------------------------------------------------------------
# Lookups and permission
# ---------------------------------------------------------------------------
def resolve_rule(rule_key: str) -> VerificationRule:
    """Rule or 422. A verification without a rule could not be executed at all."""
    rule = RULES.get(rule_key)
    if rule is None:
        raise NotFoundError(
            f"No verification rule is named '{rule_key}'.",
            code="unknown_rule",
            status_code=422,
        )
    return rule


def _verification_or_404(db: Session, verification_id: int) -> Verification:
    verification = db.get(Verification, verification_id)
    if verification is None:
        raise NotFoundError(f"Verification {verification_id} does not exist.")
    return verification


def get_verification(db: Session, verification_id: int, actor: User) -> Verification:
    """Read one verification, if its project is visible to the actor.

    IDOR guard: the id alone is not permission. The check is against the *project*,
    so guessing a verification id reveals nothing about another team's migration.
    """
    verification = _verification_or_404(db, verification_id)
    project_service.get_project_for_view(db, verification.project_id, actor)
    return verification


def _verification_for_edit(db: Session, verification_id: int, actor: User) -> Verification:
    verification = _verification_or_404(db, verification_id)
    project_service.get_project_for_edit(db, verification.project_id, actor)
    return verification


# ---------------------------------------------------------------------------
# Create / read
# ---------------------------------------------------------------------------
def create_verification(
    db: Session, project_id: int, payload: VerificationCreate, actor: User
) -> Verification:
    """Register one rule against one project.

    Duplicate registration is a 409, not a second row: two rows for the same question
    would make "the verdict" ambiguous, and the unique constraint would reject it under
    concurrency anyway.
    """
    project = project_service.get_project_for_edit(db, project_id, actor)
    rule = resolve_rule(payload.rule_key)

    existing = db.scalar(
        select(Verification.id).where(
            Verification.project_id == project.id, Verification.rule_key == rule.key
        )
    )
    if existing is not None:
        raise ConflictError(
            f"Rule '{rule.key}' is already registered for this project (verification {existing})."
        )

    if payload.evidence_id is not None:
        _assert_evidence_in_project(db, payload.evidence_id, project.id)

    verification = Verification(
        project_id=project.id,
        evidence_id=payload.evidence_id,
        verification_type=rule.verification_type,
        rule_key=rule.key,
        verification_name=payload.verification_name or rule.title,
        description=payload.description or rule.description,
        expected_result=rule.predicate.expected_text(),
        status=VerificationStatus.PENDING,
        severity=payload.severity or rule.severity,
        remarks=payload.remarks,
    )
    db.add(verification)
    db.flush()

    _record_event(
        db,
        verification,
        from_status=None,
        to_status=VerificationStatus.PENDING,
        reason="created",
        note=f"Rule '{rule.key}' registered.",
        actor_id=actor.id,
    )

    db.commit()
    db.refresh(verification)
    logger.info(
        "verification_created id=%s project_id=%s rule=%s by=%s",
        verification.id,
        project.id,
        rule.key,
        actor.id,
    )
    return verification


def list_verifications(
    db: Session,
    *,
    project_id: int,
    actor: User,
    limit: int = 50,
    offset: int = 0,
    verification_type: VerificationType | None = None,
    status: VerificationStatus | None = None,
) -> tuple[list[Verification], int]:
    """One page of a project's verifications plus the filtered total."""
    project_service.get_project_for_view(db, project_id, actor)

    filters = [Verification.project_id == project_id]
    if verification_type is not None:
        filters.append(Verification.verification_type == verification_type)
    if status is not None:
        filters.append(Verification.status == status)

    page = (
        select(Verification)
        .where(*filters)
        .order_by(Verification.verification_type, Verification.id)
        .limit(limit)
        .offset(offset)
    )
    total = db.scalar(select(func.count()).select_from(Verification).where(*filters)) or 0
    return list(db.scalars(page).unique().all()), total


def list_events(db: Session, verification_id: int, actor: User) -> list[VerificationEvent]:
    """Full history, oldest first. Read-only, and never edited in place."""
    verification = get_verification(db, verification_id, actor)
    stmt = (
        select(VerificationEvent)
        .where(VerificationEvent.verification_id == verification.id)
        .order_by(VerificationEvent.id)
    )
    return list(db.scalars(stmt).unique().all())


# ---------------------------------------------------------------------------
# Update (including the admin-only manual override)
# ---------------------------------------------------------------------------
def update_verification(
    db: Session, verification_id: int, payload: VerificationUpdate, actor: User
) -> Verification:
    """Change metadata, evidence pointer, or (admin only) the status itself."""
    verification = _verification_for_edit(db, verification_id, actor)
    changes = payload.model_dump(exclude_unset=True)

    status_change = changes.pop("status", None)
    verified_by = changes.pop("verified_by", None)

    if verified_by is not None:
        if actor.role is not UserRole.ADMIN:
            raise ForbiddenError(
                "Only an admin may record who verified a check.",
                code="verifier_requires_admin",
            )
        _require_user(db, verified_by)
        changes["verified_by"] = verified_by

    if status_change is not None:
        _apply_manual_status(db, verification, status_change, payload.remarks, actor)

    if "evidence_id" in changes and changes["evidence_id"] is not None:
        _assert_evidence_in_project(db, changes["evidence_id"], verification.project_id)

    for field, value in changes.items():
        setattr(verification, field, value)

    if changes or status_change is not None:
        db.commit()
        db.refresh(verification)
        logger.info(
            "verification_updated id=%s fields=%s by=%s",
            verification.id,
            sorted([*changes, *(["status"] if status_change else [])]),
            actor.id,
        )
    return verification


def _apply_manual_status(
    db: Session,
    verification: Verification,
    target: VerificationStatus,
    remarks: str | None,
    actor: User,
) -> None:
    """Admin override. Written justification is mandatory for a PASSED override.

    Why this is admin-only: `PASSED` is the product's claim that evidence was checked.
    If an engineer could type it, the engine would be decoration. An admin may still
    need to do it (a verified manual test outside the system), so the door exists -
    with a name, a reason and a permanent history row.
    """
    if actor.role is not UserRole.ADMIN:
        raise ForbiddenError(
            "Setting a verification status by hand requires the admin role. "
            "Run POST /verifications/{id}/execute instead.",
            code="manual_status_requires_admin",
        )

    # A verdict is never the first state of a check: even a manual one has to pass
    # through IN_PROGRESS, so the history reads as "this was worked on, then settled".
    if verification.status is VerificationStatus.PENDING:
        _record_event(
            db,
            verification,
            from_status=VerificationStatus.PENDING,
            to_status=VerificationStatus.IN_PROGRESS,
            reason="manual_review_started",
            note="Status set by hand; review started.",
            actor_id=actor.id,
        )
        verification.status = VerificationStatus.IN_PROGRESS
        db.flush()

    if not verification_transition_allowed(verification.status, target):
        allowed = ", ".join(s.value for s in allowed_verification_transitions(verification.status))
        raise ConflictError(
            f"Invalid verification transition {verification.status.value} -> {target.value}. "
            f"Allowed: {allowed or 'none'}.",
            code="invalid_verification_transition",
        )

    if target is VerificationStatus.PASSED:
        justification = remarks or verification.remarks
        if not justification or len(justification.strip()) < 10:
            raise ConflictError(
                "Overriding to PASSED requires remarks explaining what was checked "
                "outside the engine (at least 10 characters).",
                code="override_requires_justification",
                status_code=422,
            )

    from_status = verification.status
    verification.status = target
    verification.verified_by = actor.id
    verification.verification_date = utcnow()

    _record_event(
        db,
        verification,
        from_status=from_status,
        to_status=target,
        reason="manual_override",
        note=remarks or verification.remarks,
        actor_id=actor.id,
    )


# ---------------------------------------------------------------------------
# Execute
# ---------------------------------------------------------------------------
def execute_verification(db: Session, verification_id: int, actor: User) -> Verification:
    """Run the rule against real evidence and persist the verdict."""
    verification = _verification_for_edit(db, verification_id, actor)
    rule = resolve_rule(verification.rule_key)

    evidence = _select_evidence(db, verification, rule)
    if evidence is None:
        outcome = missing_evidence_outcome(rule)
    else:
        outcome = _evaluate_evidence(evidence, rule)

    from_status = verification.status
    if from_status is not VerificationStatus.IN_PROGRESS:
        verification.status = VerificationStatus.IN_PROGRESS
        _record_event(
            db,
            verification,
            from_status=from_status,
            to_status=VerificationStatus.IN_PROGRESS,
            reason="execution_started",
            note=f"Executing rule '{rule.key}'.",
            actor_id=actor.id,
        )
        db.flush()

    verification.status = outcome.status
    verification.expected_result = outcome.expected_result
    verification.actual_result = outcome.actual_result
    verification.details = outcome.details
    verification.verified_by = actor.id
    verification.verification_date = utcnow()
    if evidence is not None:
        # Observation, not decision: `evidence_id` stays reserved for an explicit pin.
        verification.last_evidence_id = evidence.id

    _record_event(
        db,
        verification,
        from_status=VerificationStatus.IN_PROGRESS,
        to_status=outcome.status,
        reason=outcome.reason,
        note=outcome.detail,
        actor_id=actor.id,
    )

    db.commit()
    db.refresh(verification)
    audit_service.record(
        db,
        action="verification.executed",
        actor=actor,
        project_id=verification.project_id,
        entity_type="verification",
        entity_id=verification.id,
        description=f"Rule {rule.key} executed: {outcome.status.value}.",
        payload={"rule_key": rule.key, "status": outcome.status.value},
        commit=True,
    )
    logger.info(
        "verification_executed id=%s rule=%s status=%s evidence_id=%s by=%s",
        verification.id,
        rule.key,
        outcome.status.value,
        evidence.id if evidence else None,
        actor.id,
    )
    return verification


def _evaluate_evidence(evidence: Evidence, rule: VerificationRule):
    """Read the stored bytes and hand them to the pure engine.

    Every failure here becomes a NEEDS_REVIEW verdict rather than an exception: the
    verification row is the place to show "we could not read the proof", and a 500
    would lose that fact.
    """
    storage = get_storage()
    if not storage.exists(evidence.storage_key):
        return RuleOutcome(
            status=VerificationStatus.NEEDS_REVIEW,
            expected_result=rule.predicate.expected_text(),
            actual_result="The evidence record exists but its stored file is missing.",
            reason="evidence_file_missing",
            detail="Re-upload this evidence; the stored file could not be found.",
            details={"rule_key": rule.key, "evidence_id": evidence.id},
        )

    buffer = bytearray()
    try:
        for chunk in storage.iter_chunks(evidence.storage_key):
            buffer.extend(chunk)
            if len(buffer) > MAX_PARSE_BYTES:
                return RuleOutcome(
                    status=VerificationStatus.NEEDS_REVIEW,
                    expected_result=rule.predicate.expected_text(),
                    actual_result=f"The file exceeds the {MAX_PARSE_BYTES // (1024 * 1024)} MB parse limit.",
                    reason="file_too_large_to_parse",
                    detail="Upload a smaller JSON/CSV extract containing the required value.",
                    details={"rule_key": rule.key, "evidence_id": evidence.id},
                )
    except StorageError as exc:
        logger.error("verification_evidence_unreadable id=%s error=%s", evidence.id, exc)
        return RuleOutcome(
            status=VerificationStatus.NEEDS_REVIEW,
            expected_result=rule.predicate.expected_text(),
            actual_result="The stored file could not be read.",
            reason="storage_error",
            detail="Storage reported an error; try again or re-upload the evidence.",
            details={"rule_key": rule.key, "evidence_id": evidence.id},
        )

    return evaluate_document(rule, bytes(buffer), evidence.file_name)


def _select_evidence(
    db: Session, verification: Verification, rule: VerificationRule
) -> Evidence | None:
    """The evidence this run will read: named if pinned, else the newest suitable file."""
    if verification.evidence_id is not None:
        pinned = db.get(Evidence, verification.evidence_id)
        if pinned is not None and pinned.project_id == verification.project_id:
            return pinned
        # The pinned file was deleted (evidence_id became NULL by FK) or moved project.
        # Falling back silently would verify against a different document than the one
        # the engineer chose - so we treat it as no evidence and say so.
        return None

    stmt = (
        select(Evidence)
        .where(
            Evidence.project_id == verification.project_id,
            Evidence.category.in_(rule.evidence_categories),
        )
        .order_by(Evidence.created_at.desc(), Evidence.id.desc())
        .limit(1)
    )
    return db.scalars(stmt).first()


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
def verification_summary(db: Session, project_id: int, actor: User) -> VerificationSummary:
    """Roll-up computed from the rows on every request (never cached, never stale)."""
    project_service.get_project_for_view(db, project_id, actor)

    rows = list(
        db.scalars(select(Verification).where(Verification.project_id == project_id)).unique().all()
    )

    by_status: dict[str, int] = {status.value: 0 for status in VerificationStatus}
    by_type: dict[VerificationType, dict[str, int]] = {
        verification_type: {"total": 0, **{s.value: 0 for s in VerificationStatus}}
        for verification_type in VerificationType
    }

    for row in rows:
        by_status[row.status.value] += 1
        bucket = by_type[row.verification_type]
        bucket["total"] += 1
        bucket[row.status.value] += 1

    failed = sorted(
        (row for row in rows if row.status is VerificationStatus.FAILED),
        key=lambda row: SEVERITY_ORDER.index(row.severity),
    )

    blocking = sum(
        by_status[s.value]
        for s in (
            VerificationStatus.FAILED,
            VerificationStatus.BLOCKED,
            VerificationStatus.NEEDS_REVIEW,
        )
    )

    executed = [row.verification_date for row in rows if row.verification_date is not None]

    return VerificationSummary(
        project_id=project_id,
        total=len(rows),
        by_status=by_status,
        by_type=[
            VerificationTypeSummary(
                verification_type=verification_type,
                total=bucket["total"],
                passed=bucket[VerificationStatus.PASSED.value],
                failed=bucket[VerificationStatus.FAILED.value],
                blocked=bucket[VerificationStatus.BLOCKED.value],
                needs_review=bucket[VerificationStatus.NEEDS_REVIEW.value],
                pending=bucket[VerificationStatus.PENDING.value],
            )
            for verification_type, bucket in by_type.items()
        ],
        pass_rate_pct=(round(by_status[VerificationStatus.PASSED.value] / len(rows) * 100, 2)
                       if rows
                       else None),
        failed_verifications=[
            FailedVerification(
                id=row.id,
                rule_key=row.rule_key,
                verification_name=row.verification_name,
                verification_type=row.verification_type,
                status=row.status,
                severity=row.severity,
                actual_result=row.actual_result,
            )
            for row in failed
        ],
        blocking_count=blocking,
        last_executed_at=max(executed) if executed else None,
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _record_event(
    db: Session,
    verification: Verification,
    *,
    from_status: VerificationStatus | None,
    to_status: VerificationStatus,
    reason: str | None,
    note: str | None,
    actor_id: int | None,
) -> None:
    db.add(
        VerificationEvent(
            verification_id=verification.id,
            from_status=from_status,
            to_status=to_status,
            reason=reason,
            note=note,
            actor_id=actor_id,
        )
    )


def _assert_evidence_in_project(db: Session, evidence_id: int, project_id: int) -> None:
    """A verification may only point at evidence from its own project."""
    evidence = db.get(Evidence, evidence_id)
    if evidence is None or evidence.project_id != project_id:
        raise NotFoundError(f"Evidence {evidence_id} does not exist in this project.")


def _require_user(db: Session, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise NotFoundError(f"User {user_id} does not exist.")
    return user


def rules_catalogue() -> list[dict[str, Any]]:
    """Serialisable form of the rule book, for the API and for tests."""
    return [
        {
            "rule_key": rule.key,
            "verification_type": rule.verification_type,
            "title": rule.title,
            "description": rule.description,
            "severity": rule.severity,
            "evidence_categories": [category.value for category in rule.evidence_categories],
            "expected": rule.predicate.expected_text(),
            "remediation": rule.remediation,
            "mandatory": rule.mandatory,
        }
        for rule in RULES.values()
    ]
