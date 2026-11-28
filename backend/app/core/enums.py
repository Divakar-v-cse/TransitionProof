"""Shared domain vocabulary: enums used by BOTH the database models and the API schemas.

WHY THIS FILE EXISTS
--------------------
`ProjectStatus` describes the product ("draft", "under_verification"), not the
storage and not the transport. If it lived in `models/`, then `schemas/` would have
to import from `models/` - a layer inversion that makes the API depend on the
database. Putting it in `core/` keeps both sides independent.

`str, Enum` means each member is also a string, so it serialises to JSON without a
custom encoder and compares directly to plain strings in tests.

KANNADA: ಇವು ನಮ್ಮ ವ್ಯವಸ್ಥೆಯ ಪದಗಳು (status, role). Database ಮತ್ತು API ಎರಡೂ
ಇವನ್ನೇ ಬಳಸುತ್ತವೆ. ಇಲ್ಲಿ ಇಟ್ಟರೆ ಯಾವುದೇ ಪದರ ಇನ್ನೊಂದನ್ನು ಅವಲಂಬಿಸುವುದಿಲ್ಲ.
"""

from __future__ import annotations

from enum import Enum


class ProjectStatus(str, Enum):
    """Lifecycle of one migration project - a controlled vocabulary, not free text.

    Values are lower_snake_case because they travel in JSON and appear in URLs,
    query strings and reports.

    Phase 5 replaced the earlier six values (planning, verification,
    ready_for_review, on_hold...) with the five the product actually needs. The
    migration that did it maps every old value onto a new one, so no project row
    was lost - see `docs/PHASE-5-GUIDE.md` section 6.
    """

    DRAFT = "draft"
    IN_PROGRESS = "in_progress"
    UNDER_VERIFICATION = "under_verification"
    COMPLETED = "completed"
    BLOCKED = "blocked"


# Canonical display order. Used for sorting the `allowed_transitions` list so the
# API returns the same order every time (a set has no order, and a UI that reorders
# buttons between requests looks broken).
STATUS_ORDER: tuple[ProjectStatus, ...] = (
    ProjectStatus.DRAFT,
    ProjectStatus.IN_PROGRESS,
    ProjectStatus.UNDER_VERIFICATION,
    ProjectStatus.COMPLETED,
    ProjectStatus.BLOCKED,
)

# THE STATE MACHINE. One dict, readable at a glance, testable without HTTP.
#
#   draft ──────────────► in_progress ─────────► under_verification ─────► completed
#     ▲   ▲                    │                        │                    (terminal)
#     │   └──── blocked ◄──────┘◄───────────────────────┘
#     └──────── blocked ◄──────┘
#
# Design rules encoded here:
#   * you cannot jump over verification: draft -> completed is rejected, because a
#     migration that was never verified must not read as "completed";
#   * `completed` is terminal - reopening a finished migration would rewrite audit
#     history that reports already reference;
#   * `blocked` is reachable from anywhere except completed, and can go back to
#     draft (planned wrong) or straight to in_progress (unblocked).
PROJECT_STATUS_TRANSITIONS: dict[ProjectStatus, frozenset[ProjectStatus]] = {
    ProjectStatus.DRAFT: frozenset({ProjectStatus.IN_PROGRESS, ProjectStatus.BLOCKED}),
    ProjectStatus.IN_PROGRESS: frozenset(
        {ProjectStatus.UNDER_VERIFICATION, ProjectStatus.BLOCKED}
    ),
    ProjectStatus.UNDER_VERIFICATION: frozenset(
        {ProjectStatus.COMPLETED, ProjectStatus.BLOCKED, ProjectStatus.IN_PROGRESS}
    ),
    ProjectStatus.COMPLETED: frozenset(),
    ProjectStatus.BLOCKED: frozenset({ProjectStatus.DRAFT, ProjectStatus.IN_PROGRESS}),
}

# A brand-new project may start here. Anything further along would be a claim about
# work that has not happened yet, so `ProjectCreate` rejects it (422).
INITIAL_PROJECT_STATUSES: frozenset[ProjectStatus] = frozenset(
    {ProjectStatus.DRAFT, ProjectStatus.IN_PROGRESS}
)


def allowed_transitions(status: ProjectStatus) -> list[ProjectStatus]:
    """The statuses this one may move to, in canonical order."""
    reachable = PROJECT_STATUS_TRANSITIONS[status]
    return [candidate for candidate in STATUS_ORDER if candidate in reachable]


def is_transition_allowed(current: ProjectStatus, target: ProjectStatus) -> bool:
    """True when `current -> target` is a legal move.

    Staying put is always legal: sending the same status twice is a harmless
    idempotent update, not a conflict. Treating it as an error would make every
    client retry logic harder than it needs to be.
    """
    return current is target or target in PROJECT_STATUS_TRANSITIONS[current]


class EvidenceCategory(str, Enum):
    """What kind of proof a file provides - the vocabulary of the verification engine.

    These ten values are not arbitrary labels: each one maps to a future check. A
    `network_configuration` file will be compared against firewall rules, a
    `validation_report` against expected test outcomes. That is why the category is a
    closed enum and not free text - a typo like "netwrok" would silently make evidence
    invisible to the check that needs it.

    KANNADA: ಯಾವ ಫೈಲ್ ಯಾವ ಪುರಾವೆ ಎಂದು ಈ category ಹೇಳುತ್ತದೆ. ಇವು ಹತ್ತು ನಿಶ್ಚಿತ ಪದಗಳು,
    ಯಾರಾದರೂ ಬರೆಯುವ ಮುಕ್ತ ಪಠ್ಯವಲ್ಲ - ಒಂದು typo ಆದರೆ ಆ ಪುರಾವೆ ಮುಂದಿನ check ಗೆ ಸಿಗುವುದಿಲ್ಲ.
    """

    SOURCE_INFRASTRUCTURE = "source_infrastructure"
    TARGET_INFRASTRUCTURE = "target_infrastructure"
    NETWORK_CONFIGURATION = "network_configuration"
    SECURITY_CONFIGURATION = "security_configuration"
    DATABASE_MIGRATION = "database_migration"
    APPLICATION_MIGRATION = "application_migration"
    PERFORMANCE_TEST = "performance_test"
    BACKUP_AND_RECOVERY = "backup_and_recovery"
    VALIDATION_REPORT = "validation_report"
    OTHER = "other"


class UserRole(str, Enum):
    """Authorisation roles. Enforced from Phase 4; modelled now so User is complete."""

    ADMIN = "admin"
    ENGINEER = "engineer"
    VIEWER = "viewer"
