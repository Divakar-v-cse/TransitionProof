"""The verification rule book: every check, the exact comparison it makes, and why.

THE ONE DESIGN RULE
-------------------
A rule is **data plus a pure function**. It never touches the database, the network or
FastAPI. `evaluate_document()` takes bytes and returns a verdict. That is what makes
"why did this fail?" answerable months later: the comparison is written down, and the
row stores the expected text, the observed value and a stable reason code.

WHAT THIS ENGINE REFUSES TO DO
------------------------------
* It never returns PASSED because a file exists. A file that cannot be parsed is
  NEEDS_REVIEW; a file that has nothing to say about the question is NEEDS_REVIEW.
* It never reads a screenshot or a PDF and pretends to know what is in it. Those
  formats are accepted as *evidence of record* by Phase 6, but a rule that needs a
  configuration value requires JSON or CSV. A PNG gets NEEDS_REVIEW/unsupported_format.
* It never invents an expectation. Each rule's expectation is either a fixed value
  (documented next to the rule) or a threshold (documented next to the rule), never a
  guess made at execution time.

THREE OUTCOMES, AND WHY THE THIRD EXISTS
----------------------------------------
  matched=True   -> PASSED
  matched=False  -> FAILED
  matched=None   -> NEEDS_REVIEW ("the document does not answer this")

Treating None as FAILED would punish a team for uploading a partial document; treating
it as PASSED would be a lie. NEEDS_REVIEW is the honest middle, and it still blocks
READY (a mandatory verification that is not PASSED blocks - see `readiness.py`).

KANNADA: ಪ್ರತಿ ನಿಯಮವೂ ಒಂದು ಸ್ಪಷ್ಟ ಹೋಲಿಕೆ. ಫೈಲ್ ಇದ್ದರೆ ಸಾಕು ಎಂದು PASSED ಕೊಡುವುದಿಲ್ಲ.
JSON/CSV ಓದಲಾಗದಿದ್ದರೆ NEEDS_REVIEW - ಸುಳ್ಳು PASSED ಅಲ್ಲ, ಮತ್ತು ತಪ್ಪು FAILED ಕೂಡ ಅಲ್ಲ.
"""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Final, Protocol

from app.core.assessment_enums import Severity, VerificationStatus, VerificationType
from app.core.enums import EvidenceCategory


# ---------------------------------------------------------------------------
# Document parsing
# ---------------------------------------------------------------------------
class DocumentError(Exception):
    """The bytes are not a document this engine can read."""

    def __init__(self, message: str, *, code: str) -> None:
        super().__init__(message)
        self.message = message
        self.code = code


def _decode(content: bytes) -> str:
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DocumentError(
            "The file is not UTF-8 text, so it cannot be read as JSON or CSV.",
            code="not_utf8",
        ) from exc


def parse_document(content: bytes, filename: str) -> tuple[str, Any]:
    """Return `("json", obj)` or `("csv", rows)` for bytes the engine can reason about.

    Raises `DocumentError` with a stable code for anything else - including images and
    PDFs, where the honest answer is "this engine cannot read that".
    """
    suffix = PurePosixPath(filename.lower()).suffix

    if suffix == ".json":
        try:
            return "json", json.loads(_decode(content))
        except json.JSONDecodeError as exc:
            raise DocumentError(
                f"The file is not valid JSON (line {exc.lineno}, column {exc.colno}).",
                code="invalid_json",
            ) from exc

    if suffix == ".csv":
        rows = list(csv.DictReader(io.StringIO(_decode(content))))
        if not rows:
            raise DocumentError("The CSV has a header but no data rows.", code="empty_csv")
        return "csv", rows

    if suffix == ".txt":
        return "text", _decode(content)

    raise DocumentError(
        f"A {suffix or 'file'} cannot be checked by a rule: it carries no machine-readable "
        "value. Upload JSON or CSV for structured verification, or record the verdict "
        "manually with remarks.",
        code="unsupported_format",
    )


# ---------------------------------------------------------------------------
# JSON path resolution
# ---------------------------------------------------------------------------
def resolve_path(payload: Any, path: str) -> tuple[bool, Any]:
    """Walk `a.b[0].c` through a parsed document. Returns (found, value).

    A missing key returns found=False rather than raising: "the document does not say"
    is a normal outcome, not an exception.
    """
    current = payload
    for raw_part in path.split("."):
        part = raw_part.strip()
        if not part:
            continue

        name, _, index_part = part.partition("[")
        if name:
            if not isinstance(current, dict) or name not in current:
                return False, None
            current = current[name]

        if index_part:
            if not index_part.endswith("]"):
                return False, None
            try:
                index = int(index_part[:-1])
            except ValueError:
                return False, None
            if not isinstance(current, list) or index >= len(current) or index < -len(current):
                return False, None
            current = current[index]

    return True, current


