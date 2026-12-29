"""Advanced assurance engines (Phase K): dependency intelligence, predictive failure
detection, alert correlation, DR simulation, security assessment, cost optimisation,
troubleshooting recommendations and the migration confidence score.

Every method is transparent: linear regression, z-score, fixed weights and rule tables.
Predictions are estimates and are labelled as such; nothing here executes a command or
changes a system.
"""

from __future__ import annotations

import math
import statistics
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.migration_enums import UNSUPPORTED_OS_MARKERS
from app.migration import graph
from app.migration.backups import latest_backup, needs_backup

SEVERITY_RANK = {"low": 1, "medium": 2, "high": 3, "critical": 4}
RANK_SEVERITY = {1: "low", 2: "medium", 3: "high", 4: "critical"}

# --------------------------------------------------------------------------- dependency intelligence


def _value(item: object) -> str:
    return item.value if hasattr(item, "value") else str(item)


def dependency_intelligence(resources: list, dependencies: list) -> dict:
    """Graph plus criticality ranking and a single-point-of-failure view."""
    summary = graph.summarise(resources, dependencies)
    by_id = {r.id: r for r in resources}
    critical: list[dict] = []
    for resource in resources:
        dependents = graph.downstream_ids(resources, dependencies, resource.id)
        if not dependents:
            continue
        production = sum(
            1 for i in dependents if i in by_id and _value(by_id[i].environment) == "production"
        )
        score = len(dependents) + 2 * production
        critical.append(
            {
                "resource_id": resource.id,
                "resource_name": resource.name,
                "resource_type": _value(resource.resource_type),
                "side": _value(resource.side),
                "affected_count": len(dependents),
                "production_affected": production,
                "criticality_score": score,
                "single_point_of_failure": len(dependents) >= 3,
            }
        )
    critical.sort(key=lambda item: (-item["criticality_score"], item["resource_name"]))
    return {
        "node_count": len(resources),
        "edge_count": summary["edges"],
        "critical_components": critical[:10],
        "cycles": summary["cycles"],
        "missing_dependencies": summary["missing_dependencies"],
        "graph": {"nodes": summary["nodes"], "edges": summary["dependencies"]},
    }


def simulate_failure(resources: list, dependencies: list, resource_id: int) -> dict:
    """Describe what stops working if ``resource_id`` fails. Read-only analysis."""
    by_id = {r.id: r for r in resources}
    target = by_id.get(resource_id)
    if target is None:
        return {}
    affected = graph.downstream_ids(resources, dependencies, resource_id)
    items = [
        {
            "resource_id": item_id,
            "resource_name": by_id[item_id].name,
            "resource_type": _value(by_id[item_id].resource_type),
            "environment": _value(by_id[item_id].environment),
            "side": _value(by_id[item_id].side),
        }
        for item_id in sorted(affected)
        if item_id in by_id
    ]
    production = [item for item in items if item["environment"] == "production"]
    if len(production) >= 5 or any(item["resource_type"] == "database" for item in production):
        severity = "critical"
    elif len(production) >= 2:
        severity = "high"
    elif production:
        severity = "medium"
    else:
        severity = "low"
    return {
        "failed_resource": {
            "resource_id": target.id,
            "resource_name": target.name,
            "resource_type": _value(target.resource_type),
        },
        "impacted": items,
        "impact_count": len(items),
        "production_impact_count": len(production),
        "impacted_applications": [
            item["resource_name"] for item in items if item["resource_type"] == "application"
        ],
        "severity_estimate": severity,
        "explanation": (
            "Severity is estimated from the number of affected production resources and "
            "whether a production database is downstream; it is a planning estimate, not an incident."
        ),
    }


# --------------------------------------------------------------------------- predictive failure detection
METRIC_THRESHOLDS = {
    "cpu_percent": (80.0, "above"),
    "memory_percent": (85.0, "above"),
    "disk_percent": (85.0, "above"),
    "availability_percent": (99.0, "below"),
}
ANOMALY_Z_THRESHOLD = 3.0
FORECAST_HORIZON_HOURS = 24 * 14  # only forecast within 14 days


def _linreg_slope(samples: list) -> float:
    """Least-squares slope in value units per hour."""
    if len(samples) < 2:
        return 0.0
    start = samples[0].sampled_at
    xs = [(s.sampled_at - start).total_seconds() / 3600.0 for s in samples]
    ys = [float(s.value) for s in samples]
    mean_x = statistics.fmean(xs)
    mean_y = statistics.fmean(ys)
    denominator = sum((x - mean_x) ** 2 for x in xs)
    if denominator == 0:
        return 0.0
    return sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True)) / denominator


