"""Explainable, rules-based migration risk engine.

Ten fixed rules, each producing a finding with a code, a severity, a sentence of
explanation, a remediation and the evidence it looked at. Scoring is additive:
low 3, medium 8, high 20, critical 40, capped at 100. See docs/RISK_ENGINE.md.
"""

from __future__ import annotations

from app.core.migration_enums import (
    BACKUP_REQUIRED_TYPES,
    SEVERITY_WEIGHT,
    UNSUPPORTED_OS_MARKERS,
    BackupStatus,
    ResourceSide,
    ResourceType,
    RiskSeverity,
)
from app.migration import graph
from app.migration.backups import latest_backup

RULES_CHECKED: tuple[tuple[str, str], ...] = (
    ("missing_backup", "Missing backup"),
    ("configuration_mismatch", "Configuration mismatch"),
    ("unsupported_os", "Unsupported operating system"),
    ("missing_application_dependency", "Missing application dependencies"),
    ("incomplete_migration_evidence", "Incomplete migration evidence"),
    ("storage_capacity_mismatch", "Storage capacity mismatch"),
    ("security_configuration_issue", "Security configuration issue"),
    ("network_connectivity_issue", "Network connectivity issue"),
    ("incomplete_rollback_plan", "Incomplete rollback plan"),
    ("unverified_data_integrity", "Unverified data integrity"),
)

_DATA_STORE_TYPES = {
    ResourceType.DATABASE.value,
    ResourceType.STORAGE.value,
}


def _value(item: object) -> str:
    return item.value if hasattr(item, "value") else str(item)


def _finding(
    code: str,
    title: str,
    severity: str,
    explanation: str,
    remediation: str,
    evidence: dict | None = None,
) -> dict:
    return {
        "code": code,
        "title": title,
        "severity": severity,
        "weight": SEVERITY_WEIGHT[severity],
        "explanation": explanation,
        "remediation": remediation,
        "evidence": evidence or {},
    }


def _os_supported(os_name: str | None) -> bool:
    if not os_name:
        return True
    lowered = os_name.lower()
    return not any(marker in lowered for marker in UNSUPPORTED_OS_MARKERS)


def _pairs(resources: list) -> list[tuple[object, object]]:
    sources = {
        resource.name: resource
        for resource in resources
        if _value(resource.side) == ResourceSide.SOURCE.value
    }
    targets = {
        resource.name: resource
        for resource in resources
        if _value(resource.side) == ResourceSide.TARGET.value
    }
    return [(sources[name], targets[name]) for name in sorted(sources) if name in targets]


