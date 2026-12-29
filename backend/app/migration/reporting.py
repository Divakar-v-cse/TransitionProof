"""Migration operations dashboard and the executive migration report (JSON, CSV, PDF)."""

from __future__ import annotations

import csv
import io
from collections import Counter
from datetime import UTC, datetime
from xml.sax.saxutils import escape

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import UserRole
from app.core.migration_enums import CutoverPhase, EnvironmentClass, ResourceSide
from app.migration import loader
from app.migration.backups import backup_alerts, backup_verification_status
from app.models.audit import AuditLog
from app.models.evidence import Evidence
from app.models.migration import CutoverValidation
from app.models.project import MigrationProject
from app.services import projects as projects_service

_OUTCOME_TEXT = {
    "go": "GO",
    "go_with_conditions": "GO WITH CONDITIONS",
    "no_go": "NO-GO",
    "passed": "PASSED",
    "passed_with_warnings": "PASSED WITH WARNINGS",
    "failed": "FAILED",
    "unverified": "UNVERIFIED",
}


def _value(item: object) -> str:
    return item.value if hasattr(item, "value") else str(item)


def _iso(moment: datetime | None) -> str | None:
    return moment.isoformat() if moment else None


def _validation_dict(row: CutoverValidation | None) -> dict | None:
    if row is None:
        return None
    checks = row.checks or []
    summary = {
        status: sum(1 for c in checks if c.get("status") == status)
        for status in ("passed", "warning", "failed", "unverified")
    }
    return {
        "id": row.id,
        "phase": _value(row.phase),
        "outcome": row.outcome,
        "outcome_text": _OUTCOME_TEXT.get(row.outcome, row.outcome),
        "checks": checks,
        "summary": summary,
        "created_at": _iso(row.created_at),
    }


def _visible_projects(db: Session, actor) -> list[MigrationProject]:
    if actor.role == UserRole.ADMIN:
        return list(db.scalars(select(MigrationProject).order_by(MigrationProject.id)))
    candidates = list(db.scalars(select(MigrationProject).order_by(MigrationProject.id)))
    return [p for p in candidates if projects_service.can_view(db, p, actor)]


