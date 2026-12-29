"""Pre-cutover and post-cutover validation.

Every check returns one of four statuses: passed, warning, failed, unverified. A check
whose input data is missing is ``unverified`` - it is never promoted to ``passed``.
"""

from __future__ import annotations

from app.core.migration_enums import (
    BACKUP_REQUIRED_TYPES,
    Decision,
    PostCutoverOutcome,
    ResourceSide,
    ResourceType,
    RiskSeverity,
)
from app.core.migration_enums import CheckStatus as CS
from app.migration import graph
from app.migration.backups import latest_backup
from app.migration.rollback import ROLLBACK_ITEMS


def _value(item: object) -> str:
    return item.value if hasattr(item, "value") else str(item)


def _check(code: str, title: str, status: str, detail: str, evidence: dict | None = None) -> dict:
    return {
        "code": code,
        "title": title,
        "status": status,
        "detail": detail,
        "evidence": evidence or {},
    }


def _counts(checks: list[dict]) -> dict:
    return {status.value: sum(1 for c in checks if c["status"] == status.value) for status in CS}


def _paired(resources: list) -> list[tuple[object, object]]:
    sources = {r.name: r for r in resources if _value(r.side) == ResourceSide.SOURCE.value}
    targets = {r.name: r for r in resources if _value(r.side) == ResourceSide.TARGET.value}
    return [(sources[name], targets[name]) for name in sorted(sources) if name in targets]


def _split(resources: list) -> tuple[list, list, list]:
    src_prod = [
        r
        for r in resources
        if _value(r.side) == ResourceSide.SOURCE.value and _value(r.environment) == "production"
    ]
    tgt_prod = [
        r
        for r in resources
        if _value(r.side) == ResourceSide.TARGET.value and _value(r.environment) == "production"
    ]
    tgt_all = [r for r in resources if _value(r.side) == ResourceSide.TARGET.value]
    return src_prod, tgt_prod, tgt_all


def _health_check(code: str, title: str, resources: list) -> dict:
    if not resources:
        return _check(code, title, CS.UNVERIFIED.value, "No target resources of this kind are registered.")
    down = [r.name for r in resources if r.health_status == "down"]
    degraded = [r.name for r in resources if r.health_status == "degraded"]
    unknown = [r.name for r in resources if r.health_status is None]
    if down:
        return _check(
            code,
            title,
            CS.FAILED.value,
            f"{len(down)} resource(s) report health_status=down.",
            {"resources": down[:25]},
        )
    if unknown:
        return _check(
            code,
            title,
            CS.UNVERIFIED.value,
            f"Health is not recorded for {len(unknown)} resource(s).",
            {"resources": unknown[:25]},
        )
    if degraded:
        return _check(
            code,
            title,
            CS.WARNING.value,
            f"{len(degraded)} resource(s) report health_status=degraded.",
            {"resources": degraded[:25]},
        )
    return _check(code, title, CS.PASSED.value, "All listed resources report healthy.")