def analyse_metric_series(resource, metric: str, samples: list) -> dict:
    """Transparent statistics for one resource metric series (sorted by sampled_at)."""
    ordered = sorted(samples, key=lambda s: (s.sampled_at, s.id))
    values = [float(s.value) for s in ordered]
    threshold, direction = METRIC_THRESHOLDS.get(metric, (80.0, "above"))
    base = {
        "resource_id": resource.id,
        "resource_name": resource.name,
        "metric": metric,
        "samples": len(values),
        "threshold": threshold,
        "threshold_direction": direction,
        "prediction": True,
        "note": "Statistical estimate from historical samples - not a confirmed failure.",
    }
    if len(values) < 3:
        base.update({"status": "insufficient_data", "predicted_risk": "unknown"})
        return base

    mean = statistics.fmean(values)
    stddev = statistics.pstdev(values)
    current = values[-1]
    z_score = (current - mean) / stddev if stddev > 0 else 0.0
    slope_per_hour = _linreg_slope(ordered)
    breach = current >= threshold if direction == "above" else current <= threshold

    hours_to_threshold = None
    if direction == "above" and slope_per_hour > 0 and current < threshold:
        hours_to_threshold = (threshold - current) / slope_per_hour
    elif direction == "below" and slope_per_hour < 0 and current > threshold:
        hours_to_threshold = (current - threshold) / abs(slope_per_hour)
    if hours_to_threshold is not None and hours_to_threshold > FORECAST_HORIZON_HOURS:
        hours_to_threshold = None

    anomaly = abs(z_score) >= ANOMALY_Z_THRESHOLD
    if breach:
        risk = "high"
        summary = f"Current value {current:.1f} is already at or beyond the {threshold} threshold."
    elif hours_to_threshold is not None and hours_to_threshold <= 72:
        risk = "high"
        summary = f"Trend projects the threshold within about {hours_to_threshold:.0f} hours."
    elif hours_to_threshold is not None:
        risk = "medium"
        summary = f"Trend projects the threshold within about {hours_to_threshold / 24:.1f} days."
    elif anomaly:
        risk = "medium"
        summary = f"Latest sample is {z_score:+.1f} standard deviations from the mean (anomaly)."
    else:
        risk = "low"
        summary = "No threshold breach, near-term trend or statistical anomaly detected."

    confidence = "low" if len(values) < 12 else ("medium" if len(values) < 48 else "high")
    base.update(
        {
            "status": "analysed",
            "current": round(current, 2),
            "mean": round(mean, 2),
            "stddev": round(stddev, 2),
            "z_score": round(z_score, 2),
            "anomaly_detected": anomaly,
            "trend_per_day": round(slope_per_hour * 24, 3),
            "forecast_hours_to_threshold": None
            if hours_to_threshold is None
            else round(hours_to_threshold, 1),
            "forecast_days_to_threshold": None
            if hours_to_threshold is None
            else round(hours_to_threshold / 24, 2),
            "threshold_breached_now": breach,
            "predicted_risk": risk,
            "confidence": confidence,
            "summary": summary,
            "method": "least-squares trend + z-score anomaly + fixed thresholds",
        }
    )
    return base


def predict_failures(resources: list, metrics: list) -> dict:
    by_id = {r.id: r for r in resources}
    grouped: dict[tuple[int, str], list] = {}
    for sample in metrics:
        if sample.resource_id in by_id:
            grouped.setdefault((sample.resource_id, sample.metric), []).append(sample)
    predictions = [
        analyse_metric_series(by_id[rid], metric, samples)
        for (rid, metric), samples in sorted(grouped.items())
    ]
    order = {"high": 0, "medium": 1, "low": 2, "unknown": 3}
    predictions.sort(key=lambda p: (order.get(p["predicted_risk"], 4), p.get("forecast_hours_to_threshold") or 1e9))
    return {
        "predictions": predictions,
        "series_analysed": sum(1 for p in predictions if p["status"] == "analysed"),
        "insufficient_data": sum(1 for p in predictions if p["status"] == "insufficient_data"),
        "disclaimer": (
            "Predictions are statistical estimates from historical metrics. They are not "
            "confirmed failures and should be verified with the troubleshooting steps."
        ),
    }


# --------------------------------------------------------------------------- alert correlation
CORRELATION_WINDOW_MINUTES = 30
DUPLICATE_WINDOW_MINUTES = 15
ENVIRONMENT_IMPACT = {"production": 5, "staging": 3, "testing": 2, "development": 1}


