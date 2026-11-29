"""Configuration drift engine: recursive comparison and documented severity rules.

WHAT DRIFT MEANS HERE
---------------------
Two JSON documents describe the same thing. One says what we *required* (expected);
one says what the platform *reports* (actual). Drift is every place they disagree.
Nothing about "who is right" is decided: the engine reports the difference, and a human
acknowledges, fixes or accepts it.

WHY RECURSION AND NOT A TEXT DIFF
---------------------------------
A text diff of two formatted JSON files reports whitespace and key order. Recursion
over parsed values reports *meaning*: `storage.encryption_enabled` went from true to
false, at that path, with those two values. That path is what a remediation ticket
needs, and what a report can quote a month later.

KANNADA: ಎರಡು JSON - ಒಂದು "ಬೇಕಾದದ್ದು" (expected), ಒಂದು "ಇರುವುದು" (actual). ಎರಡೂ
ಬೇರೆಯಾಗಿರುವ ಪ್ರತಿ ಜಾಗವೂ drift. ನಾವು ಯಾರು ಸರಿ ಎಂದು ತೀರ್ಮಾನಿಸುವುದಿಲ್ಲ - ವ್ಯತ್ಯಾಸವನ್ನು
ಮಾತ್ರ ತೋರಿಸುತ್ತೇವೆ. ಪಠ್ಯ diff ಅಲ್ಲ, ಒಳಗೆ ಒಳಗೆ ಹೋಗಿ (recursive) ಹೋಲಿಸುತ್ತೇವೆ.

WALKING RULES (documented, so a result is reproducible)
-----------------------------------------------------
* dict vs dict        -> recurse over the union of keys
* key only in expected-> REMOVED       (the platform no longer has what we asked for)
* key only in actual  -> ADDED         (the platform has something we never asked for)
* list of named dicts -> matched by "name": MISSING_RESOURCE / UNEXPECTED_RESOURCE
* list of scalars     -> index-wise; a missing index is REMOVED / ADDED
* both present, differ (or type changed) -> MODIFIED
* a *top-level* object present on one side only -> MISSING_RESOURCE / UNEXPECTED_RESOURCE
  (a whole resource is gone, e.g. no "database" block at all)

SEVERITY IS A TABLE, NOT A FEELING
----------------------------------
`SEVERITY_RULES` below is ordered and first-match-wins. Each rule names itself
("SEC-1"), and that name is stored on the record, so "why is this CRITICAL?" is a
lookup rather than an opinion. The list is project policy - changing it changes future
records, never existing ones.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final

from app.core.assessment_enums import DriftType, Severity


# ---------------------------------------------------------------------------
# Result
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Drift:
    """One difference, ready to be persisted."""

    drift_type: DriftType
    resource_name: str
    configuration_path: str
    expected_value: str | None
    actual_value: str | None
    severity: Severity
    severity_reason: str


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------
def render_value(value: Any) -> str | None:
    """A short, exact text form. `None` means "not present on this side"."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return value if len(value) <= 200 else value[:197] + "..."
    if isinstance(value, list):
        return f"list[{len(value)}]"
    if isinstance(value, dict):
        return "object{" + ", ".join(sorted(value)[:6]) + "}"
    return str(value)


def _is_disabling(value: Any) -> bool:
    """True for the values that turn a protection OFF.

    Used by the security rule: `encryption: false` and `encryption: "disabled"` are the
    same finding to a reviewer, so both are treated as disabling.
    """
    if isinstance(value, bool):
        return value is False
    if isinstance(value, (int, float)):
        return value == 0
    if isinstance(value, str):
        return value.strip().lower() in {"false", "disabled", "off", "none", "null", "0"}
    return value is None


def _is_enabling(value: Any) -> bool:
    """The mirror of `_is_disabling`: true/on/yes/1 mean the exposure is switched on."""
    if isinstance(value, bool):
        return value is True
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"true", "enabled", "on", "yes", "1", "0.0.0.0/0"}
    return False


