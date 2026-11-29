"""Domain vocabulary for Phases 7-10: verification, drift, risk, readiness.

WHY A SECOND ENUM FILE
----------------------
`app/core/enums.py` holds the vocabulary of Phases 1-6 (project status, roles, evidence
categories). Phases 7-10 add four new languages - verification, configuration drift,
risk and readiness - with about twenty values and four state machines between them.
Putting all of that into the existing file would make one 450-line list that nobody
can scan. The *rule* is unchanged: enums live in `core/` so that `models/` and
`schemas/` can both import them without one depending on the other.

Every enum is `str, Enum`, so a member IS its JSON string. That is what lets a
response schema say `"status": "passed"` without a custom serialiser, and lets a test
compare `response.json()["status"] == "passed"` instead of importing the enum.

KANNADA: Phase 7-10 ಗೆ ಹೊಸ ಪದಗಳು ಬೇಕು (verification status, drift type, risk level,
readiness level). ಹಳೆಯ `enums.py` ಬದಲು ಹೊಸ ಫೈಲ್ - ಒಂದೇ ಫೈಲ್ ತುಂಬಾ ದೊಡ್ಡದಾಗಬಾರದು
ಎಂದು. ನಿಯಮ ಒಂದೇ: enum ಗಳು `core/` ನಲ್ಲಿ, ಏಕೆಂದರೆ models ಮತ್ತು schemas ಎರಡೂ ಬಳಸುತ್ತವೆ.
"""

from __future__ import annotations

from enum import Enum


# ---------------------------------------------------------------------------
# Phase 7 - verification
# ---------------------------------------------------------------------------
class VerificationType(str, Enum):
    """The eight questions a migration has to answer before cutover.

    Each value maps to a family of rules in `app/verification/rules.py`. The type is
    a closed enum because it decides *which* evidence is acceptable and *which*
    readiness weight the result feeds - free text would silently drop both.

    KANNADA: ಒಂದು migration ಸಿದ್ಧವೇ ಎಂದು ಕೇಳುವ ಎಂಟು ಪ್ರಶ್ನೆಗಳು. ಪ್ರತಿ type ಗೆ ತನ್ನದೇ
    ನಿಯಮಗಳು (rules) ಇವೆ. ಇದು ಮುಕ್ತ ಪಠ್ಯವಲ್ಲ - typo ಆದರೆ ಆ check ಎಂದೂ ಓಡುವುದಿಲ್ಲ.
    """

    INFRASTRUCTURE_VERIFICATION = "infrastructure_verification"
    NETWORK_VERIFICATION = "network_verification"
    SECURITY_VERIFICATION = "security_verification"
    DATABASE_VERIFICATION = "database_verification"
    APPLICATION_VERIFICATION = "application_verification"
    PERFORMANCE_VERIFICATION = "performance_verification"
    BACKUP_VERIFICATION = "backup_verification"
    RECOVERY_VERIFICATION = "recovery_verification"


VERIFICATION_TYPE_ORDER: tuple[VerificationType, ...] = tuple(VerificationType)