def _connected(alert_resource: int | None, incident_resources: set, reach: dict) -> bool:
    if alert_resource is None:
        return False
    for other in incident_resources:
        if other == alert_resource:
            return True
        if alert_resource in reach.get(other, set()) or other in reach.get(alert_resource, set()):
            return True
    return False


def _priority(severity: str, business_impact: int, affected_count: int) -> float:
    return float(SEVERITY_RANK.get(severity, 2) * 25 + business_impact * 8 + min(affected_count, 10) * 2)


def correlate_alerts(db: Session, project_id: int, resources: list, dependencies: list) -> dict:
    """Group unlinked alerts into incidents; flag duplicates; keep every alert row."""
    from app.models.advanced import Alert, Incident

    alerts = list(
        db.scalars(
            select(Alert)
            .where(Alert.project_id == project_id, Alert.incident_id.is_(None))
            .order_by(Alert.occurred_at, Alert.id)
        )
    )
    if not alerts:
        return {"alerts_processed": 0, "incidents_created": 0, "incidents_updated": 0, "duplicates_flagged": 0}

    by_id = {r.id: r for r in resources}
    reach: dict[int, set] = {}
    for resource in resources:
        reach[resource.id] = graph.upstream_ids(resources, dependencies, resource.id) | graph.downstream_ids(
            resources, dependencies, resource.id
        )

    existing = list(
        db.scalars(
            select(Incident).where(Incident.project_id == project_id, Incident.status != "resolved")
        )
    )
    incident_resources: dict[int, set] = {inc.id: set() for inc in existing}
    for alert in db.scalars(select(Alert).where(Alert.project_id == project_id, Alert.incident_id.is_not(None))):
        if alert.incident_id in incident_resources and alert.resource_id:
            incident_resources[alert.incident_id].add(alert.resource_id)

    created = updated = duplicates = 0
    window = timedelta(minutes=CORRELATION_WINDOW_MINUTES)
    duplicate_window = timedelta(minutes=DUPLICATE_WINDOW_MINUTES)

    for alert in alerts:
        candidates = [
            inc
            for inc in existing
            if abs(alert.occurred_at - inc.last_seen_at) <= window
            and _connected(alert.resource_id, incident_resources.get(inc.id, set()), reach)
        ]
        if candidates:
            incident = max(candidates, key=lambda inc: inc.last_seen_at)
        else:
            resource_name = by_id[alert.resource_id].name if alert.resource_id in by_id else "unknown resource"
            incident = Incident(
                project_id=project_id,
                title=f"{alert.severity.upper()} {alert.alert_type} on {resource_name}",
                severity=alert.severity,
                priority_score=0.0,
                business_impact=3,
                status="open",
                alert_count=0,
                unique_alert_count=0,
                first_seen_at=alert.occurred_at,
                last_seen_at=alert.occurred_at,
            )
            db.add(incident)
            db.flush()
            existing.append(incident)
            incident_resources[incident.id] = set()
            created += 1

        # duplicate: same resource and alert type already in this incident within the window
        duplicate = False
        if alert.resource_id is not None:
            prior = db.scalars(
                select(Alert).where(
                    Alert.incident_id == incident.id,
                    Alert.resource_id == alert.resource_id,
                    Alert.alert_type == alert.alert_type,
                )
            )
            for previous in prior:
                if abs(alert.occurred_at - previous.occurred_at) <= duplicate_window:
                    duplicate = True
                    break

        alert.incident_id = incident.id
        alert.is_duplicate = duplicate
        if duplicate:
            duplicates += 1
        if alert.resource_id:
            incident_resources[incident.id].add(alert.resource_id)
        incident.alert_count += 1
        if not duplicate:
            incident.unique_alert_count += 1
        incident.first_seen_at = min(incident.first_seen_at, alert.occurred_at)
        incident.last_seen_at = max(incident.last_seen_at, alert.occurred_at)
        if SEVERITY_RANK.get(alert.severity, 2) > SEVERITY_RANK.get(incident.severity, 2):
            incident.severity = alert.severity
        impacts = [
            ENVIRONMENT_IMPACT.get(_value(by_id[rid].environment), 1)
            for rid in incident_resources[incident.id]
            if rid in by_id
        ]
        incident.business_impact = max(impacts) if impacts else 3
        affected: set[int] = set()
        for rid in incident_resources[incident.id]:
            affected |= graph.downstream_ids(resources, dependencies, rid)
        incident.priority_score = _priority(incident.severity, incident.business_impact, len(affected))
        updated += 1

    db.commit()
    return {
        "alerts_processed": len(alerts),
        "incidents_created": created,
        "incidents_updated": updated,
        "duplicates_flagged": duplicates,
        "window_minutes": CORRELATION_WINDOW_MINUTES,
        "duplicate_window_minutes": DUPLICATE_WINDOW_MINUTES,
    }