# --------------------------------------------------------------------------- pre-cutover
def evaluate_pre_cutover(
    resources: list,
    dependencies: list,
    backups: list,
    evidence_count: int,
    rollback: dict | None,
    risk: dict | None = None,
) -> dict:
    checks: list[dict] = []
    src_prod, tgt_prod, tgt_all = _split(resources)
    pairs = _paired(resources)
    tgt_names = {r.name for r in tgt_all}

    # 1. Source inventory completeness
    if not src_prod:
        checks.append(
            _check(
                "source_inventory_completeness",
                "Source inventory completeness",
                CS.FAILED.value,
                "No production source resources are registered.",
            )
        )
    else:
        incomplete: list[str] = []
        for resource in src_prod:
            if _value(resource.resource_type) not in BACKUP_REQUIRED_TYPES:
                continue
            resource_type = _value(resource.resource_type)
            missing_fields = []
            # A storage resource has a size but no CPU or RAM of its own; everything else
            # must declare compute, memory and storage.
            if resource_type != ResourceType.STORAGE.value:
                if resource.cpu_cores is None:
                    missing_fields.append("cpu_cores")
                if resource.ram_gb is None:
                    missing_fields.append("ram_gb")
            if resource.storage_gb is None:
                missing_fields.append("storage_gb")
            if resource_type in {ResourceType.SERVER.value, ResourceType.VM.value} and not resource.os_name:
                missing_fields.append("os_name")
            if missing_fields:
                incomplete.append(f"{resource.name} ({', '.join(missing_fields)})")
        if incomplete:
            checks.append(
                _check(
                    "source_inventory_completeness",
                    "Source inventory completeness",
                    CS.FAILED.value,
                    f"{len(incomplete)} source resource(s) are missing specification fields.",
                    {"resources": incomplete[:25]},
                )
            )
        else:
            checks.append(
                _check(
                    "source_inventory_completeness",
                    "Source inventory completeness",
                    CS.PASSED.value,
                    f"All {len(src_prod)} production source resources have complete specifications.",
                )
            )

    # 2. Target infrastructure readiness
    required_source = [
        r for r in src_prod if _value(r.resource_type) in BACKUP_REQUIRED_TYPES
    ]
    if not tgt_all:
        checks.append(
            _check(
                "target_infrastructure_readiness",
                "Target infrastructure readiness",
                CS.FAILED.value,
                "No target-side infrastructure is registered.",
            )
        )
    else:
        missing_tgt = sorted({r.name for r in required_source} - tgt_names)
        if missing_tgt:
            checks.append(
                _check(
                    "target_infrastructure_readiness",
                    "Target infrastructure readiness",
                    CS.FAILED.value,
                    f"{len(missing_tgt)} source resource(s) have no target counterpart.",
                    {"missing": missing_tgt[:25]},
                )
            )
        else:
            checks.append(
                _check(
                    "target_infrastructure_readiness",
                    "Target infrastructure readiness",
                    CS.PASSED.value,
                    "Every production source resource has a target counterpart.",
                )
            )

    # 3. CPU and RAM capacity
    if not pairs:
        checks.append(
            _check(
                "cpu_ram_capacity",
                "CPU and RAM capacity",
                CS.FAILED.value,
                "No source/target resource pairs exist, so capacity cannot be compared.",
            )
        )
    else:
        short: list[str] = []
        unknown: list[str] = []
        for source, target in pairs:
            if source.cpu_cores is None or source.ram_gb is None:
                continue
            if target.cpu_cores is None or target.ram_gb is None:
                unknown.append(source.name)
                continue
            if target.cpu_cores < source.cpu_cores or target.ram_gb < source.ram_gb:
                short.append(
                    f"{source.name}: {source.cpu_cores}c/{source.ram_gb}G -> "
                    f"{target.cpu_cores}c/{target.ram_gb}G"
                )
        if short:
            checks.append(
                _check(
                    "cpu_ram_capacity",
                    "CPU and RAM capacity",
                    CS.FAILED.value,
                    f"{len(short)} target resource(s) are smaller than their source.",
                    {"resources": short[:25]},
                )
            )
        elif unknown:
            checks.append(
                _check(
                    "cpu_ram_capacity",
                    "CPU and RAM capacity",
                    CS.UNVERIFIED.value,
                    f"CPU/RAM is not recorded for {len(unknown)} target resource(s).",
                    {"resources": unknown[:25]},
                )
            )
        else:
            checks.append(
                _check(
                    "cpu_ram_capacity",
                    "CPU and RAM capacity",
                    CS.PASSED.value,
                    f"All {len(pairs)} paired targets meet or exceed source CPU and RAM.",
                )
            )

    # 4. Storage capacity
    storage_pairs = [p for p in pairs if p[0].storage_gb is not None]
    if not storage_pairs:
        checks.append(
            _check(
                "storage_capacity",
                "Storage capacity",
                CS.UNVERIFIED.value,
                "No paired resource records a storage size, so capacity cannot be confirmed.",
            )
        )
    else:
        storage_short = [
            f"{s.name}: {s.storage_gb} GB -> {t.storage_gb} GB"
            for s, t in storage_pairs
            if t.storage_gb is not None and t.storage_gb < s.storage_gb
        ]
        storage_unknown = [s.name for s, t in storage_pairs if t.storage_gb is None]
        if storage_short:
            checks.append(
                _check(
                    "storage_capacity",
                    "Storage capacity",
                    CS.FAILED.value,
                    f"{len(storage_short)} target resource(s) have less storage than the source.",
                    {"resources": storage_short[:25]},
                )
            )
        elif storage_unknown:
            checks.append(
                _check(
                    "storage_capacity",
                    "Storage capacity",
                    CS.UNVERIFIED.value,
                    f"Target storage size is not recorded for {len(storage_unknown)} resource(s).",
                    {"resources": storage_unknown[:25]},
                )
            )
        else:
            checks.append(
                _check(
                    "storage_capacity",
                    "Storage capacity",
                    CS.PASSED.value,
                    f"All {len(storage_pairs)} paired targets have at least the source storage.",
                )
            )

    # 5. Network connectivity
    if not tgt_prod:
        checks.append(
            _check(
                "network_connectivity",
                "Network connectivity",
                CS.FAILED.value,
                "No target production resources are registered.",
            )
        )
    else:
        unreachable = [r.name for r in tgt_prod if r.network_verified is False]
        unknown_net = [r.name for r in tgt_prod if r.network_verified is None]
        if unreachable:
            checks.append(
                _check(
                    "network_connectivity",
                    "Network connectivity",
                    CS.FAILED.value,
                    f"Connectivity failed for {len(unreachable)} target resource(s).",
                    {"resources": unreachable[:25]},
                )
            )
        elif unknown_net:
            checks.append(
                _check(
                    "network_connectivity",
                    "Network connectivity",
                    CS.UNVERIFIED.value,
                    f"Connectivity is not verified for {len(unknown_net)} target resource(s).",
                    {"resources": unknown_net[:25]},
                )
            )
        else:
            checks.append(
                _check(
                    "network_connectivity",
                    "Network connectivity",
                    CS.PASSED.value,
                    "All target production resources passed the connectivity check.",
                )
            )

    # 6. Application dependencies
    cycles = graph.find_cycles(resources, dependencies)
    missing_dependencies = graph.missing_dependencies(resources, dependencies)
    applications = [r for r in resources if _value(r.resource_type) == ResourceType.APPLICATION.value]
    if cycles:
        checks.append(
            _check(
                "application_dependencies",
                "Application dependencies",
                CS.FAILED.value,
                f"{len(cycles)} circular dependency chain(s) detected.",
                {"cycles": cycles[:5]},
            )
        )
    elif missing_dependencies:
        checks.append(
            _check(
                "application_dependencies",
                "Application dependencies",
                CS.FAILED.value,
                f"{len(missing_dependencies)} application(s) have no dependency path to a data store.",
                {"applications": [m["resource_name"] for m in missing_dependencies][:25]},
            )
        )
    elif not applications:
        checks.append(
            _check(
                "application_dependencies",
                "Application dependencies",
                CS.WARNING.value,
                "No application resources are registered, so dependencies cannot be reviewed.",
            )
        )
    else:
        checks.append(
            _check(
                "application_dependencies",
                "Application dependencies",
                CS.PASSED.value,
                "Dependency graph has no cycles and every application reaches a data store.",
            )
        )

    # 7. Backup availability
    backup_needed = [r for r in src_prod if _value(r.resource_type) in BACKUP_REQUIRED_TYPES]
    if not backup_needed:
        checks.append(
            _check(
                "backup_availability",
                "Backup availability",
                CS.FAILED.value,
                "No production resources requiring backup are registered.",
            )
        )
    else:
        no_valid: list[str] = []
        weak: list[str] = []
        for resource in backup_needed:
            latest = latest_backup(resource.id, backups)
            if latest is None or _value(latest.status) in {"failed", "missing"}:
                no_valid.append(resource.name)
                continue
            if (
                _value(latest.status) == "unverified"
                or latest.verified_at is None
                or not latest.checksum_sha256
                or not latest.restore_tested
            ):
                weak.append(resource.name)
        if no_valid:
            checks.append(
                _check(
                    "backup_availability",
                    "Backup availability",
                    CS.FAILED.value,
                    f"{len(no_valid)} resource(s) have no valid backup (missing or failed).",
                    {"resources": no_valid[:25]},
                )
            )
        elif weak:
            checks.append(
                _check(
                    "backup_availability",
                    "Backup availability",
                    CS.WARNING.value,
                    f"{len(weak)} resource(s) have a backup that is not checksum-verified and restore-tested.",
                    {"resources": weak[:25]},
                )
            )
        else:
            checks.append(
                _check(
                    "backup_availability",
                    "Backup availability",
                    CS.PASSED.value,
                    f"All {len(backup_needed)} resources have a verified, restore-tested backup.",
                )
            )

    # 8. Security configuration
    if not tgt_prod:
        checks.append(
            _check(
                "security_configuration",
                "Security configuration",
                CS.FAILED.value,
                "No target production resources are registered.",
            )
        )
    else:
        unencrypted = [r.name for r in tgt_prod if r.encryption_at_rest is False]
        unknown_enc = [r.name for r in tgt_prod if r.encryption_at_rest is None]
        if unencrypted:
            checks.append(
                _check(
                    "security_configuration",
                    "Security configuration",
                    CS.FAILED.value,
                    f"{len(unencrypted)} target resource(s) are not encrypted at rest.",
                    {"resources": unencrypted[:25]},
                )
            )
        elif unknown_enc:
            checks.append(
                _check(
                    "security_configuration",
                    "Security configuration",
                    CS.UNVERIFIED.value,
                    f"Encryption at rest is not recorded for {len(unknown_enc)} target resource(s).",
                    {"resources": unknown_enc[:25]},
                )
            )
        else:
            checks.append(
                _check(
                    "security_configuration",
                    "Security configuration",
                    CS.PASSED.value,
                    "All target production resources have encryption at rest enabled.",
                )
            )

    # 9. Migration evidence completeness
    if evidence_count == 0:
        checks.append(
            _check(
                "migration_evidence_completeness",
                "Migration evidence completeness",
                CS.FAILED.value,
                "No migration evidence has been uploaded.",
            )
        )
    elif evidence_count < 3:
        checks.append(
            _check(
                "migration_evidence_completeness",
                "Migration evidence completeness",
                CS.WARNING.value,
                f"Only {evidence_count} evidence item(s) uploaded; at least three are expected.",
            )
        )
    else:
        checks.append(
            _check(
                "migration_evidence_completeness",
                "Migration evidence completeness",
                CS.PASSED.value,
                f"{evidence_count} evidence item(s) uploaded.",
            )
        )

    # 10. Rollback plan availability
    if rollback is None:
        checks.append(
            _check(
                "rollback_plan_availability",
                "Rollback plan availability",
                CS.FAILED.value,
                "No rollback readiness assessment has been recorded.",
            )
        )
    elif _value(rollback.get("status")) == "ready":
        checks.append(
            _check(
                "rollback_plan_availability",
                "Rollback plan availability",
                CS.PASSED.value,
                "Rollback readiness assessment is complete.",
            )
        )
    else:
        checks.append(
            _check(
                "rollback_plan_availability",
                "Rollback plan availability",
                CS.FAILED.value,
                "Rollback readiness is not met: " + ", ".join(rollback.get("missing", [])) + ".",
                {"missing": rollback.get("missing", [])},
            )
        )

    statuses = [c["status"] for c in checks]
    if CS.FAILED.value in statuses:
        outcome = Decision.NO_GO.value
        reason = "At least one pre-cutover check failed; critical unresolved items prevent a GO."
    elif CS.UNVERIFIED.value in statuses or CS.WARNING.value in statuses:
        outcome = Decision.GO_WITH_CONDITIONS.value
        reason = "No check failed, but some checks are unverified or have warnings that must be closed."
    else:
        outcome = Decision.GO.value
        reason = "Every pre-cutover check passed."

    if (
        risk is not None
        and _value(risk.get("severity")) == RiskSeverity.CRITICAL.value
        and outcome != Decision.NO_GO.value
    ):
        outcome = Decision.NO_GO.value
        reason += " The risk engine reports severity critical, which blocks GO."

    return {
        "phase": "pre_cutover",
        "outcome": outcome,
        "checks": checks,
        "summary": _counts(checks),
        "decision_reason": reason,
    }