def _render(value: Any) -> str:
    """A short, stable text form for the `actual_result` column."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return value if len(value) <= 120 else value[:117] + "..."
    if isinstance(value, list):
        return f"list[{len(value)}] " + json.dumps(value[:3], ensure_ascii=False)[:100]
    if isinstance(value, dict):
        return "object{" + ", ".join(sorted(value)[:5]) + "}"
    return str(value)


@dataclass(frozen=True)
class Check:
    """One comparison, reduced to three possible answers."""

    # True = matched, False = contradicted, None = the document does not say.
    matched: bool | None
    actual: str
    reason: str  # stable code, e.g. "value_mismatch", "field_missing"
    detail: str  # one sentence a human can act on


# ---------------------------------------------------------------------------
# Predicates
# ---------------------------------------------------------------------------
class Predicate(Protocol):
    """A named comparison over a parsed document."""

    def expected_text(self) -> str: ...

    def applies_to(self) -> str: ...  # "json" or "csv"

    def evaluate(self, document: Any) -> Check: ...


@dataclass(frozen=True)
class JsonEquals:
    """The value at `path` must equal `expected` (booleans and strings both work)."""

    path: str
    expected: Any
    reason_hint: str = "value_mismatch"

    def expected_text(self) -> str:
        return f"{self.path} == {_render(self.expected)}"

    def applies_to(self) -> str:
        return "json"

    def evaluate(self, document: Any) -> Check:
        found, value = resolve_path(document, self.path)
        if not found:
            return Check(
                matched=None,
                actual=f"{self.path} is absent",
                reason="field_missing",
                detail=f"The document has no value at '{self.path}'.",
            )
        if value == self.expected:
            return Check(
                matched=True,
                actual=_render(value),
                reason="value_match",
                detail=f"'{self.path}' is {_render(value)}, as required.",
            )
        return Check(
            matched=False,
            actual=_render(value),
            reason=self.reason_hint,
            detail=(
                f"'{self.path}' is {_render(value)} but must be "
                f"{_render(self.expected)}."
            ),
        )


@dataclass(frozen=True)
class JsonPresent:
    """The value at `path` must exist and be non-empty."""

    path: str

    def expected_text(self) -> str:
        return f"{self.path} is present and not empty"

    def applies_to(self) -> str:
        return "json"

    def evaluate(self, document: Any) -> Check:
        found, value = resolve_path(document, self.path)
        if not found:
            return Check(
                matched=None,
                actual=f"{self.path} is absent",
                reason="field_missing",
                detail=f"The document has no value at '{self.path}'.",
            )
        if value in (None, "", [], {}):
            return Check(
                matched=False,
                actual=_render(value),
                reason="value_empty",
                detail=f"'{self.path}' is present but empty.",
            )
        return Check(
            matched=True,
            actual=_render(value),
            reason="value_present",
            detail=f"'{self.path}' is set.",
        )


@dataclass(frozen=True)
class JsonNumberAtLeast:
    path: str
    minimum: float
    unit: str = ""

    def expected_text(self) -> str:
        return f"{self.path} >= {self.minimum}{self.unit}"

    def applies_to(self) -> str:
        return "json"

    def evaluate(self, document: Any) -> Check:
        return _compare_number(document, self.path, self.minimum, self.unit, at_least=True)


@dataclass(frozen=True)
class JsonNumberAtMost:
    path: str
    maximum: float
    unit: str = ""

    def expected_text(self) -> str:
        return f"{self.path} <= {self.maximum}{self.unit}"

    def applies_to(self) -> str:
        return "json"

    def evaluate(self, document: Any) -> Check:
        return _compare_number(document, self.path, self.maximum, self.unit, at_least=False)


def _compare_number(
    document: Any, path: str, bound: float, unit: str, *, at_least: bool
) -> Check:
    found, value = resolve_path(document, path)
    if not found:
        return Check(
            matched=None,
            actual=f"{path} is absent",
            reason="field_missing",
            detail=f"The document has no value at '{path}'.",
        )
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return Check(
            matched=None,
            actual=_render(value),
            reason="not_a_number",
            detail=f"'{path}' is not numeric, so no threshold can be applied to it.",
        )

    ok = value >= bound if at_least else value <= bound
    comparison = "at least" if at_least else "at most"
    return Check(
        matched=ok,
        actual=f"{_render(value)}{unit}",
        reason="threshold_met" if ok else "threshold_missed",
        detail=(
            f"'{path}' is {_render(value)}{unit}, which must be {comparison} "
            f"{bound:g}{unit}."
        ),
    )


@dataclass(frozen=True)
class CsvValuesIn:
    """Every row's `column` must be one of `allowed`.

    The check reports the offending rows (up to three) so a failed verdict is
    actionable instead of "some row is wrong".

    KANNADA: CSV ನ ಪ್ರತಿ ಸಾಲಿನ `column` ಮೌಲ್ಯ ಅನುಮತಿಸಿದ ಪಟ್ಟಿಯಲ್ಲಿ ಇರಬೇಕು.
    ತಪ್ಪಾದ ಸಾಲುಗಳನ್ನು ತೋರಿಸುತ್ತೇವೆ - "ಏನೋ ತಪ್ಪು" ಎಂದು ಹೇಳುವುದಿಲ್ಲ.
    """

    column: str
    allowed: frozenset[str]

    def expected_text(self) -> str:
        return f"every row: {self.column} in {{{', '.join(sorted(self.allowed))}}}"

    def applies_to(self) -> str:
        return "csv"

    def evaluate(self, document: Any) -> Check:
        rows: list[dict[str, str]] = document
        header = set(rows[0]) if rows else set()
        if self.column not in header:
            return Check(
                matched=None,
                actual=f"columns: {', '.join(sorted(header))}",
                reason="column_missing",
                detail=f"The CSV has no '{self.column}' column.",
            )

        bad: list[str] = []
        for index, row in enumerate(rows, start=2):  # row 1 is the header
            raw = (row.get(self.column) or "").strip().lower()
            if raw not in self.allowed:
                bad.append(f"line {index}={raw or '<empty>'}")

        total = len(rows)
        if not bad:
            return Check(
                matched=True,
                actual=f"{total} row(s), all '{self.column}' values allowed",
                reason="values_allowed",
                detail=f"All {total} row(s) have an acceptable '{self.column}'.",
            )
        return Check(
            matched=False,
            actual=f"{len(bad)} of {total} row(s) not allowed: " + ", ".join(bad[:3]),
            reason="value_not_allowed",
            detail=(
                f"{len(bad)} of {total} row(s) have a '{self.column}' outside "
                f"{{{', '.join(sorted(self.allowed))}}}."
            ),
        )


@dataclass(frozen=True)
class CsvRowCountAtLeast:
    minimum: int

    def expected_text(self) -> str:
        return f"at least {self.minimum} data row(s)"

    def applies_to(self) -> str:
        return "csv"

    def evaluate(self, document: Any) -> Check:
        total = len(document)
        return Check(
            matched=total >= self.minimum,
            actual=f"{total} row(s)",
            reason="row_count_met" if total >= self.minimum else "row_count_short",
            detail=f"The CSV has {total} data row(s); at least {self.minimum} is required.",
        )


# ---------------------------------------------------------------------------
# The rules
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class VerificationRule:
    """One question, its evidence requirement, and the comparison that answers it."""

    key: str
    verification_type: VerificationType
    title: str
    description: str
    severity: Severity
    evidence_categories: tuple[EvidenceCategory, ...]
    predicate: Predicate
    remediation: str
    # Deliberately last so the rules below read top-down.
    mandatory: bool = True


DEFAULT_RULES: Final[tuple[VerificationRule, ...]] = (
    VerificationRule(
        key="security.tls_enabled",
        verification_type=VerificationType.SECURITY_VERIFICATION,
        title="TLS is enabled in transit",
        description="The security configuration states that TLS terminates the connection.",
        severity=Severity.CRITICAL,
        evidence_categories=(EvidenceCategory.SECURITY_CONFIGURATION,),
        predicate=JsonEquals("security.tls_enabled", True),
        remediation="Enable TLS on the load balancer listener and re-upload the configuration.",
    ),
    VerificationRule(
        key="security.public_ingress_disabled",
        verification_type=VerificationType.SECURITY_VERIFICATION,
        title="No world-open ingress",
        description="The security configuration must not allow 0.0.0.0/0 ingress.",
        severity=Severity.CRITICAL,
        evidence_categories=(EvidenceCategory.SECURITY_CONFIGURATION,),
        predicate=JsonEquals("security.public_ingress_allowed", False),
        remediation="Restrict the security group to the corporate CIDR and re-upload.",
    ),
    VerificationRule(
        key="infra.ebs_encryption_enabled",
        verification_type=VerificationType.INFRASTRUCTURE_VERIFICATION,
        title="Target storage is encrypted at rest",
        description="The target infrastructure report must show encryption enabled.",
        severity=Severity.CRITICAL,
        evidence_categories=(EvidenceCategory.TARGET_INFRASTRUCTURE,),
        predicate=JsonEquals("storage.encryption_enabled", True),
        remediation="Enable EBS encryption (or the KMS key) and re-run the inventory.",
    ),
    VerificationRule(
        key="infra.instance_type_declared",
        verification_type=VerificationType.INFRASTRUCTURE_VERIFICATION,
        title="Compute size is recorded",
        description="The target report names an instance type, so capacity can be reviewed.",
        severity=Severity.MEDIUM,
        evidence_categories=(EvidenceCategory.TARGET_INFRASTRUCTURE,),
        predicate=JsonPresent("compute.instance_type"),
        remediation="Record the instance type in the target inventory export.",
    ),
    VerificationRule(
        key="network.https_listener_enabled",
        verification_type=VerificationType.NETWORK_VERIFICATION,
        title="HTTPS listener exists",
        description="The network configuration must contain an HTTPS (443) listener.",
        severity=Severity.HIGH,
        evidence_categories=(EvidenceCategory.NETWORK_CONFIGURATION,),
        predicate=JsonEquals("network.https_listener_enabled", True),
        remediation="Add an HTTPS listener and re-export the load balancer configuration.",
    ),
    VerificationRule(
        key="database.replica_configured",
        verification_type=VerificationType.DATABASE_VERIFICATION,
        title="Read replica endpoint recorded",
        description="The database migration record must name a replica endpoint.",
        severity=Severity.HIGH,
        evidence_categories=(EvidenceCategory.DATABASE_MIGRATION,),
        predicate=JsonPresent("database.replica_endpoint"),
        remediation="Create the read replica and record its endpoint in the migration export.",
    ),
    VerificationRule(
        key="database.backup_retention_days",
        verification_type=VerificationType.DATABASE_VERIFICATION,
        title="Backup retention is at least 7 days",
        description="Project rule: a migration needs a week of restore points.",
        severity=Severity.MEDIUM,
        evidence_categories=(EvidenceCategory.DATABASE_MIGRATION,),
        predicate=JsonNumberAtLeast("database.backup_retention_days", 7, " days"),
        remediation="Raise the automated backup retention window to 7 days or more.",
    ),
    VerificationRule(
        key="application.health_status_ok",
        verification_type=VerificationType.APPLICATION_VERIFICATION,
        title="Application health status is ok",
        description="The application export must report health_status = ok.",
        severity=Severity.HIGH,
        evidence_categories=(
            EvidenceCategory.APPLICATION_MIGRATION,
            EvidenceCategory.VALIDATION_REPORT,
        ),
        predicate=JsonEquals("application.health_status", "ok"),
        remediation="Fix the failing dependency and re-run the post-migration smoke test.",
    ),
    VerificationRule(
        key="application.validation_rows_healthy",
        verification_type=VerificationType.APPLICATION_VERIFICATION,
        title="Every validation row is healthy",
        description="CSV validation report: no row may carry a status other than ok/healthy/running.",
        severity=Severity.MEDIUM,
        evidence_categories=(EvidenceCategory.VALIDATION_REPORT,),
        predicate=CsvValuesIn("status", frozenset({"ok", "healthy", "running", "passed"})),
        remediation="Investigate the failing rows, fix them, re-run the validation suite.",
    ),
    VerificationRule(
        key="performance.p95_latency_ms",
        verification_type=VerificationType.PERFORMANCE_VERIFICATION,
        title="p95 latency within 500 ms",
        description="Project rule: a 500 ms p95 ceiling for the migrated application.",
        severity=Severity.HIGH,
        evidence_categories=(EvidenceCategory.PERFORMANCE_TEST,),
        predicate=JsonNumberAtMost("performance.p95_latency_ms", 500, " ms"),
        remediation="Right-size the target instance or optimise the slow query, then re-test.",
    ),
    VerificationRule(
        key="backup.last_backup_age_hours",
        verification_type=VerificationType.BACKUP_VERIFICATION,
        title="A backup completed within 24 hours",
        description="The backup report must show a backup no older than 24 hours.",
        severity=Severity.HIGH,
        evidence_categories=(EvidenceCategory.BACKUP_AND_RECOVERY,),
        predicate=JsonNumberAtMost("backup.last_backup_age_hours", 24, " h"),
        remediation="Run a manual backup now and confirm the schedule is enabled.",
    ),
    VerificationRule(
        key="recovery.restore_tested",
        verification_type=VerificationType.RECOVERY_VERIFICATION,
        title="A restore has actually been tested",
        description="Recovery evidence must state that a restore was performed, not planned.",
        severity=Severity.CRITICAL,
        evidence_categories=(
            EvidenceCategory.BACKUP_AND_RECOVERY,
            EvidenceCategory.VALIDATION_REPORT,
        ),
        predicate=JsonEquals("recovery.restore_tested", True),
        remediation="Restore the latest snapshot into a scratch environment and record the result.",
    ),
)

# Keyed by `rule_key`. Lookup failures are a 422, never a silent skip.
RULES: Final[dict[str, VerificationRule]] = {rule.key: rule for rule in DEFAULT_RULES}


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class RuleOutcome:
    """Everything the service needs to persist one execution."""

    status: VerificationStatus
    expected_result: str
    actual_result: str
    reason: str
    detail: str
    details: dict[str, Any] = field(default_factory=dict)


def evaluate_document(rule: VerificationRule, content: bytes, filename: str) -> RuleOutcome:
    """Apply `rule` to one evidence file. Pure: no database, no clock, no I/O."""
    expected = rule.predicate.expected_text()
    base = {"rule_key": rule.key, "evidence_file": filename}

    try:
        kind, document = parse_document(content, filename)
    except DocumentError as exc:
        # The proof exists but the engine cannot read a value out of it. Not a failure
        # of the migration - a gap in the evidence.
        return RuleOutcome(
            status=VerificationStatus.NEEDS_REVIEW,
            expected_result=expected,
            actual_result=exc.message,
            reason=exc.code,
            detail=exc.message,
            details={**base, "reason": exc.code},
        )

    if kind != rule.predicate.applies_to():
        message = (
            f"This rule needs a {rule.predicate.applies_to().upper()} document; "
            f"'{filename}' is {kind}."
        )
        return RuleOutcome(
            status=VerificationStatus.NEEDS_REVIEW,
            expected_result=expected,
            actual_result=message,
            reason="wrong_document_kind",
            detail=message,
            details={**base, "document_kind": kind, "reason": "wrong_document_kind"},
        )

    check = rule.predicate.evaluate(document)

    if check.matched is None:
        status = VerificationStatus.NEEDS_REVIEW
    elif check.matched:
        status = VerificationStatus.PASSED
    else:
        status = VerificationStatus.FAILED

    return RuleOutcome(
        status=status,
        expected_result=expected,
        actual_result=check.actual,
        reason=check.reason,
        detail=check.detail,
        details={
            **base,
            "document_kind": kind,
            "reason": check.reason,
            "actual": check.actual,
            # The sentence a human reads in the UI. `actual_result` stays the raw
            # observed value so two runs can be compared without parsing prose.
            "explanation": check.detail,
        },
    )


def missing_evidence_outcome(rule: VerificationRule) -> RuleOutcome:
    """No usable evidence at all -> BLOCKED, with the remediation text attached.

    BLOCKED is not a failure verdict: nothing was compared. It still blocks READY,
    because "we have no proof" is exactly what this product exists to surface.

    KANNADA: ಪುರಾವೆ ಇಲ್ಲ => BLOCKED. ಇದು FAILED ಅಲ್ಲ (ಏನೂ ಹೋಲಿಸಲಿಲ್ಲ), ಆದರೆ READY
    ಆಗುವುದನ್ನು ತಡೆಯುತ್ತದೆ - ಏಕೆಂದರೆ "ನಮ್ಮ ಬಳಿ ಸಾಕ್ಷ್ಯ ಇಲ್ಲ" ಎಂಬುದೇ ನಿಜವಾದ ಅಪಾಯ.
    """
    return RuleOutcome(
        status=VerificationStatus.BLOCKED,
        expected_result=rule.predicate.expected_text(),
        actual_result="No evidence of the required category was found for this project.",
        reason="evidence_missing",
        detail=rule.remediation,
        details={
            "rule_key": rule.key,
            "reason": "evidence_missing",
            "explanation": rule.remediation,
        },
    )


def required_evidence_categories(rule: VerificationRule) -> tuple[EvidenceCategory, ...]:
    """Categories any of which can carry the proof for this rule."""
    return rule.evidence_categories


def rules_for_type(verification_type: VerificationType) -> list[VerificationRule]:
    """All rules of one type, in declaration order (the create endpoint offers them)."""
    return [rule for rule in DEFAULT_RULES if rule.verification_type is verification_type]