# --------------------------------------------------------------------------- DR simulator
DEFAULT_DR_STEPS = [
    "Declare disaster and page the on-call engineer",
    "Stop traffic to the failed component",
    "Provision replacement capacity from the target estate",
    "Restore the latest verified backup",
    "Run smoke tests against the recovered service",
    "Re-point clients and close the incident",
]


def simulate_dr(payload) -> dict:
    """Evaluate a simulated DR test. Performs no action on any system."""
    steps_in = payload.steps or []
    steps = [
        {
            "name": (step.name if hasattr(step, "name") else step.get("name", f"Step {i + 1}")),
            "duration_minutes": float(step.duration_minutes if hasattr(step, "duration_minutes") else step.get("duration_minutes", 0)),
            "verified": bool(step.verified if hasattr(step, "verified") else step.get("verified", False)),
        }
        for i, step in enumerate(steps_in)
    ] or [
        {"name": name, "duration_minutes": None, "verified": None} for name in DEFAULT_DR_STEPS
    ]
    measured_rto = float(payload.measured_rto_minutes) if payload.measured_rto_minutes is not None else sum(
        float(s["duration_minutes"] or 0) for s in steps
    )
    measured_rpo = payload.measured_rpo_minutes
    rto_met = measured_rto <= float(payload.rto_target_minutes)
    rpo_met = None if measured_rpo is None else float(measured_rpo) <= float(payload.rpo_target_minutes)
    steps_verified = None if any(s["verified"] is None for s in steps) else all(s["verified"] for s in steps)

    checks = [
        {"code": "rto_within_target", "title": "Recovery time within RTO target", "passed": rto_met,
         "detail": f"Measured {measured_rto:.0f} min vs target {float(payload.rto_target_minutes):.0f} min."},
        {"code": "rpo_within_target", "title": "Recovery point within RPO target", "passed": rpo_met,
         "detail": "No recovery point recorded." if rpo_met is None else f"Measured {float(measured_rpo):.0f} min vs target {float(payload.rpo_target_minutes):.0f} min."},
        {"code": "steps_verified", "title": "All recovery steps verified", "passed": steps_verified,
         "detail": "Step verification not recorded." if steps_verified is None else f"{sum(1 for s in steps if s['verified'])}/{len(steps)} steps verified."},
    ]
    if rto_met is False or rpo_met is False or steps_verified is False:
        outcome = "failed"
    elif rpo_met is None or steps_verified is None:
        outcome = "unverified"
    else:
        outcome = "passed"
    return {
        "outcome": outcome,
        "measured_rto_minutes": measured_rto,
        "measured_rpo_minutes": measured_rpo,
        "rto_target_minutes": float(payload.rto_target_minutes),
        "rpo_target_minutes": float(payload.rpo_target_minutes),
        "steps": steps,
        "checks": checks,
        "executed_actions": [],
        "note": "Simulation only: no recovery action was executed on any system.",
    }


# --------------------------------------------------------------------------- security assessment
SECURITY_RULES = (
    ("SEC-ENC-001", "Data Protection", "Production resource is not encrypted at rest"),
    ("SEC-ENC-002", "Data Protection", "Encryption at rest is not verified"),
    ("SEC-NET-001", "Network Security", "Network connectivity check failed"),
    ("SEC-NET-002", "Network Security", "Network connectivity is not verified"),
    ("SEC-BK-001", "Backup and Recovery", "Production resource has no valid backup"),
    ("SEC-BK-002", "Recovery Testing", "Backup is not checksum-verified and restore-tested"),
    ("SEC-OS-001", "Patch and Vulnerability Management", "Operating system is out of support"),
    ("SEC-EVD-001", "Audit and Logging Evidence", "No audit or validation evidence uploaded"),
    ("SEC-RB-001", "Business Continuity", "Rollback readiness is not established"),
)