# ---------------------------------------------------------------------------
# Severity rules
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class SeverityRule:
    """One row of the severity table."""

    code: str
    reason: str
    keywords: tuple[str, ...] = ()
    applies_to: frozenset[DriftType] = frozenset()
    disabling_only: bool = False
    enabled_only: bool = False
    severity: Severity = Severity.MEDIUM


SECURITY_KEYWORDS: Final[tuple[str, ...]] = (
    "encryption",
    "tls",
    "public",
    "password",
    "secret",
    "kms",
    "acl",
    "iam",
    "policy",
    "auth",
)

# Paths where TRUE is the dangerous value (the opposite direction to SEC-1).
EXPOSURE_KEYWORDS: Final[tuple[str, ...]] = (
    "public_ingress",
    "public_access",
    "publicly_accessible",
    "open_world",
    "allow_all",
)

CAPACITY_KEYWORDS: Final[tuple[str, ...]] = (
    "instance_type",
    "instance_class",
    "disk",
    "size",
    "capacity",
    "iops",
    "throughput",
    "replica",
)

# FIRST MATCH WINS. Keep the most dangerous rules at the top.
SEVERITY_RULES: Final[tuple[SeverityRule, ...]] = (
    SeverityRule(
        code="SEC-0",
        reason="A public-exposure control is switched on (world-reachable).",
        keywords=EXPOSURE_KEYWORDS,
        applies_to=frozenset({DriftType.MODIFIED, DriftType.ADDED}),
        enabled_only=True,
        severity=Severity.CRITICAL,
    ),
    SeverityRule(
        code="SEC-1",
        reason="A security control is removed or switched off.",
        keywords=SECURITY_KEYWORDS,
        applies_to=frozenset({DriftType.MODIFIED, DriftType.REMOVED}),
        disabling_only=True,
        severity=Severity.CRITICAL,
    ),
    SeverityRule(
        code="SEC-2",
        reason="A security-related setting differs but is not switched off.",
        keywords=SECURITY_KEYWORDS,
        severity=Severity.HIGH,
    ),
    SeverityRule(
        code="RES-1",
        reason="An expected resource is missing from the actual configuration.",
        applies_to=frozenset({DriftType.MISSING_RESOURCE}),
        severity=Severity.HIGH,
    ),
    SeverityRule(
        code="RES-2",
        reason="An unexpected resource exists that was never specified.",
        applies_to=frozenset({DriftType.UNEXPECTED_RESOURCE}),
        severity=Severity.MEDIUM,
    ),
    SeverityRule(
        code="CAP-1",
        reason="A capacity-related value changed (instance size, disk, replica).",
        keywords=CAPACITY_KEYWORDS,
        applies_to=frozenset({DriftType.MODIFIED}),
        severity=Severity.HIGH,
    ),
    SeverityRule(
        code="CFG-1",
        reason="A configuration property was removed.",
        applies_to=frozenset({DriftType.REMOVED}),
        severity=Severity.MEDIUM,
    ),
    SeverityRule(
        code="CFG-2",
        reason="A configuration value differs from the requirement.",
        applies_to=frozenset({DriftType.MODIFIED}),
        severity=Severity.MEDIUM,
    ),
    SeverityRule(
        code="CFG-3",
        reason="An undeclared property was added; harmless unless policy says otherwise.",
        applies_to=frozenset({DriftType.ADDED}),
        severity=Severity.LOW,
    ),
)

DEFAULT_RULE: Final[SeverityRule] = SeverityRule(
    code="CFG-0", reason="Unclassified difference.", severity=Severity.MEDIUM
)


def classify(path: str, drift_type: DriftType, actual: Any) -> SeverityRule:
    """Return the first rule that matches. Pure, so it is trivially testable."""
    lowered = path.lower()
    for rule in SEVERITY_RULES:
        if rule.applies_to and drift_type not in rule.applies_to:
            continue
        if rule.keywords and not any(word in lowered for word in rule.keywords):
            continue
        if rule.disabling_only and not _is_disabling(actual):
            continue
        if rule.enabled_only and not _is_enabling(actual):
            continue
        return rule
    return DEFAULT_RULE


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------
def _resource_label(path: str) -> str:
    """The first path segment: the resource a difference belongs to."""
    return path.split(".", 1)[0].split("[", 1)[0] or "root"