def build_dashboard(db: Session, actor) -> dict:
    """Aggregated migration-operations view over every project the actor can see."""
    projects = _visible_projects(db, actor)
    rows: list[dict] = []
    passed = failed = warning = unverified = 0
    critical_risks = 0
    backup_totals = {"verified": 0, "unverified": 0, "missing_or_failed": 0, "total": 0}
    rollback_counts = {"ready": 0, "not_ready": 0, "not_assessed": 0}
    incidents: list[dict] = []

    for project in projects:
        risk = loader.project_risk(db, project.id)
        pre = loader.latest_cutover(db, project.id, CutoverPhase.PRE_CUTOVER)
        post = loader.latest_cutover(db, project.id, CutoverPhase.POST_CUTOVER)
        rollback = loader.rollback_dict(loader.latest_rollback(db, project.id))
        resources = loader.resources(db, project.id)
        backups = loader.backups(db, project.id)
        alerts = backup_alerts(resources, backups)
        status = backup_verification_status(resources, backups)
        for key in backup_totals:
            backup_totals[key] += status[key]
        if rollback is None:
            rollback_counts["not_assessed"] += 1
        else:
            rollback_counts["ready" if rollback["status"] == "ready" else "not_ready"] += 1

        for validation in (pre, post):
            if validation is None:
                continue
            for check in validation.checks or []:
                status_value = check.get("status")
                if status_value == "passed":
                    passed += 1
                elif status_value == "failed":
                    failed += 1
                elif status_value == "warning":
                    warning += 1
                elif status_value == "unverified":
                    unverified += 1

        critical_risks += risk["counts"].get("critical", 0)
        pre_outcome = pre.outcome if pre else None
        post_outcome = post.outcome if post else None
        at_risk = (
            pre_outcome in {"no_go", "go_with_conditions"}
            or post_outcome in {"failed", "unverified", "passed_with_warnings"}
            or risk["severity"] in {"high", "critical"}
        )
        if at_risk:
            status_label = "at_risk"
        elif pre_outcome == "go":
            status_label = "ready"
        else:
            status_label = "not_assessed"
        rows.append(
            {
                "project_id": project.id,
                "project_name": project.project_name,
                "status": status_label,
                "pre_cutover_outcome": pre_outcome,
                "post_cutover_outcome": post_outcome,
                "risk_score": risk["score"],
                "risk_severity": risk["severity"],
                "rollback_status": rollback["status"] if rollback else None,
                "backup_alerts": len(alerts),
                "resource_count": len(resources),
            }
        )

        for alert in alerts:
            if alert["severity"] in {"high", "critical"}:
                incidents.append(
                    {
                        "type": "backup_alert",
                        "severity": alert["severity"],
                        "project_id": project.id,
                        "project_name": project.project_name,
                        "message": f"{alert['resource_name']}: {alert['message']}",
                        "when": None,
                    }
                )
        if post is not None and post.outcome in {"failed", "unverified"}:
            incidents.append(
                {
                    "type": "post_cutover_validation",
                    "severity": "high" if post.outcome == "failed" else "medium",
                    "project_id": project.id,
                    "project_name": project.project_name,
                    "message": f"Post-cutover validation outcome: {post.outcome}.",
                    "when": _iso(post.created_at),
                }
            )
        if pre is not None and pre.outcome == "no_go":
            incidents.append(
                {
                    "type": "pre_cutover_no_go",
                    "severity": "high",
                    "project_id": project.id,
                    "project_name": project.project_name,
                    "message": "Pre-cutover validation returned NO-GO.",
                    "when": _iso(pre.created_at),
                }
            )
    incidents.sort(key=lambda item: item["when"] or "", reverse=True)

    audit_rows = list(
        db.scalars(select(AuditLog).order_by(AuditLog.timestamp.desc(), AuditLog.id.desc()).limit(10))
    )
    recent_audit = [
        {
            "id": row.id,
            "action": row.action,
            "entity_type": row.entity_type,
            "entity_id": row.entity_id,
            "project_id": row.project_id,
            "description": row.description,
            "username": row.username,
            "created_at": _iso(row.timestamp),
        }
        for row in audit_rows
    ]

    return {
        "generated_at": _iso(datetime.now(UTC)),
        "metrics": {
            "total_projects": len(rows),
            "ready_migrations": sum(1 for row in rows if row["status"] == "ready"),
            "at_risk_migrations": sum(1 for row in rows if row["status"] == "at_risk"),
            "critical_risks": critical_risks,
            "passed_validation_checks": passed,
            "failed_validation_checks": failed,
            "warning_validation_checks": warning,
            "unverified_validation_checks": unverified,
            "backup_verification": backup_totals,
            "rollback_readiness": rollback_counts,
        },
        "projects": rows,
        "recent_incidents": incidents[:10],
        "recent_audit_activity": recent_audit,
    }