def evaluate_security(resources: list, backups: list, evidence_count: int, rollback: dict | None) -> dict:
    findings: list[dict] = []

    def add(code: str, title: str, severity: str, control: str, explanation: str, remediation: str, evidence: dict) -> None:
        findings.append(
            {
                "code": code,
                "title": title,
                "severity": severity,
                "control_category": control,
                "explanation": explanation,
                "remediation": remediation,
                "evidence": evidence,
            }
        )

    production = [r for r in resources if _value(r.environment) == "production"]
    unencrypted = [r.name for r in production if r.encryption_at_rest is False]
    unknown_enc = [r.name for r in production if r.encryption_at_rest is None]
    if unencrypted:
        add("SEC-ENC-001", "Unencrypted production resources", "high", "Data Protection",
            f"{len(unencrypted)} production resource(s) have encryption_at_rest=false.",
            "Enable encryption at rest and record the control.", {"resources": unencrypted[:25], "count": len(unencrypted)})
    if unknown_enc:
        add("SEC-ENC-002", "Encryption state unverified", "medium", "Data Protection",
            f"Encryption at rest is not recorded for {len(unknown_enc)} production resource(s).",
            "Verify and record encryption_at_rest for each resource.", {"resources": unknown_enc[:25], "count": len(unknown_enc)})

    targets = [r for r in resources if _value(r.side) == "target"]
    net_failed = [r.name for r in targets if r.network_verified is False]
    net_unknown = [r.name for r in targets if r.network_verified is None]
    if net_failed:
        add("SEC-NET-001", "Target connectivity failed", "high", "Network Security",
            f"{len(net_failed)} target resource(s) failed the network verification.",
            "Review firewall, security group and routing rules and re-test.", {"resources": net_failed[:25], "count": len(net_failed)})
    if net_unknown:
        add("SEC-NET-002", "Target connectivity unverified", "medium", "Network Security",
            f"Network connectivity is not verified for {len(net_unknown)} target resource(s).",
            "Run connectivity tests and record the result.", {"resources": net_unknown[:25], "count": len(net_unknown)})

    missing: list[str] = []
    weak: list[str] = []
    for resource in resources:
        if not needs_backup(resource):
            continue
        latest = latest_backup(resource.id, backups)
        if latest is None or _value(latest.status) in {"failed", "missing"}:
            missing.append(resource.name)
        elif latest.verified_at is None or not latest.checksum_sha256 or not latest.restore_tested:
            weak.append(resource.name)
    if missing:
        add("SEC-BK-001", "Missing valid backup", "high", "Backup and Recovery",
            f"{len(missing)} production resource(s) have no valid backup.",
            "Take and verify a backup, then restore-test it.", {"resources": missing[:25], "count": len(missing)})
    if weak:
        add("SEC-BK-002", "Backup not verified or restore-tested", "medium", "Recovery Testing",
            f"{len(weak)} resource(s) have a backup that is not both checksum-verified and restore-tested.",
            "Verify the SHA-256 checksum and run a restore test.", {"resources": weak[:25], "count": len(weak)})

    unsupported = [
        f"{r.name} ({r.os_name})"
        for r in production
        if r.os_name and any(marker in r.os_name.lower() for marker in UNSUPPORTED_OS_MARKERS)
    ]
    if unsupported:
        add("SEC-OS-001", "Unsupported operating system", "high", "Patch and Vulnerability Management",
            f"{len(unsupported)} production resource(s) run an out-of-support OS.",
            "Upgrade to a supported release or record an approved exception.", {"resources": unsupported[:25], "count": len(unsupported)})

    if evidence_count == 0:
        add("SEC-EVD-001", "No evidence uploaded", "medium", "Audit and Logging Evidence",
            "The project has no uploaded evidence, so controls cannot be demonstrated.",
            "Upload discovery, configuration and validation evidence.", {"evidence_count": 0})

    if rollback is None or _value(rollback.get("status")) != "ready":
        add("SEC-RB-001", "Rollback readiness not established", "medium", "Business Continuity",
            "Rollback readiness is missing or not ready.",
            "Complete the six rollback readiness items.", {"rollback_status": None if rollback is None else _value(rollback.get("status"))})

    weights = {"low": 3, "medium": 8, "high": 20, "critical": 40}
    score = max(0, 100 - sum(weights[f["severity"]] for f in findings))
    severities = {f["severity"] for f in findings}
    severity = "critical" if "critical" in severities else ("high" if "high" in severities else ("medium" if "medium" in severities else "low"))
    summary: dict[str, int] = {}
    for finding in findings:
        summary[finding["control_category"]] = summary.get(finding["control_category"], 0) + 1
    return {
        "score": score,
        "severity": severity,
        "findings": findings,
        "control_summary": summary,
        "disclaimer": (
            "Findings map to generic control categories for discussion only. This is not a "
            "certification, attestation or audit opinion against any standard."
        ),
    }


# --------------------------------------------------------------------------- cloud cost optimisation
SAMPLE_PRICING = {
    "cpu_core_month_usd": 28.0,
    "ram_gb_month_usd": 7.0,
    "storage_gb_month_usd": 0.10,
    "target_utilization_percent": 60.0,
    "overprovision_threshold_percent": 30.0,
}


