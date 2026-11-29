"""Risk derivation: deterministic rules over real project findings (Phase 9).

NO MACHINE LEARNING, AND NO PRETENDING
--------------------------------------
Every risk here is a function of a row that exists: a FAILED verification, a BLOCKED
one, or an open CRITICAL/HIGH drift. Each rule has a name (`VRF-FAILED`, `EVD-MISSING`,
`DRF-CRITICAL`, ...), and that name is stored on the risk. There is no scoring model
that "learns"; there is a published table that anyone can check by hand.

KANNADA: ಇಲ್ಲಿ ಯಾವುದೇ "AI" ಇಲ್ಲ. ಪ್ರತಿ risk ಕೂಡ ಒಂದು ನಿಜವಾದ ಸಾಲಿನಿಂದ ಬರುತ್ತದೆ
(FAILED verification, BLOCKED verification, ಅಥವಾ CRITICAL/HIGH drift). ಪ್ರತಿ ನಿಯಮಕ್ಕೆ
ಹೆಸರು ಇದೆ, ಮತ್ತು ಆ ಹೆಸರು risk ನಲ್ಲಿ ಉಳಿಯುತ್ತದೆ - ಯಾರಾದರೂ ಪರಿಶೀಲಿಸಬಹುದು.

THE SCORE (documented once, used everywhere)
--------------------------------------------
    risk_score = probability x impact        each axis 1-5, so score 1-25
    1-4   -> LOW
    5-9   -> MEDIUM
    10-16 -> HIGH
    17-25 -> CRITICAL

Both axes come from the finding, not from a random number:

    finding                                  probability  impact
    FAILED verification, critical severity        5          5
    FAILED verification, high severity            4          4
    FAILED verification, medium severity          3          3
    FAILED verification, low severity             2          2
    BLOCKED (required evidence missing)           4       3 or 4 *
    NEEDS_REVIEW (evidence cannot answer)         3       3 or 4 *
    open CRITICAL drift                           4          5
    open HIGH drift                               3          4

    * impact 4 when the verification's severity is CRITICAL, else 3.

Why probability 5 for a *known* failure? "Probability" here is "probability this hurts
the migration if nothing changes", and a failure that has already been observed is as
certain as it gets. That definition is written down so nobody has to guess what the
column means.

THRESHOLD: MEDIUM and LOW drifts do not create risks
----------------------------------------------------
They remain visible on the drift dashboard and still count in readiness. Turning every
50 GB disk difference into a risk row would bury the two findings that matter.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from app.core.assessment_enums import (
    ConfigurationType,
    RiskCategory,
    RiskLevel,
    Severity,
    VerificationStatus,
    VerificationType,
)

# ---------------------------------------------------------------------------
# Score -> level
# ---------------------------------------------------------------------------
LEVEL_BANDS: Final[tuple[tuple[int, int, RiskLevel], ...]] = (
    (1, 4, RiskLevel.LOW),
    (5, 9, RiskLevel.MEDIUM),
    (10, 16, RiskLevel.HIGH),
    (17, 25, RiskLevel.CRITICAL),
)


def risk_level_for(score: int) -> RiskLevel:
    """Band the score. Bands are inclusive, and the table is the specification."""
    for low, high, level in LEVEL_BANDS:
        if low <= score <= high:
            return level
    raise ValueError(f"risk score {score} is outside 1-25")


def score_of(probability: int, impact: int) -> int:
    """The only place the multiplication happens."""
    if not 1 <= probability <= 5 or not 1 <= impact <= 5:
        raise ValueError("probability and impact must each be within 1-5")
    return probability * impact


PRIORITY_BY_LEVEL: Final[dict[RiskLevel, str]] = {
    RiskLevel.CRITICAL: "P1",
    RiskLevel.HIGH: "P2",
    RiskLevel.MEDIUM: "P3",
    RiskLevel.LOW: "P4",
}

SEVERITY_BY_LEVEL: Final[dict[RiskLevel, Severity]] = {
    RiskLevel.CRITICAL: Severity.CRITICAL,
    RiskLevel.HIGH: Severity.HIGH,
    RiskLevel.MEDIUM: Severity.MEDIUM,
    RiskLevel.LOW: Severity.LOW,
}


# ---------------------------------------------------------------------------
# Category mapping
# ---------------------------------------------------------------------------
VERIFICATION_CATEGORY: Final[dict[VerificationType, RiskCategory]] = {
    VerificationType.INFRASTRUCTURE_VERIFICATION: RiskCategory.INFRASTRUCTURE_RISK,
    VerificationType.NETWORK_VERIFICATION: RiskCategory.NETWORK_RISK,
    VerificationType.SECURITY_VERIFICATION: RiskCategory.SECURITY_RISK,
    VerificationType.DATABASE_VERIFICATION: RiskCategory.DATABASE_RISK,
    VerificationType.APPLICATION_VERIFICATION: RiskCategory.APPLICATION_RISK,
    VerificationType.PERFORMANCE_VERIFICATION: RiskCategory.PERFORMANCE_RISK,
    VerificationType.BACKUP_VERIFICATION: RiskCategory.BACKUP_RISK,
    VerificationType.RECOVERY_VERIFICATION: RiskCategory.RECOVERY_RISK,
}

CONFIGURATION_CATEGORY: Final[dict[ConfigurationType, RiskCategory]] = {
    ConfigurationType.COMPUTE: RiskCategory.INFRASTRUCTURE_RISK,
    ConfigurationType.STORAGE: RiskCategory.INFRASTRUCTURE_RISK,
    ConfigurationType.NETWORK: RiskCategory.NETWORK_RISK,
    ConfigurationType.DATABASE: RiskCategory.DATABASE_RISK,
    ConfigurationType.SECURITY: RiskCategory.SECURITY_RISK,
    ConfigurationType.IAM: RiskCategory.SECURITY_RISK,
    ConfigurationType.APPLICATION: RiskCategory.APPLICATION_RISK,
    ConfigurationType.BACKUP: RiskCategory.BACKUP_RISK,
}


@dataclass(frozen=True)
class CategoryNarrative:
    """The three sentences every risk must carry, per category."""

    why_it_matters: str
    business_impact: str
    responsible_role: str


NARRATIVES: Final[dict[RiskCategory, CategoryNarrative]] = {
    RiskCategory.SECURITY_RISK: CategoryNarrative(
        why_it_matters=(
            "A security control that is missing or misconfigured removes a boundary the "
            "rest of the migration plan assumes is present."
        ),
        business_impact=(
            "Data exposure or unauthorised access during or after cutover; regulatory "
            "notification duties if personal data is involved."
        ),
        responsible_role="Security Engineer",
    ),
    RiskCategory.NETWORK_RISK: CategoryNarrative(
        why_it_matters=(
            "Network reachability decides whether users and internal services can reach "
            "the migrated workload at all, and who else can."
        ),
        business_impact="Extended cutover downtime, or exposure of services intended to be private.",
        responsible_role="Network Engineer",
    ),
    RiskCategory.INFRASTRUCTURE_RISK: CategoryNarrative(
        why_it_matters=(
            "Compute and storage characteristics determine whether the target can carry "
            "the same load as the source."
        ),
        business_impact="Degraded performance, unexpected cost, or a second migration window.",
        responsible_role="Cloud Platform Engineer",
    ),
    RiskCategory.DATABASE_RISK: CategoryNarrative(
        why_it_matters=(
            "The database is usually the part of a migration that cannot be rolled back "
            "quickly, and the part whose loss is unrecoverable."
        ),
        business_impact="Data loss or a prolonged write freeze; recovery depends on backups that may not exist.",
        responsible_role="Database Administrator",
    ),
    RiskCategory.APPLICATION_RISK: CategoryNarrative(
        why_it_matters=(
            "An application that reports unhealthy after migration is not migrated, "
            "whatever the infrastructure says."
        ),
        business_impact="Customer-facing errors immediately after cutover.",
        responsible_role="Application Owner",
    ),
    RiskCategory.PERFORMANCE_RISK: CategoryNarrative(
        why_it_matters=(
            "Latency regressions are the most common post-migration complaint and the "
            "easiest to miss before cutover."
        ),
        business_impact="Abandoned sessions, SLA breach, support load.",
        responsible_role="Performance Engineer",
    ),
    RiskCategory.BACKUP_RISK: CategoryNarrative(
        why_it_matters=(
            "Without a recent backup there is no recovery point, so any later failure "
            "becomes a data-loss event."
        ),
        business_impact="Unbounded recovery time objective; potential permanent data loss.",
        responsible_role="Backup Administrator",
    ),
    RiskCategory.RECOVERY_RISK: CategoryNarrative(
        why_it_matters=(
            "An untested restore is a plan, not a capability. The only proof is a restore "
            "that actually ran."
        ),
        business_impact="Recovery expectations that cannot be met in an incident.",
        responsible_role="Platform Reliability Engineer",
    ),
    RiskCategory.COMPLIANCE_RISK: CategoryNarrative(
        why_it_matters=(
            "A required check with no usable evidence cannot be reported as passing to an "
            "auditor, a customer or an internal change board."
        ),
        business_impact="Change approval withheld, audit finding, or a sign-off that cannot be defended.",
        responsible_role="Delivery Lead",
    ),
}


# ---------------------------------------------------------------------------
# Drafts
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class RiskDraft:
    """A risk ready to be persisted. No database types, so it is trivially testable."""

    rule_key: str
    source_type: str
    source_id: int | None
    risk_name: str
    risk_category: RiskCategory
    description: str
    probability: int
    impact: int
    why_it_matters: str
    business_impact: str
    recommended_action: str
    responsible_role: str
    verification_requirement: str

    @property
    def risk_score(self) -> int:
        return score_of(self.probability, self.impact)

    @property
    def risk_level(self) -> RiskLevel:
        return risk_level_for(self.risk_score)

    @property
    def severity(self) -> Severity:
        return SEVERITY_BY_LEVEL[self.risk_level]

    @property
    def priority(self) -> str:
        return PRIORITY_BY_LEVEL[self.risk_level]

    @property
    def dedupe_key(self) -> str:
        """Stable identity: the same finding always produces the same key."""
        return f"{self.rule_key}:{self.source_type}:{self.source_id}"


def _axes_for_severity(severity: Severity) -> tuple[int, int]:
    return {
        Severity.CRITICAL: (5, 5),
        Severity.HIGH: (4, 4),
        Severity.MEDIUM: (3, 3),
        Severity.LOW: (2, 2),
    }[severity]


def draft_from_failed_verification(verification) -> RiskDraft:
    """A rule that ran and disagreed. The strongest signal the platform has."""
    narrative = NARRATIVES[VERIFICATION_CATEGORY[verification.verification_type]]
    probability, impact = _axes_for_severity(verification.severity)

    return RiskDraft(
        rule_key="VRF-FAILED",
        source_type="verification",
        source_id=verification.id,
        risk_name=f"{verification.verification_name} failed",
        risk_category=VERIFICATION_CATEGORY[verification.verification_type],
        description=(
            f"Verification '{verification.rule_key}' is FAILED. "
            f"Expected: {verification.expected_result or 'n/a'}. "
            f"Observed: {verification.actual_result or 'n/a'}."
        ),
        probability=probability,
        impact=impact,
        why_it_matters=narrative.why_it_matters,
        business_impact=narrative.business_impact,
        recommended_action=(verification.details or {}).get("explanation")
        or "Correct the configuration and execute the verification again.",
        responsible_role=narrative.responsible_role,
        verification_requirement=(
            f"Re-execute '{verification.rule_key}' and obtain status PASSED."
        ),
    )


def draft_from_missing_evidence(verification) -> RiskDraft:
    """A required check that could not run at all -> a compliance gap, not a failure."""
    narrative = NARRATIVES[RiskCategory.COMPLIANCE_RISK]
    impact = 4 if verification.severity is Severity.CRITICAL else 3

    return RiskDraft(
        rule_key="EVD-MISSING",
        source_type="verification",
        source_id=verification.id,
        risk_name=f"No evidence for '{verification.verification_name}'",
        risk_category=RiskCategory.COMPLIANCE_RISK,
        description=(
            f"Verification '{verification.rule_key}' is BLOCKED: no evidence of the "
            "required category exists in this project."
        ),
        probability=4,
        impact=impact,
        why_it_matters=narrative.why_it_matters,
        business_impact=narrative.business_impact,
        recommended_action=(
            (verification.details or {}).get("explanation")
            or "Upload the required evidence, then execute the verification."
        ),
        responsible_role=narrative.responsible_role,
        verification_requirement=(
            f"Upload evidence and obtain a PASSED verdict for '{verification.rule_key}'."
        ),
    )


def draft_from_needs_review(verification) -> RiskDraft:
    """Evidence exists but cannot answer the question - a weaker, still real, risk."""
    narrative = NARRATIVES[VERIFICATION_CATEGORY[verification.verification_type]]
    impact = 4 if verification.severity is Severity.CRITICAL else 3

    return RiskDraft(
        rule_key="VRF-UNPROVEN",
        source_type="verification",
        source_id=verification.id,
        risk_name=f"'{verification.verification_name}' cannot be proven",
        risk_category=VERIFICATION_CATEGORY[verification.verification_type],
        description=(
            f"Verification '{verification.rule_key}' is NEEDS_REVIEW: "
            f"{verification.actual_result or 'the evidence does not answer the question.'}"
        ),
        probability=3,
        impact=impact,
        why_it_matters=narrative.why_it_matters,
        business_impact=narrative.business_impact,
        recommended_action=(
            (verification.details or {}).get("explanation")
            or "Upload machine-readable evidence (JSON/CSV) that contains the required value."
        ),
        responsible_role=narrative.responsible_role,
        verification_requirement=(
            f"Re-execute '{verification.rule_key}' against a document the engine can read."
        ),
    )


def draft_from_drift(drift) -> RiskDraft | None:
    """CRITICAL/HIGH open drift -> risk. MEDIUM/LOW return None (documented threshold)."""
    if drift.severity not in (Severity.CRITICAL, Severity.HIGH):
        return None

    category = CONFIGURATION_CATEGORY[drift.configuration_type]
    narrative = NARRATIVES[category]
    critical = drift.severity is Severity.CRITICAL

    return RiskDraft(
        rule_key="DRF-CRITICAL" if critical else "DRF-HIGH",
        source_type="drift",
        source_id=drift.id,
        risk_name=f"Configuration drift: {drift.configuration_path}",
        risk_category=category,
        description=(
            f"{drift.drift_type.value.upper()} at '{drift.configuration_path}'. "
            f"Expected {drift.expected_value or '<absent>'}, actual "
            f"{drift.actual_value or '<absent>'}. Severity rule: {drift.severity_reason}"
        ),
        probability=4 if critical else 3,
        impact=5 if critical else 4,
        why_it_matters=narrative.why_it_matters,
        business_impact=narrative.business_impact,
        recommended_action=(
            f"Bring '{drift.configuration_path}' back to the expected value, or record why "
            "the difference is acceptable."
        ),
        responsible_role=narrative.responsible_role,
        verification_requirement=(
            "Upload a corrected `actual` snapshot, re-run drift detection, and resolve or "
            "accept every remaining HIGH/CRITICAL record."
        ),
    )


def drafts_for(verifications, drifts) -> list[RiskDraft]:
    """Apply every rule to the current findings of one project.

    Pure function: the service passes in rows, this returns drafts. That separation is
    why the scoring table can be unit-tested without a database.
    """
    drafts: list[RiskDraft] = []

    for verification in verifications:
        if verification.status is VerificationStatus.FAILED:
            drafts.append(draft_from_failed_verification(verification))
        elif verification.status is VerificationStatus.BLOCKED:
            drafts.append(draft_from_missing_evidence(verification))
        elif verification.status is VerificationStatus.NEEDS_REVIEW:
            drafts.append(draft_from_needs_review(verification))

    for drift in drifts:
        draft = draft_from_drift(drift)
        if draft is not None:
            drafts.append(draft)

    return drafts