# --------------------------------------------------------------------------- post-cutover
def evaluate_post_cutover(resources: list, dependencies: list, backups: list) -> dict:
    checks: list[dict] = []
    _, tgt_prod, tgt_all = _split(resources)
    pairs = _paired(resources)
    tgt_ids = {r.id for r in tgt_all}

    # 1. Configuration consistency
    if not pairs:
        checks.append(
            _check(
                "configuration_consistency",
                "Configuration consistency",
                CS.UNVERIFIED.value,
                "No source/target pairs exist to compare.",
            )
        )
    else:
        mismatches: list[str] = []
        for source, target in pairs:
            if source.os_name and target.os_name and source.os_name != target.os_name:
                mismatches.append(f"{source.name}: OS {source.os_name} -> {target.os_name}")
            if source.cpu_cores is not None and target.cpu_cores is not None and target.cpu_cores < source.cpu_cores:
                mismatches.append(f"{source.name}: CPU {source.cpu_cores} -> {target.cpu_cores}")
            if source.ram_gb is not None and target.ram_gb is not None and target.ram_gb < source.ram_gb:
                mismatches.append(f"{source.name}: RAM {source.ram_gb} -> {target.ram_gb}")
            if source.storage_gb is not None and target.storage_gb is not None and target.storage_gb < source.storage_gb:
                mismatches.append(f"{source.name}: storage {source.storage_gb} -> {target.storage_gb}")
        if mismatches:
            checks.append(
                _check(
                    "configuration_consistency",
                    "Configuration consistency",
                    CS.FAILED.value,
                    f"{len(mismatches)} configuration difference(s) found after cutover.",
                    {"differences": mismatches[:25]},
                )
            )
        else:
            checks.append(
                _check(
                    "configuration_consistency",
                    "Configuration consistency",
                    CS.PASSED.value,
                    f"All {len(pairs)} pairs are consistent with the source baseline.",
                )
            )

    # 2. Application availability
    tgt_apps = [r for r in tgt_all if _value(r.resource_type) == ResourceType.APPLICATION.value]
    checks.append(_health_check("application_availability", "Application availability", tgt_apps))

    # 3. Service health (servers and VMs on the target side)
    tgt_hosts = [
        r
        for r in tgt_prod
        if _value(r.resource_type) in {ResourceType.SERVER.value, ResourceType.VM.value}
    ]
    checks.append(_health_check("service_health", "Service health", tgt_hosts))

    # 4. Data integrity (target-side backups verified and restore tested)
    tgt_backups = [b for b in backups if b.resource_id in tgt_ids]
    if not tgt_backups:
        checks.append(
            _check(
                "data_integrity",
                "Data integrity",
                CS.UNVERIFIED.value,
                "No target-side backups are recorded, so data integrity cannot be verified.",
            )
        )
    else:
        bad = [
            b.backup_name
            for b in tgt_backups
            if _value(b.status) != "valid"
            or b.verified_at is None
            or not b.checksum_sha256
            or not b.restore_tested
        ]
        if bad:
            checks.append(
                _check(
                    "data_integrity",
                    "Data integrity",
                    CS.FAILED.value,
                    f"{len(bad)} target backup(s) failed checksum verification or restore testing.",
                    {"backups": bad[:25]},
                )
            )
        else:
            checks.append(
                _check(
                    "data_integrity",
                    "Data integrity",
                    CS.PASSED.value,
                    f"All {len(tgt_backups)} target backup(s) are checksum-verified and restore-tested.",
                )
            )

    # 5. Storage availability
    tgt_storage = [
        r
        for r in tgt_all
        if _value(r.resource_type) in {ResourceType.STORAGE.value, ResourceType.DATABASE.value}
    ]
    if not tgt_storage:
        checks.append(
            _check(
                "storage_availability",
                "Storage availability",
                CS.FAILED.value,
                "No target storage or database resources are registered.",
            )
        )
    else:
        missing_sizes = [
            r.name for r in tgt_storage if r.storage_gb is None
        ]
        down_storage = [r.name for r in tgt_storage if r.health_status == "down"]
        if down_storage:
            checks.append(
                _check(
                    "storage_availability",
                    "Storage availability",
                    CS.FAILED.value,
                    f"{len(down_storage)} target storage resource(s) are down.",
                    {"resources": down_storage[:25]},
                )
            )
        elif missing_sizes:
            checks.append(
                _check(
                    "storage_availability",
                    "Storage availability",
                    CS.UNVERIFIED.value,
                    f"Storage size is not recorded for {len(missing_sizes)} target resource(s).",
                    {"resources": missing_sizes[:25]},
                )
            )
        else:
            checks.append(
                _check(
                    "storage_availability",
                    "Storage availability",
                    CS.PASSED.value,
                    f"All {len(tgt_storage)} target storage resources are available.",
                )
            )

    # 6. Network connectivity
    if not tgt_prod:
        checks.append(
            _check(
                "network_connectivity",
                "Network connectivity",
                CS.UNVERIFIED.value,
                "No target production resources are registered.",
            )
        )
    else:
        unreachable = [r.name for r in tgt_prod if r.network_verified is False]
        unknown_net = [r.name for r in tgt_prod if r.network_verified is None]
        if unreachable:
            checks.append(
                _check(
                    "network_connectivity",
                    "Network connectivity",
                    CS.FAILED.value,
                    f"Connectivity failed for {len(unreachable)} target resource(s).",
                    {"resources": unreachable[:25]},
                )
            )
        elif unknown_net:
            checks.append(
                _check(
                    "network_connectivity",
                    "Network connectivity",
                    CS.UNVERIFIED.value,
                    f"Connectivity is not verified for {len(unknown_net)} target resource(s).",
                    {"resources": unknown_net[:25]},
                )
            )
        else:
            checks.append(
                _check(
                    "network_connectivity",
                    "Network connectivity",
                    CS.PASSED.value,
                    "All target production resources passed the connectivity check.",
                )
            )

    # 7. Dependency availability
    by_id = {r.id: r for r in resources}
    cross_side = [
        d
        for d in dependencies
        if d.source_id in by_id
        and d.target_id in by_id
        and _value(by_id[d.source_id].side) == ResourceSide.TARGET.value
        and _value(by_id[d.target_id].side) == ResourceSide.SOURCE.value
    ]
    tgt_cycles = graph.find_cycles(
        [r for r in resources if _value(r.side) == ResourceSide.TARGET.value],
        [d for d in dependencies if d.source_id in tgt_ids and d.target_id in tgt_ids],
    )
    if cross_side:
        checks.append(
            _check(
                "dependency_availability",
                "Dependency availability",
                CS.FAILED.value,
                f"{len(cross_side)} target resource(s) still depend on source-side resources.",
                {
                    "dependencies": [
                        f"{by_id[d.source_id].name} -> {by_id[d.target_id].name}" for d in cross_side
                    ][:25]
                },
            )
        )
    elif tgt_cycles:
        checks.append(
            _check(
                "dependency_availability",
                "Dependency availability",
                CS.FAILED.value,
                f"{len(tgt_cycles)} circular dependency chain(s) exist among target resources.",
                {"cycles": tgt_cycles[:5]},
            )
        )
    elif not tgt_all:
        checks.append(
            _check(
                "dependency_availability",
                "Dependency availability",
                CS.UNVERIFIED.value,
                "No target resources are registered.",
            )
        )
    else:
        checks.append(
            _check(
                "dependency_availability",
                "Dependency availability",
                CS.PASSED.value,
                "All target dependencies resolve to target resources without cycles.",
            )
        )

    # 8. Required security settings
    if not tgt_prod:
        checks.append(
            _check(
                "security_settings",
                "Required security settings",
                CS.UNVERIFIED.value,
                "No target production resources are registered.",
            )
        )
    else:
        unencrypted = [r.name for r in tgt_prod if r.encryption_at_rest is False]
        unknown_enc = [r.name for r in tgt_prod if r.encryption_at_rest is None]
        if unencrypted:
            checks.append(
                _check(
                    "security_settings",
                    "Required security settings",
                    CS.FAILED.value,
                    f"{len(unencrypted)} target resource(s) are not encrypted at rest.",
                    {"resources": unencrypted[:25]},
                )
            )
        elif unknown_enc:
            checks.append(
                _check(
                    "security_settings",
                    "Required security settings",
                    CS.UNVERIFIED.value,
                    f"Encryption at rest is not recorded for {len(unknown_enc)} target resource(s).",
                    {"resources": unknown_enc[:25]},
                )
            )
        else:
            checks.append(
                _check(
                    "security_settings",
                    "Required security settings",
                    CS.PASSED.value,
                    "All target production resources have encryption at rest enabled.",
                )
            )

    statuses = [c["status"] for c in checks]
    if CS.FAILED.value in statuses:
        outcome = PostCutoverOutcome.FAILED.value
        reason = "At least one post-cutover check failed; the migration is not verified."
    elif CS.UNVERIFIED.value in statuses:
        outcome = PostCutoverOutcome.UNVERIFIED.value
        reason = "No check failed, but some checks could not be verified; the migration cannot be marked passed."
    elif CS.WARNING.value in statuses:
        outcome = PostCutoverOutcome.PASSED_WITH_WARNINGS.value
        reason = "All checks passed with warnings."
    else:
        outcome = PostCutoverOutcome.PASSED.value
        reason = "Every post-cutover check passed."

    return {
        "phase": "post_cutover",
        "outcome": outcome,
        "checks": checks,
        "summary": _counts(checks),
        "decision_reason": reason,
    }


def rollback_items() -> tuple[tuple[str, str], ...]:
    return ROLLBACK_ITEMS