def _avg(values: list[float]) -> float | None:
    return statistics.fmean(values) if values else None


def analyse_cost(resources: list, metrics: list, pricing: dict | None) -> dict:
    price = dict(SAMPLE_PRICING)
    source = "sample_pricing"
    if pricing:
        price.update({k: v for k, v in pricing.items() if v is not None})
        source = "user_provided"
    target_util = float(price["target_utilization_percent"])
    threshold = float(price["overprovision_threshold_percent"])
    by_resource: dict[int, dict[str, list[float]]] = {}
    for sample in metrics:
        by_resource.setdefault(sample.resource_id, {}).setdefault(sample.metric, []).append(float(sample.value))

    rows = []
    skipped = 0
    total_cost = 0.0
    total_savings = 0.0
    for resource in resources:
        dims = by_resource.get(resource.id)
        if not dims:
            skipped += 1
            continue
        cpu = float(resource.cpu_cores or 0)
        ram = float(resource.ram_gb or 0)
        storage = float(resource.storage_gb or 0)
        if cpu == 0 and ram == 0 and storage == 0:
            skipped += 1
            continue
        cost = cpu * float(price["cpu_core_month_usd"]) + ram * float(price["ram_gb_month_usd"]) + storage * float(price["storage_gb_month_usd"])
        total_cost += cost
        avg_cpu = _avg(dims.get("cpu_percent", []))
        avg_mem = _avg(dims.get("memory_percent", []))
        avg_disk = _avg(dims.get("disk_percent", []))
        advice = []
        savings = 0.0
        if avg_cpu is not None and cpu > 0 and avg_cpu < threshold:
            recommended = max(1, math.ceil(cpu * avg_cpu / target_util))
            if recommended < cpu:
                saved = (cpu - recommended) * float(price["cpu_core_month_usd"])
                savings += saved
                advice.append({"dimension": "cpu", "current": cpu, "recommended": recommended,
                               "avg_utilization_percent": round(avg_cpu, 1), "estimated_monthly_savings_usd": round(saved, 2),
                               "reason": f"Average CPU utilization {avg_cpu:.1f}% is below {threshold:.0f}%."})
        if avg_mem is not None and ram > 0 and avg_mem < threshold:
            recommended = max(1, math.ceil(ram * avg_mem / target_util))
            if recommended < ram:
                saved = (ram - recommended) * float(price["ram_gb_month_usd"])
                savings += saved
                advice.append({"dimension": "ram", "current": ram, "recommended": recommended,
                               "avg_utilization_percent": round(avg_mem, 1), "estimated_monthly_savings_usd": round(saved, 2),
                               "reason": f"Average memory utilization {avg_mem:.1f}% is below {threshold:.0f}%."})
        if avg_disk is not None and storage > 0 and avg_disk < threshold:
            recommended = max(1, math.ceil(storage * avg_disk / target_util))
            if recommended < storage:
                saved = (storage - recommended) * float(price["storage_gb_month_usd"])
                savings += saved
                advice.append({"dimension": "storage", "current": storage, "recommended": recommended,
                               "avg_utilization_percent": round(avg_disk, 1), "estimated_monthly_savings_usd": round(saved, 2),
                               "reason": f"Average disk utilization {avg_disk:.1f}% is below {threshold:.0f}%."})
        total_savings += savings
        rows.append(
            {
                "resource_id": resource.id,
                "resource_name": resource.name,
                "side": _value(resource.side),
                "current_monthly_cost_usd": round(cost, 2),
                "avg_utilization_percent": {
                    "cpu": None if avg_cpu is None else round(avg_cpu, 1),
                    "memory": None if avg_mem is None else round(avg_mem, 1),
                    "storage": None if avg_disk is None else round(avg_disk, 1),
                },
                "overprovisioned": bool(advice),
                "recommendations": advice,
                "estimated_monthly_savings_usd": round(savings, 2),
            }
        )
    rows.sort(key=lambda r: -r["estimated_monthly_savings_usd"])
    return {
        "pricing": price,
        "pricing_source": source,
        "resources_analysed": len(rows),
        "resources_skipped_no_metrics": skipped,
        "total_estimated_monthly_cost_usd": round(total_cost, 2),
        "total_potential_monthly_savings_usd": round(total_savings, 2),
        "resources": rows,
        "disclaimer": (
            "Costs use configurable sample pricing and are planning estimates, not a cloud "
            "billing quote. No cloud resource is created or changed by this analysis."
        ),
    }