def build_executive_report(db: Session, project: MigrationProject) -> dict:
    resources = loader.resources(db, project.id)
    dependencies = loader.dependencies(db, project.id)
    backups = loader.backups(db, project.id)
    risk = loader.project_risk(db, project.id)
    pre = loader.latest_cutover(db, project.id, CutoverPhase.PRE_CUTOVER)
    post = loader.latest_cutover(db, project.id, CutoverPhase.POST_CUTOVER)
    rollback = loader.rollback_dict(loader.latest_rollback(db, project.id))
    alerts = backup_alerts(resources, backups)
    evidence_rows = list(
        db.scalars(
            select(Evidence)
            .where(Evidence.project_id == project.id)
            .order_by(Evidence.created_at.desc())
        )
    )
    by_type = Counter(_value(r.resource_type) for r in resources)
    by_env = Counter(_value(r.environment) for r in resources)
    by_side = Counter(_value(r.side) for r in resources)
    by_status = Counter(_value(b.status) for b in backups)
    by_category = Counter(_value(e.category) for e in evidence_rows)

    outstanding = [f for f in risk["findings"] if f["severity"] in {"high", "critical"}]
    next_steps: list[str] = []
    for finding in sorted(risk["findings"], key=lambda f: -f["weight"]):
        if finding["remediation"] not in next_steps:
            next_steps.append(finding["remediation"])
    if pre is not None and pre.outcome == "no_go":
        next_steps.append("Resolve failed pre-cutover checks and re-run the pre-cutover validation.")
    if post is not None and post.outcome in {"failed", "unverified"}:
        next_steps.append("Re-verify the failed or unverified post-cutover checks before sign-off.")

    return {
        "project": {
            "id": project.id,
            "project_name": project.project_name,
            "status": _value(project.status),
            "source_environment": project.source_environment,
            "target_environment": project.target_environment,
            "application_name": project.application_name,
            "generated_at": _iso(datetime.now(UTC)),
        },
        "overview": {
            "total_resources": len(resources),
            "simulated_resources": sum(1 for r in resources if r.is_simulated),
            "by_side": dict(by_side),
            "by_type": dict(by_type),
            "by_environment": dict(by_env),
            "dependencies": len(dependencies),
        },
        "risk_assessment": risk,
        "pre_cutover": _validation_dict(pre),
        "post_cutover": _validation_dict(post),
        "backup_verification": {
            "total": len(backups),
            "by_status": dict(by_status),
            "verification_status": backup_verification_status(resources, backups),
            "alerts": alerts,
        },
        "rollback_readiness": None
        if rollback is None
        else {
            "status": rollback["status"],
            "checks": rollback["checks"],
            "missing": rollback["missing"],
            "notes": rollback["notes"],
            "created_at": _iso(rollback["created_at"]),
        },
        "evidence_summary": {
            "count": len(evidence_rows),
            "by_category": dict(by_category),
            "latest": [
                {
                    "file_name": e.file_name,
                    "category": _value(e.category),
                    "checksum": e.checksum,
                    "created_at": _iso(e.created_at),
                }
                for e in evidence_rows[:5]
            ],
        },
        "outstanding_risks": outstanding,
        "recommended_next_steps": next_steps,
        "disclaimer": (
            "Records marked is_simulated=true are SIMULATED demonstration data, not customer data."
        ),
    }


def report_to_csv(report: dict) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["section", "item", "value"])
    project = report["project"]
    for key in ("id", "project_name", "status", "application_name"):
        writer.writerow(["project", key, project.get(key)])
    for key, value in report["overview"].items():
        writer.writerow(["infrastructure_inventory", key, value])
    risk = report["risk_assessment"]
    writer.writerow(["risk_assessment", "score", risk["score"]])
    writer.writerow(["risk_assessment", "severity", risk["severity"]])
    for finding in risk["findings"]:
        writer.writerow(
            ["risk_finding", finding["code"], f"{finding['severity']}: {finding['explanation']}"]
        )
    for phase_key in ("pre_cutover", "post_cutover"):
        phase = report[phase_key]
        if phase is None:
            writer.writerow([phase_key, "outcome", "not_run"])
            continue
        writer.writerow([phase_key, "outcome", phase["outcome"]])
        for check in phase["checks"]:
            writer.writerow([f"{phase_key}_check", check["code"], f"{check['status']}: {check['detail']}"])
    writer.writerow(["backup_verification", "total", report["backup_verification"]["total"]])
    for alert in report["backup_verification"]["alerts"]:
        writer.writerow(["backup_alert", alert["resource_name"], f"{alert['code']}: {alert['message']}"])
    rollback = report["rollback_readiness"]
    writer.writerow(["rollback_readiness", "status", rollback["status"] if rollback else "not_assessed"])
    writer.writerow(["evidence", "count", report["evidence_summary"]["count"]])
    for step in report["recommended_next_steps"]:
        writer.writerow(["recommended_next_step", "", step])
    return buffer.getvalue()