def compare_configurations(expected: dict[str, Any], actual: dict[str, Any]) -> list[Drift]:
    """Compare two parsed JSON objects and return every difference, in document order."""
    found: list[Drift] = []
    _walk(expected, actual, path="", found=found, top_level=True)
    return found


def _record(
    found: list[Drift],
    *,
    drift_type: DriftType,
    path: str,
    expected: Any,
    actual: Any,
) -> None:
    rule = classify(path, drift_type, actual)
    found.append(
        Drift(
            drift_type=drift_type,
            resource_name=_resource_label(path),
            configuration_path=path or "root",
            expected_value=render_value(expected),
            actual_value=render_value(actual),
            severity=rule.severity,
            severity_reason=f"{rule.code}: {rule.reason}",
        )
    )


def _walk(
    expected: Any,
    actual: Any,
    *,
    path: str,
    found: list[Drift],
    top_level: bool = False,
) -> None:
    if isinstance(expected, dict) and isinstance(actual, dict):
        for key in sorted(set(expected) | set(actual)):
            child_path = f"{path}.{key}" if path else key
            in_expected = key in expected
            in_actual = key in actual

            if in_expected and not in_actual:
                # A whole top-level block vanishing is a missing resource; a nested key
                # vanishing is a removed property. Different severity, different story.
                kind = DriftType.MISSING_RESOURCE if top_level else DriftType.REMOVED
                _record(found, drift_type=kind, path=child_path, expected=expected[key], actual=None)
                continue

            if in_actual and not in_expected:
                kind = DriftType.UNEXPECTED_RESOURCE if top_level else DriftType.ADDED
                _record(found, drift_type=kind, path=child_path, expected=None, actual=actual[key])
                continue

            _walk(expected[key], actual[key], path=child_path, found=found)
        return

    if isinstance(expected, list) and isinstance(actual, list):
        _walk_lists(expected, actual, path=path, found=found)
        return

    if expected == actual and type(expected) is type(actual):
        return

    _record(found, drift_type=DriftType.MODIFIED, path=path, expected=expected, actual=actual)


def _walk_lists(expected: list[Any], actual: list[Any], *, path: str, found: list[Drift]) -> None:
    """Match named items by name; otherwise compare by position."""
    both_named = all(
        isinstance(item, dict) and "name" in item for item in [*expected, *actual]
    ) and bool(expected or actual)

    if both_named:
        expected_by_name = {str(item["name"]): item for item in expected}
        actual_by_name = {str(item["name"]): item for item in actual}

        for name in sorted(set(expected_by_name) | set(actual_by_name)):
            child_path = f"{path}.{name}"
            if name in expected_by_name and name not in actual_by_name:
                _record(
                    found,
                    drift_type=DriftType.MISSING_RESOURCE,
                    path=child_path,
                    expected=expected_by_name[name],
                    actual=None,
                )
            elif name in actual_by_name and name not in expected_by_name:
                _record(
                    found,
                    drift_type=DriftType.UNEXPECTED_RESOURCE,
                    path=child_path,
                    expected=None,
                    actual=actual_by_name[name],
                )
            else:
                _walk(
                    expected_by_name[name],
                    actual_by_name[name],
                    path=child_path,
                    found=found,
                )
        return

    for index in range(max(len(expected), len(actual))):
        child_path = f"{path}[{index}]"
        if index >= len(actual):
            _record(
                found,
                drift_type=DriftType.REMOVED,
                path=child_path,
                expected=expected[index],
                actual=None,
            )
        elif index >= len(expected):
            _record(
                found,
                drift_type=DriftType.ADDED,
                path=child_path,
                expected=None,
                actual=actual[index],
            )
        else:
            _walk(expected[index], actual[index], path=child_path, found=found)


# ---------------------------------------------------------------------------
# Summary helper (pure)
# ---------------------------------------------------------------------------
def count_by_severity(drifts: list[Drift]) -> dict[Severity, int]:
    counts = {severity: 0 for severity in Severity}
    for drift in drifts:
        counts[drift.severity] += 1
    return counts