# --------------------------------------------------------------------------- troubleshooting assistant
TROUBLESHOOTING_KB: dict[str, dict] = {
    "high_cpu": {
        "diagnosis": "CPU saturation on the reported resource.",
        "steps": [
            ("Check load and top CPU processes", "uptime; ps -eo pid,ppid,user,%cpu,%mem,etime,args --sort=-%cpu | head -n 15", True,
             "Confirms whether the alert reflects current load and names the processes responsible."),
            ("Sample per-process CPU for a short window", "pidstat -u 1 5", True,
             "A point-in-time ps can miss short spikes; sampling separates a steady trend from a burst."),
            ("Review recent system errors", "journalctl -p err --since '30 minutes ago' --no-pager | tail -n 50", True,
             "Application errors often explain the CPU rise (crash loops, retries)."),
            ("Stop the runaway service (requires approval)", "sudo systemctl stop <service>", False,
             "Stopping a service changes the system; a human must approve it first."),
        ],
    },
    "high_memory": {
        "diagnosis": "Memory pressure / possible leak.",
        "steps": [
            ("Check available memory and swap", "free -m; vmstat 1 5", True, "Distinguishes one large consumer from page-cache pressure."),
            ("List top RSS processes", "ps -eo pid,user,rss,%mem,etime,args --sort=-rss | head -n 15", True, "Finds the process holding the memory."),
            ("Check for OOM kills", "dmesg -T | grep -i 'killed process' | tail", True, "Shows whether the kernel has already killed a process."),
            ("Restart the leaking service (requires approval)", "sudo systemctl restart <service>", False,
             "A restart drops in-flight work; approval is required."),
        ],
    },
    "disk_full": {
        "diagnosis": "Filesystem close to full.",
        "steps": [
            ("Show filesystem usage", "df -h", True, "Identifies which mount point is filling."),
            ("Find the largest directories", "sudo du -xh --max-depth=1 / | sort -h | tail -n 15", True, "Locates growth without changing anything."),
            ("Find deleted files still held open", "sudo lsof +L1 | head -n 20", True, "Explains free-space that df and du disagree about."),
            ("Truncate the live log file (requires approval)", "sudo truncate -s 0 /var/log/<file>.log", False,
             "Frees space immediately; modifying a live log requires approval."),
        ],
    },
    "service_down": {
        "diagnosis": "Service unavailable on the reported resource.",
        "steps": [
            ("Check service state", "systemctl status <service> --no-pager; systemctl is-active <service>", True, "First fact: is it running?"),
            ("Read recent service logs", "journalctl -u <service> -n 80 --no-pager", True, "Startup errors explain most exits."),
            ("Confirm the listening port", "ss -ltnp 'sport = :<port>'", True, "Shows whether the process actually bound the port."),
            ("Restart the service (requires approval)", "sudo systemctl restart <service>", False,
             "Restart is a modifying action; approved humans run it, not this tool."),
        ],
    },
    "network_issue": {
        "diagnosis": "Connectivity between components is failing.",
        "steps": [
            ("Test reachability", "ping -c 4 <target>", True, "Cheap first check; ICMP may be blocked, so a failure is not conclusive."),
            ("Test the actual TCP port", "nc -vz <target> <port>", True, "Distinguishes a filtered port from a reachable host."),
            ("Check routes and interfaces", "ip -br addr; ip route", True, "Rules out a missing route or interface."),
            ("Inspect firewall rules", "sudo nft list ruleset | head -n 50", True, "Read-only view of what is being blocked."),
        ],
    },
    "dns_issue": {
        "diagnosis": "Name resolution failing.",
        "steps": [
            ("Query the name", "nslookup <name>", True, "Shows the resolver answer or SERVFAIL."),
            ("Check configured resolvers", "resolvectl status 2>/dev/null || cat /etc/resolv.conf", True, "Most failures follow a resolver change."),
            ("Compare with resolution by IP", "getent hosts <name>; ping -c 2 <ip>", True, "Separates DNS from reachability."),
        ],
    },
    "backup_failed": {
        "diagnosis": "Backup job reported failure.",
        "steps": [
            ("Read the backup job log", "journalctl -u <backup-unit> -n 60 --no-pager", True, "The exact error (space, permission, network)."),
            ("Check target capacity", "df -h <backup-target>", True, "A full target is the most common cause."),
            ("Verify the latest archive", "sha256sum -c <file>.sha256", True, "Confirms whether the last good archive is intact."),
            ("Re-run the backup job (requires approval)", "sudo systemctl start <backup-unit>", False,
             "Starting a job that writes backups needs approval."),
        ],
    },
}
DEFAULT_KB = {
    "diagnosis": "Generic first-response procedure.",
    "steps": [
        ("Confirm the alert is current", "uptime; date -u", True, "Ensure you are looking at a live issue."),
        ("Check the service and its port", "systemctl status <service> --no-pager; ss -ltnp | head -n 20", True, "Basic health facts."),
        ("Review recent errors", "journalctl -p err --since '1 hour ago' --no-pager | tail -n 50", True, "Recent errors are the fastest lead."),
    ],
}