class Severity(str, Enum):
    """How much a single finding matters. Shared by verification, drift and risk."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


SEVERITY_ORDER: tuple[Severity, ...] = (
    Severity.CRITICAL,
    Severity.HIGH,
    Severity.MEDIUM,
    Severity.LOW,
)


class VerificationStatus(str, Enum):
    """The life of one verification.

    PENDING      - created, never executed (no claim has been made)
    IN_PROGRESS  - an execution started
    PASSED       - the rule was evaluated against real evidence and agreed
    FAILED       - the rule was evaluated and disagreed
    NEEDS_REVIEW - evidence exists but cannot answer the question (unparseable, or a
                   required field is absent). Not a failure: the document is silent.
    BLOCKED      - the required evidence is not there at all

    KANNADA: PASSED ಎಂದರೆ ನಿಯಮವನ್ನು ನಿಜವಾದ ಪುರಾವೆ ಮೇಲೆ ಓಡಿಸಿ ಒಪ್ಪಿಗೆ ಬಂದಿದೆ ಎಂದು.
    ಫೈಲ್ ಇದೆ ಎಂಬ ಕಾರಣಕ್ಕೆ ಮಾತ್ರ PASSED ಎಂದಿಗೂ ಆಗುವುದಿಲ್ಲ.
    """

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    PASSED = "passed"
    FAILED = "failed"
    NEEDS_REVIEW = "needs_review"
    BLOCKED = "blocked"


# The verification state machine. Same shape as `PROJECT_STATUS_TRANSITIONS` in
# `core/enums.py`, same reasons: one dict, readable, testable without HTTP.
VERIFICATION_STATUS_TRANSITIONS: dict[VerificationStatus, frozenset[VerificationStatus]] = {
    VerificationStatus.PENDING: frozenset(
        {
            VerificationStatus.IN_PROGRESS,
            VerificationStatus.BLOCKED,
            VerificationStatus.NEEDS_REVIEW,
        }
    ),
    VerificationStatus.IN_PROGRESS: frozenset(
        {
            VerificationStatus.PASSED,
            VerificationStatus.FAILED,
            VerificationStatus.NEEDS_REVIEW,
            VerificationStatus.BLOCKED,
        }
    ),
    # A settled verdict can be re-executed (new evidence arrived) - but only back
    # into IN_PROGRESS, never straight to another verdict.
    VerificationStatus.PASSED: frozenset({VerificationStatus.IN_PROGRESS}),
    VerificationStatus.FAILED: frozenset({VerificationStatus.IN_PROGRESS}),
    VerificationStatus.NEEDS_REVIEW: frozenset({VerificationStatus.IN_PROGRESS}),
    VerificationStatus.BLOCKED: frozenset({VerificationStatus.IN_PROGRESS}),
}

# Which statuses mean "this question is answered".
SETTLED_VERIFICATION_STATUSES: frozenset[VerificationStatus] = frozenset(
    {
        VerificationStatus.PASSED,
        VerificationStatus.FAILED,
        VerificationStatus.NEEDS_REVIEW,
        VerificationStatus.BLOCKED,
    }
)


def verification_transition_allowed(
    current: VerificationStatus, target: VerificationStatus
) -> bool:
    """True when `current -> target` is legal. Staying put is always legal."""
    return current is target or target in VERIFICATION_STATUS_TRANSITIONS[current]


def allowed_verification_transitions(status: VerificationStatus) -> list[VerificationStatus]:
    """Legal next statuses, in a stable order so the UI does not reshuffle."""
    return [
        candidate
        for candidate in VerificationStatus
        if candidate in VERIFICATION_STATUS_TRANSITIONS[status]
    ]


# ---------------------------------------------------------------------------
# Phase 8 - configuration drift
# ---------------------------------------------------------------------------
class ConfigurationType(str, Enum):
    """What part of the estate a snapshot describes."""

    COMPUTE = "compute"
    STORAGE = "storage"
    NETWORK = "network"
    DATABASE = "database"
    SECURITY = "security"
    IAM = "iam"
    APPLICATION = "application"
    BACKUP = "backup"


class DriftType(str, Enum):
    """The five ways two configurations can disagree.

    ADDED / REMOVED        a property exists on one side only
    MODIFIED               both sides have it, values differ
    MISSING_RESOURCE       an expected named resource is absent from the actual side
    UNEXPECTED_RESOURCE    an actual named resource was never expected
    """

    ADDED = "added"
    REMOVED = "removed"
    MODIFIED = "modified"
    MISSING_RESOURCE = "missing_resource"
    UNEXPECTED_RESOURCE = "unexpected_resource"


class DriftStatus(str, Enum):
    """What a human has decided about one drift record."""

    NEW = "new"
    ACKNOWLEDGED = "acknowledged"
    IN_PROGRESS = "in_progress"
    RESOLVED = "resolved"
    ACCEPTED_RISK = "accepted_risk"


DRIFT_STATUS_TRANSITIONS: dict[DriftStatus, frozenset[DriftStatus]] = {
    # NEW may settle directly: "we fixed it while you were reading the ticket" is a
    # normal outcome, and forcing an acknowledgement hop first would only add a click
    # that proves nothing. Both settling moves still require a written note.
    DriftStatus.NEW: frozenset(
        {
            DriftStatus.ACKNOWLEDGED,
            DriftStatus.IN_PROGRESS,
            DriftStatus.RESOLVED,
            DriftStatus.ACCEPTED_RISK,
        }
    ),
    DriftStatus.ACKNOWLEDGED: frozenset(
        {DriftStatus.IN_PROGRESS, DriftStatus.RESOLVED, DriftStatus.ACCEPTED_RISK}
    ),
    DriftStatus.IN_PROGRESS: frozenset({DriftStatus.RESOLVED, DriftStatus.ACCEPTED_RISK}),
    # Settled records stay settled; a re-detection creates a NEW record instead of
    # reopening history, so "when did this go away?" always has an answer.
    DriftStatus.RESOLVED: frozenset(),
    DriftStatus.ACCEPTED_RISK: frozenset(),
}

# A drift still counts against readiness in these statuses.
OPEN_DRIFT_STATUSES: frozenset[DriftStatus] = frozenset(
    {DriftStatus.NEW, DriftStatus.ACKNOWLEDGED, DriftStatus.IN_PROGRESS}
)


def drift_transition_allowed(current: DriftStatus, target: DriftStatus) -> bool:
    return current is target or target in DRIFT_STATUS_TRANSITIONS[current]


# ---------------------------------------------------------------------------
# Phase 9 - risk
# ---------------------------------------------------------------------------
class RiskCategory(str, Enum):
    """One per verification family, plus compliance for missing proofs."""

    SECURITY_RISK = "security_risk"
    NETWORK_RISK = "network_risk"
    INFRASTRUCTURE_RISK = "infrastructure_risk"
    DATABASE_RISK = "database_risk"
    APPLICATION_RISK = "application_risk"
    PERFORMANCE_RISK = "performance_risk"
    BACKUP_RISK = "backup_risk"
    RECOVERY_RISK = "recovery_risk"
    COMPLIANCE_RISK = "compliance_risk"


class RiskStatus(str, Enum):
    """Remediation lifecycle of one risk (the brief's six statuses)."""

    OPEN = "open"
    ASSIGNED = "assigned"
    IN_PROGRESS = "in_progress"
    MITIGATED = "mitigated"
    CLOSED = "closed"
    ACCEPTED = "accepted"


RISK_STATUS_TRANSITIONS: dict[RiskStatus, frozenset[RiskStatus]] = {
    RiskStatus.OPEN: frozenset(
        {RiskStatus.ASSIGNED, RiskStatus.IN_PROGRESS, RiskStatus.ACCEPTED, RiskStatus.CLOSED}
    ),
    RiskStatus.ASSIGNED: frozenset(
        {RiskStatus.IN_PROGRESS, RiskStatus.MITIGATED, RiskStatus.ACCEPTED}
    ),
    RiskStatus.IN_PROGRESS: frozenset(
        {RiskStatus.MITIGATED, RiskStatus.ACCEPTED, RiskStatus.ASSIGNED}
    ),
    RiskStatus.MITIGATED: frozenset({RiskStatus.CLOSED, RiskStatus.IN_PROGRESS}),
    RiskStatus.CLOSED: frozenset(),
    RiskStatus.ACCEPTED: frozenset(),
}

# Risks that still block a READY verdict.
OPEN_RISK_STATUSES: frozenset[RiskStatus] = frozenset(
    {
        RiskStatus.OPEN,
        RiskStatus.ASSIGNED,
        RiskStatus.IN_PROGRESS,
        RiskStatus.MITIGATED,
    }
)


def risk_transition_allowed(current: RiskStatus, target: RiskStatus) -> bool:
    return current is target or target in RISK_STATUS_TRANSITIONS[current]


# The 1-5 scale used by both axes. Documented here, enforced in `verification/risks.py`.
RISK_SCALE_MIN: int = 1
RISK_SCALE_MAX: int = 5


class RiskLevel(str, Enum):
    """Bands over `probability x impact` (1-25)."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


# ---------------------------------------------------------------------------
# Phase 10 - readiness
# ---------------------------------------------------------------------------
class ReadinessLevel(str, Enum):
    """Project-defined bands. Not an industry standard, and labelled as such."""

    READY = "ready"
    CONDITIONALLY_READY = "conditionally_ready"
    NEEDS_IMPROVEMENT = "needs_improvement"
    NOT_READY = "not_ready"


READINESS_LEVEL_ORDER: tuple[ReadinessLevel, ...] = (
    ReadinessLevel.READY,
    ReadinessLevel.CONDITIONALLY_READY,
    ReadinessLevel.NEEDS_IMPROVEMENT,
    ReadinessLevel.NOT_READY,
)
