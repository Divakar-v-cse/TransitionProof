"""Report generation (Phase 12).

A report is a *snapshot*: it reads the current rows once and renders them. Nothing here
recomputes readiness - the stored assessment is quoted as stored, so a report generated
today still matches the number that was on screen when it was generated.

Three formats, one snapshot: PDF for humans, CSV for spreadsheets, JSON for machines.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.assessment_enums import VerificationStatus
from app.core.logging import get_logger
from app.core.time import utcnow
from app.models.audit import AuditLog, Report
from app.models.configuration import DriftRecord
from app.models.evidence import Evidence
from app.models.project import MigrationProject
from app.models.readiness import ReadinessAssessment
from app.models.risk import Risk
from app.models.user import User
from app.models.verification import Verification
from app.schemas.audit import ReportFormat

logger = get_logger(__name__)

MIME = {"pdf": "application/pdf", "csv": "text/csv", "json": "application/json"}


def _count(db: Session, model: Any, *filters: Any) -> int:
    return db.scalar(select(func.count()).select_from(model).where(*filters)) or 0


def _grouped(db: Session, model: Any, column: Any, project_id: int) -> dict[str, int]:
    rows = db.execute(
        select(column, func.count()).where(model.project_id == project_id).group_by(column)
    ).all()
    result: dict[str, int] = {}
    for key, count in rows:
        label = key.value if hasattr(key, "value") else str(key)
        result[label] = count
    return result


def build_snapshot(db: Session, project: MigrationProject) -> dict[str, Any]:
    """Everything a reader needs, read once, in a stable order."""
    latest = db.scalars(
        select(ReadinessAssessment)
        .where(ReadinessAssessment.project_id == project.id)
        .order_by(ReadinessAssessment.created_at.desc(), ReadinessAssessment.id.desc())
        .limit(1)
    ).first()

    passed = _count(
        db,
        Verification,
        Verification.project_id == project.id,
        Verification.status == VerificationStatus.PASSED,
    )
    total_checks = _count(db, Verification, Verification.project_id == project.id)

    return {
        "project": {
            "id": project.id,
            "project_name": project.project_name,
            "status": project.status.value if hasattr(project.status, "value") else str(project.status),
            "description": project.description,
            "source_environment": project.source_environment,
            "target_environment": project.target_environment,
            "cloud_provider": project.cloud_provider,
            "database_type": project.database_type,
            "application_name": project.application_name,
            "owner_id": project.owner_id,
            "created_at": project.created_at.isoformat() if project.created_at else None,
        },
        "evidence": {
            "total": _count(db, Evidence, Evidence.project_id == project.id),
            "by_category": _grouped(db, Evidence, Evidence.category, project.id),
        },
        "verifications": {
            "total": total_checks,
            "passed": passed,
            "pass_rate_pct": round(passed / total_checks * 100, 2) if total_checks else None,
            "by_status": _grouped(db, Verification, Verification.status, project.id),
        },
        "drift": {
            "total": _count(db, DriftRecord, DriftRecord.project_id == project.id),
            "by_severity": _grouped(db, DriftRecord, DriftRecord.severity, project.id),
            "by_status": _grouped(db, DriftRecord, DriftRecord.status, project.id),
        },
        "risks": {
            "total": _count(db, Risk, Risk.project_id == project.id),
            "by_level": _grouped(db, Risk, Risk.risk_level, project.id),
            "by_status": _grouped(db, Risk, Risk.status, project.id),
        },
        "readiness": {
            "assessed": latest is not None,
            "overall_score": latest.overall_score if latest else None,
            "readiness_level": (
                latest.readiness_level.value if latest and hasattr(latest.readiness_level, "value")
                else (str(latest.readiness_level) if latest else None)
            ),
            "blocking_reasons": latest.blocking_reasons if latest else [],
            "assessed_at": latest.created_at.isoformat() if latest and latest.created_at else None,
        },
        "audit": {"events": _count(db, AuditLog, AuditLog.project_id == project.id)},
        "generated_at": utcnow().isoformat(),
    }


def _render_json(snapshot: dict[str, Any]) -> bytes:
    return json.dumps(snapshot, indent=2, sort_keys=True, default=str).encode("utf-8")


def _render_csv(snapshot: dict[str, Any]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["section", "key", "value"])
    for section, content in snapshot.items():
        if isinstance(content, dict):
            for key, value in content.items():
                if isinstance(value, dict):
                    for inner, inner_value in value.items():
                        writer.writerow([section, f"{key}.{inner}", inner_value])
                elif isinstance(value, list):
                    writer.writerow([section, key, "; ".join(str(item) for item in value) or "-"])
                else:
                    writer.writerow([section, key, value])
        else:
            writer.writerow([section, "-", content])
    return buffer.getvalue().encode("utf-8")


def _render_pdf(snapshot: dict[str, Any], title: str) -> bytes:
    """Rendered with reportlab. Imported lazily so the API starts without it installed."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    buffer = io.BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        title=title,
        author="TransitionProof",
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
    )

    story: list[Any] = [Paragraph(title, styles["Title"]), Spacer(1, 6)]
    story.append(
        Paragraph(
            "Generated by TransitionProof from stored project records. "
            "Readiness is quoted from the stored assessment and is not recomputed here.",
            styles["Italic"],
        )
    )
    story.append(Spacer(1, 10))

    for section, content in snapshot.items():
        if not isinstance(content, dict):
            continue
        rows: list[list[str]] = [["Field", "Value"]]
        for key, value in content.items():
            if isinstance(value, dict):
                value = ", ".join(f"{inner}={inner_value}" for inner, inner_value in value.items()) or "-"
            elif isinstance(value, list):
                value = "; ".join(str(item) for item in value) or "-"
            rows.append([key.replace("_", " "), str(value)])
        table = Table(rows, colWidths=[52 * mm, 110 * mm], repeatRows=1, hAlign="LEFT")
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2f7")),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(Paragraph(section.replace("_", " ").title(), styles["Heading2"]))
        story.append(table)
        story.append(Spacer(1, 10))

    document.build(story)
    return buffer.getvalue()