def troubleshooting_plan(alert_types: list[str]) -> dict:
    normalised = []
    for alert_type in alert_types:
        key = alert_type.lower()
        if key not in normalised:
            normalised.append(key)
    plan: list[dict] = []
    diagnoses: dict[str, str] = {}
    order = 0
    for alert_type in normalised:
        entry = TROUBLESHOOTING_KB.get(alert_type, DEFAULT_KB)
        diagnoses[alert_type] = entry["diagnosis"]
        for action, command, read_only, reason in entry["steps"]:
            order += 1
            plan.append(
                {
                    "order": order,
                    "alert_type": alert_type,
                    "action": action,
                    "command": command,
                    "reason": reason,
                    "read_only": read_only,
                    "requires_approval": not read_only,
                    "executed": False,
                }
            )
    return {
        "alert_types": normalised,
        "diagnoses": diagnoses,
        "plan": plan,
        "read_only_steps": sum(1 for step in plan if step["read_only"]),
        "approval_required_steps": sum(1 for step in plan if step["requires_approval"]),
        "note": (
            "Recommendations only. Read-only commands may be run by an engineer; commands "
            "that change a system require explicit human approval and are never executed here."
        ),
    }


# --------------------------------------------------------------------------- migration confidence score
CONFIDENCE_CATEGORIES: tuple[tuple[str, str, int, tuple[str, ...]], ...] = (
    ("backup", "Backup readiness", 20, ("backup_availability",)),
    ("security", "Security posture", 15, ("security_configuration", "network_connectivity")),
    ("dependencies", "Dependency integrity", 20, ("application_dependencies",)),
    ("configuration", "Configuration and evidence", 15,
     ("source_inventory_completeness", "target_infrastructure_readiness", "migration_evidence_completeness")),
    ("capacity", "Capacity headroom", 15, ("cpu_ram_capacity", "storage_capacity")),
    ("rollback", "Rollback readiness", 15, ("rollback_plan_availability",)),
)
CONFIDENCE_STATUS_SCORE = {"passed": 1.0, "warning": 0.5, "failed": 0.0, "unverified": 0.0}


def confidence_from_checks(checks: list[dict], outcome: str | None = None) -> dict:
    by_code = {check.get("code"): check for check in checks}
    breakdown = []
    total = 0.0
    for key, title, weight, codes in CONFIDENCE_CATEGORIES:
        parts = []
        scores = []
        for code in codes:
            check = by_code.get(code)
            status = check.get("status", "unverified") if check else "unverified"
            part_score = CONFIDENCE_STATUS_SCORE.get(status, 0.0)
            scores.append(part_score)
            parts.append({"check": code, "title": check.get("title") if check else code,
                          "status": status, "score": part_score})
        ratio = statistics.fmean(scores) if scores else 0.0
        earned = round(weight * ratio, 1)
        total += earned
        breakdown.append({"category": key, "title": title, "weight": weight,
                          "earned": earned, "ratio": round(ratio, 2), "checks": parts})
    score = round(total, 1)
    band = "high" if score >= 90 else ("medium" if score >= 75 else ("low" if score >= 50 else "very_low"))
    blocking = [c["code"] for c in checks if c.get("status") == "failed"]
    unverified = [c["code"] for c in checks if c.get("status") == "unverified"]
    if outcome == "go":
        recommendation = "go"
    elif outcome == "go_with_conditions":
        recommendation = "conditional"
    else:
        recommendation = "no_go"
    return {
        "score": score,
        "band": band,
        "breakdown": breakdown,
        "blocking_checks": blocking,
        "unverified_checks": unverified,
        "go_blocked": bool(blocking) or outcome == "no_go",
        "recommendation": recommendation,
        "pre_cutover_outcome": outcome,
        "method": (
            "Weighted sum of six categories (backup 20, security 15, dependencies 20, "
            "configuration 15, capacity 15, rollback 15). Per check: passed=1, warning=0.5, "
            "failed=0, unverified=0. Missing evidence never scores as validated."
        ),
    }