def report_to_pdf(report: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    buffer = io.BytesIO()
    styles = getSampleStyleSheet()
    heading = styles["Heading2"]
    body = styles["BodyText"]
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=1.6 * cm,
        rightMargin=1.6 * cm,
        topMargin=1.5 * cm,
        bottomMargin=1.5 * cm,
        title=f"TransitionProof Executive Migration Report - {report['project']['project_name']}",
        author="TransitionProof",
    )
    story: list = []

    def para(text: str, style=body) -> None:
        story.append(Paragraph(escape(str(text)), style))

    def kv_table(rows: list[tuple[str, str]]) -> None:
        table = Table(
            [[Paragraph(escape(str(k)), body), Paragraph(escape(str(v)), body)] for k, v in rows],
            colWidths=[5.0 * cm, 12.4 * cm],
        )
        table.setStyle(
            TableStyle(
                [
                    ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cccccc")),
                    ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f2f4f7")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        story.append(table)
        story.append(Spacer(1, 0.3 * cm))

    project = report["project"]
    para("TransitionProof — Executive Migration Report", styles["Title"])
    para(
        f"Migration project: {project['project_name']}    Generated: {project['generated_at']}",
    )
    para(report["disclaimer"])
    story.append(Spacer(1, 0.4 * cm))

    para("1. Migration overview", heading)
    overview = report["overview"]
    kv_table(
        [
            ("Application", project.get("application_name") or "n/a"),
            ("Source environment", project["source_environment"]),
            ("Target environment", project["target_environment"]),
            ("Resources inventoried", f"{overview['total_resources']} ({overview['simulated_resources']} simulated)"),
            ("Dependencies recorded", str(overview["dependencies"])),
            ("By side", str(overview["by_side"])),
            ("By type", str(overview["by_type"])),
            ("By environment", str(overview["by_environment"])),
        ]
    )

    para("2. Migration risk assessment", heading)
    risk = report["risk_assessment"]
    kv_table([("Risk score", f"{risk['score']} / 100"), ("Overall severity", risk["severity"])])
    for finding in risk["findings"]:
        para(
            f"[{finding['severity'].upper()}] {finding['title']} — {finding['explanation']} "
            f"Remediation: {finding['remediation']}"
        )
        story.append(Spacer(1, 0.15 * cm))

    for number, (key, label) in enumerate(
        (("pre_cutover", "3. Pre-cutover validation"), ("post_cutover", "4. Post-cutover validation")),
        start=3,
    ):
        para(label, heading)
        phase = report[key]
        if phase is None:
            para("Not run yet.")
            continue
        para(f"Outcome: {phase['outcome_text']}  |  {phase['summary']}")
        for check in phase["checks"]:
            para(f"{check['status'].upper():<10} {check['title']}: {check['detail']}")
        story.append(Spacer(1, 0.3 * cm))

    para("5. Backup verification", heading)
    backup = report["backup_verification"]
    kv_table(
        [
            ("Backup records", str(backup["total"])),
            ("By status", str(backup["by_status"])),
            ("Verification", str(backup["verification_status"])),
            ("Open alerts", str(len(backup["alerts"]))),
        ]
    )

    para("6. Rollback readiness", heading)
    rollback = report["rollback_readiness"]
    if rollback is None:
        para("Not assessed yet.")
    else:
        kv_table([("Status", rollback["status"]), ("Missing items", ", ".join(rollback["missing"]) or "none")])

    para("7. Evidence summary", heading)
    evidence = report["evidence_summary"]
    kv_table([("Evidence items", str(evidence["count"])), ("By category", str(evidence["by_category"]))])
    for item in evidence["latest"]:
        para(f"{item['file_name']} ({item['category']}) sha256={item['checksum'][:16]}…")

    para("8. Outstanding risks", heading)
    if report["outstanding_risks"]:
        for finding in report["outstanding_risks"]:
            para(f"[{finding['severity'].upper()}] {finding['title']}: {finding['explanation']}")
    else:
        para("No high or critical risks are outstanding.")

    para("9. Recommended next steps", heading)
    if report["recommended_next_steps"]:
        for index, step in enumerate(report["recommended_next_steps"], start=1):
            para(f"{index}. {step}")
    else:
        para("No remediation is recommended by the rules.")

    doc.build(story)
    return buffer.getvalue()


def side_enum_values() -> set[str]:
    """Allowed side values (used by tests and the CSV exporter)."""
    return {member.value for member in ResourceSide}


def environment_values() -> set[str]:
    return {member.value for member in EnvironmentClass}