def render(snapshot: dict[str, Any], report_format: ReportFormat, title: str) -> bytes:
    if report_format is ReportFormat.JSON:
        return _render_json(snapshot)
    if report_format is ReportFormat.CSV:
        return _render_csv(snapshot)
    return _render_pdf(snapshot, title)


def _slug(value: str) -> str:
    cleaned = "".join(char if char.isalnum() else "-" for char in value.lower())
    while "--" in cleaned:
        cleaned = cleaned.replace("--", "-")
    return cleaned.strip("-")[:60] or "project"


def generate_report(
    db: Session,
    *,
    project: MigrationProject,
    actor: User,
    report_format: ReportFormat,
    title: str | None = None,
) -> Report:
    snapshot = build_snapshot(db, project)
    stamp = utcnow().strftime("%Y%m%d-%H%M%S")
    resolved_title = title or f"{project.project_name} migration report"
    content = render(snapshot, report_format, resolved_title)
    report = Report(
        project_id=project.id,
        title=resolved_title,
        report_format=report_format.value,
        file_name=f"{_slug(project.project_name)}-{stamp}.{report_format.value}",
        content=content,
        checksum=hashlib.sha256(content).hexdigest(),
        size_bytes=len(content),
        generated_by=actor.id,
        generated_by_username=actor.username,
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    logger.info(
        "report_generated id=%s project_id=%s format=%s bytes=%s",
        report.id, project.id, report_format.value, report.size_bytes,
    )
    return report


def list_reports(
    db: Session, *, project_id: int, limit: int = 20, offset: int = 0
) -> tuple[list[Report], int]:
    page = (
        select(Report)
        .where(Report.project_id == project_id)
        .order_by(Report.created_at.desc(), Report.id.desc())
        .limit(limit)
        .offset(offset)
    )
    total = db.scalar(select(func.count()).select_from(Report).where(Report.project_id == project_id)) or 0
    return list(db.scalars(page).all()), total


def get_report(db: Session, report_id: int) -> Report | None:
    return db.get(Report, report_id)
