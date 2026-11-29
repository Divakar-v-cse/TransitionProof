"""Readiness scoring: ten dimensions, one weighted number, and gates that cannot be bought.

WHY A WEIGHTED SUM AND NOT A SINGLE CHECK
-----------------------------------------
A migration is not "ready" because one thing passed. It is ready when every material
question has been answered *and* nothing critical is open. A weighted score expresses
relative importance; the gates express the things importance cannot trade away.

THE ARITHMETIC (public on purpose)
----------------------------------
    dimension score d  in [0, 100]
    overall            = sum(weight_i * d_i) / 100          weights sum to 100
    level              90-100 READY | 75-89 CONDITIONALLY_READY
                       | 50-74 NEEDS_IMPROVEMENT | 0-49 NOT_READY

A dimension with **no data scores 0, never 100**. "We have no drift information" is not
"there is no drift". That single rule is why the number cannot be inflated by simply not
looking, which is the failure mode of every readiness dashboard built as an average of
whatever happens to exist.

GATES (applied after the arithmetic, and only ever downwards)
-------------------------------------------------------------
    * an unresolved CRITICAL security risk
    * a FAILED mandatory verification
    * mandatory evidence that is missing (no file of the required category)
    * the project itself is BLOCKED

If a gate fires, the level is capped at CONDITIONALLY_READY and the reason is listed.
A 96% project with one failed restore test is not "READY" - it is 96% with a blocker,
and the report says exactly that.

KANNADA: ಒಂದು ವಿಷಯ ಗೆದ್ದರೆ migration ಸಿದ್ಧ ಅಲ್ಲ. ಎಲ್ಲಾ ಪ್ರಶ್ನೆಗಳಿಗೆ ಉತ್ತರ + ಯಾವುದೇ
ಗಂಭೀರ ಸಮಸ್ಯೆ ತೆರೆದಿಲ್ಲ ಎಂದಾಗ ಮಾತ್ರ READY. ಮಾಹಿತಿ ಇಲ್ಲದ dimension ಗೆ 0 ಅಂಕ (100 ಅಲ್ಲ) -
"ನಮಗೆ ಗೊತ್ತಿಲ್ಲ" ಎಂಬುದು "ಸಮಸ್ಯೆ ಇಲ್ಲ" ಅಲ್ಲ. Gate ಗಳು ಅಂಕವನ್ನು ಮೇಲಕ್ಕೆ ಎತ್ತುವುದಿಲ್ಲ,
ಕೆಳಕ್ಕೆ ಮಾತ್ರ ಇಳಿಸುತ್ತವೆ.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Final

from app.core.assessment_enums import (
    OPEN_RISK_STATUSES,
    ReadinessLevel,
    RiskCategory,
    RiskLevel,
    Severity,
    VerificationStatus,
    VerificationType,
)
from app.core.enums import EvidenceCategory, ProjectStatus

# ---------------------------------------------------------------------------
# Weights
# ---------------------------------------------------------------------------
EVIDENCE = "evidence_completeness"
DRIFT = "configuration_drift"
RISKS = "risk_assessment"

# Dimension keys used in the stored JSON and returned by the API.
DIMENSION_KEYS: Final[tuple[str, ...]] = (
    EVIDENCE,
    "infrastructure_verification",
    "network_verification",
    "security_verification",
    "database_verification",
    "application_verification",
    "performance_verification",
    "backup_and_recovery_verification",
    DRIFT,
    RISKS,
)

DEFAULT_WEIGHTS: Final[dict[str, float]] = {
    EVIDENCE: 10.0,
    "infrastructure_verification": 10.0,
    "network_verification": 10.0,
    "security_verification": 15.0,
    "database_verification": 10.0,
    "application_verification": 10.0,
    "performance_verification": 10.0,
    "backup_and_recovery_verification": 10.0,
    DRIFT: 5.0,
    RISKS: 10.0,
}

# Which verification types feed which dimension. Backup and recovery share one dimension
# because in practice they are one capability: a backup nobody restored is not recovery.
VERIFICATION_DIMENSIONS: Final[dict[str, tuple[VerificationType, ...]]] = {
    "infrastructure_verification": (VerificationType.INFRASTRUCTURE_VERIFICATION,),
    "network_verification": (VerificationType.NETWORK_VERIFICATION,),
    "security_verification": (VerificationType.SECURITY_VERIFICATION,),
    "database_verification": (VerificationType.DATABASE_VERIFICATION,),
    "application_verification": (VerificationType.APPLICATION_VERIFICATION,),
    "performance_verification": (VerificationType.PERFORMANCE_VERIFICATION,),
    "backup_and_recovery_verification": (
        VerificationType.BACKUP_VERIFICATION,
        VerificationType.RECOVERY_VERIFICATION,
    ),
}

# Penalty per open finding, for the two dimensions that are "absence of bad things".
DRIFT_PENALTY: Final[dict[Severity, float]] = {
    Severity.CRITICAL: 50.0,
    Severity.HIGH: 25.0,
    Severity.MEDIUM: 10.0,
    Severity.LOW: 5.0,
}

RISK_PENALTY: Final[dict[RiskLevel, float]] = {
    RiskLevel.CRITICAL: 50.0,
    RiskLevel.HIGH: 25.0,
    RiskLevel.MEDIUM: 10.0,
    RiskLevel.LOW: 5.0,
}

def validate_weights(weights: dict[str, float]) -> dict[str, float]:
    """Every dimension, non-negative, summing to 100 (within a rounding tolerance)."""
    missing = set(DIMENSION_KEYS) - set(weights)
    unknown = set(weights) - set(DIMENSION_KEYS)
    if missing:
        raise ValueError(f"weights are missing dimensions: {', '.join(sorted(missing))}")
    if unknown:
        raise ValueError(f"weights contain unknown dimensions: {', '.join(sorted(unknown))}")
    if any(value < 0 for value in weights.values()):
        raise ValueError("weights cannot be negative")
    total = sum(weights.values())
    if abs(total - 100.0) > 0.01:
        raise ValueError(f"weights must sum to 100, got {total:g}")
    return dict(weights)


def level_for(score: float) -> ReadinessLevel:
    if score >= 90:
        return ReadinessLevel.READY
    if score >= 75:
        return ReadinessLevel.CONDITIONALLY_READY
    if score >= 50:
        return ReadinessLevel.NEEDS_IMPROVEMENT
    return ReadinessLevel.NOT_READY


# ---------------------------------------------------------------------------
# Result
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class DimensionScore:
    dimension: str
    weight: float
    score: float  # 0-100
    detail: str

    @property
    def weighted_points(self) -> float:
        return round(self.weight * self.score / 100.0, 2)

    def as_dict(self) -> dict[str, Any]:
        return {
            "dimension": self.dimension,
            "weight": self.weight,
            "score": round(self.score, 2),
            "weighted_points": self.weighted_points,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class ReadinessResult:
    overall_score: float
    readiness_level: ReadinessLevel
    dimensions: list[DimensionScore]
    blocking_reasons: list[str]
    counts: dict[str, Any]
    weights: dict[str, float] = field(default_factory=dict)

    @property
    def is_blocked(self) -> bool:
        return bool(self.blocking_reasons)


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ReadinessInputs:
    """Everything the calculation needs, already loaded. No session, no queries."""

    project_status: ProjectStatus
    evidence_categories: frozenset[EvidenceCategory]
    verifications: list[Any]
    open_drifts: list[Any]
    open_risks: list[Any]
    has_any_drift: bool
    has_any_risk_assessment: bool
    required_rules_by_type: dict[VerificationType, int]


# ---------------------------------------------------------------------------
# Dimension scores
# ---------------------------------------------------------------------------
def _evidence_score(inputs: ReadinessInputs) -> DimensionScore:
    total = len(EvidenceCategory)
    present = len(inputs.evidence_categories)
    score = present / total * 100 if total else 0.0
    missing = sorted(c.value for c in EvidenceCategory if c not in inputs.evidence_categories)
    detail = (
        f"{present} of {total} evidence categories have at least one file."
        + (f" Missing: {', '.join(missing[:5])}." if missing else "")
    )
    return DimensionScore(EVIDENCE, DEFAULT_WEIGHTS[EVIDENCE], score, detail)


def _verification_score(
    dimension: str, verification_types: tuple[VerificationType, ...], inputs: ReadinessInputs
) -> DimensionScore:
    rules = sum(inputs.required_rules_by_type.get(vt, 0) for vt in verification_types)
    rows = [
        row
        for row in inputs.verifications
        if row.verification_type in verification_types
    ]
    passed = sum(1 for row in rows if row.status is VerificationStatus.PASSED)

    if rules == 0:  # pragma: no cover - defensive; the rule book always has rules
        return DimensionScore(dimension, DEFAULT_WEIGHTS[dimension], 0.0, "No rules defined.")

    score = passed / rules * 100
    detail = (
        f"{passed} of {rules} required check(s) passed"
        + ("" if rows else "; none registered yet")
        + "."
    )
    return DimensionScore(dimension, DEFAULT_WEIGHTS[dimension], score, detail)


def _drift_score(inputs: ReadinessInputs) -> DimensionScore:
    if not inputs.has_any_drift:
        # No comparison has ever run. That is a gap, not a clean bill of health.
        return DimensionScore(
            DRIFT,
            DEFAULT_WEIGHTS[DRIFT],
            0.0,
            "No configuration comparison has been run, so drift is unknown.",
        )
    penalty = sum(DRIFT_PENALTY[item.severity] for item in inputs.open_drifts)
    score = max(0.0, 100.0 - penalty)
    detail = (
        f"{len(inputs.open_drifts)} open drift record(s); "
        f"{penalty:g} points deducted."
    )
    return DimensionScore(DRIFT, DEFAULT_WEIGHTS[DRIFT], score, detail)


def _risk_score(inputs: ReadinessInputs) -> DimensionScore:
    if not inputs.has_any_risk_assessment:
        return DimensionScore(
            RISKS,
            DEFAULT_WEIGHTS[RISKS],
            0.0,
            "No risk assessment has been run, so residual risk is unknown.",
        )
    penalty = sum(RISK_PENALTY[item.risk_level] for item in inputs.open_risks)
    score = max(0.0, 100.0 - penalty)
    detail = (
        f"{len(inputs.open_risks)} open risk(s); {penalty:g} points deducted."
    )
    return DimensionScore(RISKS, DEFAULT_WEIGHTS[RISKS], score, detail)


# ---------------------------------------------------------------------------
# Gates
# ---------------------------------------------------------------------------
def blocking_reasons(inputs: ReadinessInputs) -> list[str]:
    """Reasons a READY verdict is impossible, in a stable order."""
    reasons: list[str] = []

    if inputs.project_status is ProjectStatus.BLOCKED:
        reasons.append("The project status is BLOCKED.")

    for risk in inputs.open_risks:
        if (
            risk.risk_category is RiskCategory.SECURITY_RISK
            and risk.risk_level is RiskLevel.CRITICAL
            and risk.status in OPEN_RISK_STATUSES
        ):
            reasons.append(f"Unresolved CRITICAL security risk: '{risk.risk_name}'.")

    failed = [
        row
        for row in inputs.verifications
        if row.status is VerificationStatus.FAILED and getattr(row, "mandatory", True)
    ]
    for row in failed:
        reasons.append(f"Mandatory verification failed: '{row.rule_key}'.")

    # Mandatory evidence that is absent altogether. A verification row that is BLOCKED or
    # NEEDS_REVIEW is reported here too: either way, the proof is not there.
    unresolved = [
        row
        for row in inputs.verifications
        if row.status in {VerificationStatus.BLOCKED, VerificationStatus.NEEDS_REVIEW}
    ]
    for row in unresolved:
        reasons.append(
            f"Mandatory evidence missing or unusable for '{row.rule_key}' "
            f"({row.status.value})."
        )

    if not inputs.has_any_drift:
        reasons.append("Configuration drift has never been checked.")
    if not inputs.has_any_risk_assessment:
        reasons.append("Risk assessment has never been run.")

    return reasons


# ---------------------------------------------------------------------------
# Assessment
# ---------------------------------------------------------------------------
def assess(inputs: ReadinessInputs, weights: dict[str, float] | None = None) -> ReadinessResult:
    """Compute the score, the level and the gates. Pure: no I/O whatsoever."""
    applied = validate_weights(weights or DEFAULT_WEIGHTS)

    dimensions = [_evidence_score(inputs)]
    for dimension, verification_types in VERIFICATION_DIMENSIONS.items():
        dimensions.append(_verification_score(dimension, verification_types, inputs))
    dimensions.append(_drift_score(inputs))
    dimensions.append(_risk_score(inputs))

    # Weights are configurable, so apply the caller's weight to each dimension rather than
    # the default baked into it at construction time.
    dimensions = [
        DimensionScore(item.dimension, applied[item.dimension], item.score, item.detail)
        for item in dimensions
    ]

    overall = round(sum(item.weighted_points for item in dimensions), 2)
    level = level_for(overall)

    reasons = blocking_reasons(inputs)
    if reasons and level is ReadinessLevel.READY:
        # A gate can only ever lower the verdict. Never raise it.
        level = ReadinessLevel.CONDITIONALLY_READY

    open_critical_risks = sum(
        1
        for risk in inputs.open_risks
        if risk.risk_level is RiskLevel.CRITICAL and risk.status in OPEN_RISK_STATUSES
    )
    counts = {
        "evidence_categories_present": len(inputs.evidence_categories),
        "evidence_categories_total": len(EvidenceCategory),
        "evidence_completeness_pct": round(
            len(inputs.evidence_categories) / len(EvidenceCategory) * 100, 2
        ),
        "verifications_total": len(inputs.verifications),
        "verifications_passed": sum(
            1 for row in inputs.verifications if row.status is VerificationStatus.PASSED
        ),
        "verifications_failed": sum(
            1 for row in inputs.verifications if row.status is VerificationStatus.FAILED
        ),
        "verifications_blocked": sum(
            1 for row in inputs.verifications if row.status is VerificationStatus.BLOCKED
        ),
        "open_drifts": len(inputs.open_drifts),
        "open_critical_drifts": sum(
            1 for drift in inputs.open_drifts if drift.severity is Severity.CRITICAL
        ),
        "open_risks": len(inputs.open_risks),
        "open_critical_risks": open_critical_risks,
        "blocking_reasons": len(reasons),
    }

    return ReadinessResult(
        overall_score=overall,
        readiness_level=level,
        dimensions=dimensions,
        blocking_reasons=reasons,
        counts=counts,
        weights=applied,
    )