def evaluate(
    resources: list,
    dependencies: list,
    backups: list,
    evidence_count: int,
    rollback: dict | None,
) -> dict:
    """Return findings, score, severity and the rule list. Pure: no database access."""
    findings: list[dict] = []

    src_prod = [
        resource
        for resource in resources
        if _value(resource.side) == ResourceSide.SOURCE.value
        and _value(resource.environment) == "production"
    ]
    tgt_prod = [
        resource
        for resource in resources
        if _value(resource.side) == ResourceSide.TARGET.value
        and _value(resource.environment) == "production"
    ]
    pairs = _pairs(resources)

    # 1. Missing backup
    missing_backup = [
        resource.name
        for resource in src_prod
        if _value(resource.resource_type) in BACKUP_REQUIRED_TYPES
        and not any(
            backup.resource_id == resource.id and _value(backup.status) == BackupStatus.VALID.value
            for backup in backups
        )
    ]
    if missing_backup:
        findings.append(
            _finding(
                "missing_backup",
                "Missing backup",
                RiskSeverity.HIGH.value,
                f"{len(missing_backup)} production source resource(s) have no valid backup on record.",
                "Take and verify a backup (status valid, SHA-256 checksum, restore tested) for each resource.",
                {"resources": missing_backup[:25], "count": len(missing_backup)},
            )
        )

    # 2. Configuration mismatch between paired source and target resources
    mismatches: list[str] = []
    for source, target in pairs:
        if source.os_name and target.os_name and source.os_name != target.os_name:
            mismatches.append(f"{source.name}: OS {source.os_name} -> {target.os_name}")
        if (
            source.cpu_cores is not None
            and target.cpu_cores is not None
            and source.cpu_cores != target.cpu_cores
        ):
            mismatches.append(f"{source.name}: CPU {source.cpu_cores} -> {target.cpu_cores}")
        if (
            source.ram_gb is not None
            and target.ram_gb is not None
            and source.ram_gb != target.ram_gb
        ):
            mismatches.append(f"{source.name}: RAM {source.ram_gb} -> {target.ram_gb}")
    if mismatches:
        findings.append(
            _finding(
                "configuration_mismatch",
                "Configuration mismatch",
                RiskSeverity.MEDIUM.value,
                f"{len(mismatches)} specification difference(s) between source and target resources.",
                "Confirm each difference is intended, or correct the target build so it matches the source.",
                {"differences": mismatches[:25], "count": len(mismatches)},
            )
        )

    # 3. Unsupported operating system
    unsupported = [
        f"{resource.name} ({resource.os_name})"
        for resource in src_prod + tgt_prod
        if resource.os_name and not _os_supported(resource.os_name)
    ]
    if unsupported:
        findings.append(
            _finding(
                "unsupported_os",
                "Unsupported operating system",
                RiskSeverity.HIGH.value,
                f"{len(unsupported)} production resource(s) run an operating system that is out of support.",
                "Upgrade the OS to a supported release, or document an approved exception with compensating controls.",
                {"resources": unsupported[:25], "count": len(unsupported)},
            )
        )

    # 4. Missing application dependency
    missing_dependencies = graph.missing_dependencies(resources, dependencies)
    if missing_dependencies:
        findings.append(
            _finding(
                "missing_application_dependency",
                "Missing application dependencies",
                RiskSeverity.HIGH.value,
                f"{len(missing_dependencies)} application resource(s) have no dependency path to a database or storage resource.",
                "Record the missing dependency edges (application -> database / storage) and re-run the dependency graph.",
                {"applications": missing_dependencies[:25], "count": len(missing_dependencies)},
            )
        )

    # 5. Incomplete migration evidence
    if evidence_count == 0:
        findings.append(
            _finding(
                "incomplete_migration_evidence",
                "Incomplete migration evidence",
                RiskSeverity.HIGH.value,
                "No migration evidence has been uploaded to this project.",
                "Upload the discovery, configuration and test evidence that supports this migration.",
                {"evidence_count": 0},
            )
        )
    elif evidence_count < 3:
        findings.append(
            _finding(
                "incomplete_migration_evidence",
                "Incomplete migration evidence",
                RiskSeverity.MEDIUM.value,
                f"Only {evidence_count} evidence item(s) are attached; at least three are expected.",
                "Upload the remaining evidence categories before the cutover review.",
                {"evidence_count": evidence_count},
            )
        )

    # 6. Storage capacity mismatch
    storage_short: list[str] = []
    storage_unknown: list[str] = []
    for source, target in pairs:
        if _value(source.resource_type) not in BACKUP_REQUIRED_TYPES:
            continue
        if source.storage_gb is None:
            continue
        if target.storage_gb is None:
            storage_unknown.append(source.name)
        elif target.storage_gb < source.storage_gb:
            storage_short.append(f"{source.name}: {source.storage_gb} GB -> {target.storage_gb} GB")
    if storage_short:
        findings.append(
            _finding(
                "storage_capacity_mismatch",
                "Storage capacity mismatch",
                RiskSeverity.HIGH.value,
                f"{len(storage_short)} resource(s) have less storage on the target than on the source.",
                "Resize the target volume so it is at least the source size before cutover.",
                {"resources": storage_short[:25], "count": len(storage_short)},
            )
        )
    elif storage_unknown:
        findings.append(
            _finding(
                "storage_capacity_mismatch",
                "Storage capacity mismatch",
                RiskSeverity.MEDIUM.value,
                f"{len(storage_unknown)} resource(s) have no target storage size recorded, so capacity cannot be confirmed.",
                "Record target storage sizes for the listed resources.",
                {"resources": storage_unknown[:25], "count": len(storage_unknown)},
            )
        )

    # 7. Security configuration
    unencrypted = [
        resource.name
        for resource in src_prod + tgt_prod
        if resource.encryption_at_rest is False
    ]
    encryption_unknown = [
        resource.name
        for resource in tgt_prod
        if resource.encryption_at_rest is None
    ]
    if unencrypted:
        findings.append(
            _finding(
                "security_configuration_issue",
                "Security configuration issue",
                RiskSeverity.HIGH.value,
                f"{len(unencrypted)} production resource(s) are not encrypted at rest.",
                "Enable encryption at rest (KMS/EBS/RDS encryption) and record the control on the resource.",
                {"resources": unencrypted[:25], "count": len(unencrypted)},
            )
        )
    elif encryption_unknown:
        findings.append(
            _finding(
                "security_configuration_issue",
                "Security configuration issue",
                RiskSeverity.MEDIUM.value,
                f"Encryption at rest is not verified for {len(encryption_unknown)} target production resource(s).",
                "Verify and record encryption_at_rest=true for the target resources.",
                {"resources": encryption_unknown[:25], "count": len(encryption_unknown)},
            )
        )

    # 8. Network connectivity (target side)
    unreachable = [resource.name for resource in tgt_prod if resource.network_verified is False]
    unverified_network = [
        resource.name for resource in tgt_prod if resource.network_verified is None
    ]
    if unreachable:
        findings.append(
            _finding(
                "network_connectivity_issue",
                "Network connectivity issue",
                RiskSeverity.HIGH.value,
                f"Network connectivity has failed for {len(unreachable)} target production resource(s).",
                "Validate firewall, security group and routing rules for the listed targets, then re-test connectivity.",
                {"resources": unreachable[:25], "count": len(unreachable)},
            )
        )
    elif unverified_network:
        findings.append(
            _finding(
                "network_connectivity_issue",
                "Network connectivity issue",
                RiskSeverity.MEDIUM.value,
                f"Network connectivity is not verified for {len(unverified_network)} target production resource(s).",
                "Run the connectivity checks and record network_verified=true for the targets.",
                {"resources": unverified_network[:25], "count": len(unverified_network)},
            )
        )

    # 9. Rollback plan
    if rollback is None:
        findings.append(
            _finding(
                "incomplete_rollback_plan",
                "Incomplete rollback plan",
                RiskSeverity.HIGH.value,
                "No rollback readiness assessment has been recorded for this project.",
                "Complete the rollback readiness checklist (plan, previous config, backup, procedure, dependencies, recovery test).",
                {"rollback_recorded": False},
            )
        )
    elif _value(rollback.get("status")) != "ready":
        findings.append(
            _finding(
                "incomplete_rollback_plan",
                "Incomplete rollback plan",
                RiskSeverity.HIGH.value,
                "The latest rollback assessment is not ready: "
                + ", ".join(rollback.get("missing", []))
                + ".",
                "Close the missing rollback items and re-assess before scheduling the cutover.",
                {"rollback_recorded": True, "missing": rollback.get("missing", [])},
            )
        )

    # 10. Unverified data integrity
    untested: list[str] = []
    for resource in src_prod:
        if _value(resource.resource_type) not in BACKUP_REQUIRED_TYPES:
            continue
        latest = latest_backup(resource.id, backups)
        if latest is None:
            continue
        if _value(latest.status) != BackupStatus.VALID.value:
            continue
        if not latest.restore_tested or latest.verified_at is None or not latest.checksum_sha256:
            untested.append(resource.name)
    if untested:
        findings.append(
            _finding(
                "unverified_data_integrity",
                "Unverified data integrity",
                RiskSeverity.HIGH.value,
                f"{len(untested)} resource(s) have a backup that is not both checksum-verified and restore-tested.",
                "Run the backup verification and a restore test, then record verified_at and restore_tested.",
                {"resources": untested[:25], "count": len(untested)},
            )
        )

    score = min(100, sum(item["weight"] for item in findings))
    severities = {item["severity"] for item in findings}
    # Overall severity is never lower than the worst single finding.
    if RiskSeverity.CRITICAL.value in severities:
        severity = RiskSeverity.CRITICAL.value
    elif RiskSeverity.HIGH.value in severities or score >= 40:
        severity = RiskSeverity.HIGH.value
    elif RiskSeverity.MEDIUM.value in severities or score >= 12:
        severity = RiskSeverity.MEDIUM.value
    else:
        severity = RiskSeverity.LOW.value

    counts = {level.value: 0 for level in RiskSeverity}
    for item in findings:
        counts[item["severity"]] += 1

    return {
        "score": score,
        "severity": severity,
        "findings": findings,
        "finding_count": len(findings),
        "counts": counts,
        "rules_checked": [{"code": code, "title": title} for code, title in RULES_CHECKED],
        "explanation": (
            "Score is the capped sum of finding weights (low 3, medium 8, high 20, critical 40). "
            "Severity is critical if any finding is critical, high at 40+, medium at 12+, else low."
        ),
    }


def resource_role_types() -> set[str]:
    """Data-store types used by the missing-dependency rule (kept for callers that filter)."""
    return set(_DATA_STORE_TYPES)
