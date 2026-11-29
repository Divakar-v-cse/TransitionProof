"""Audit history and report endpoints (Phase 12).

Audit rows are read-only here: there is no PUT or DELETE for a log entry, because an
audit trail you can edit proves nothing. Reports are likewise immutable - generating
again creates a new row with a new checksum.

KANNADA: ಆಡಿಟ್ ದಾಖಲೆಗಳನ್ನು ಓದಬಹುದು, ಬದಲಾಯಿಸಲಾಗದು. ಹೊಸ report ಬೇಕಾದರೆ ಹೊಸ ಸಾಲು ಸೃಷ್ಟಿಯಾಗುತ್ತದೆ.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Path, Query, Response, status
from sqlalchemy.orm import Session

from app.api.responses import PROTECTED_RESPONSES
from app.core.deps import CurrentUser, EngineerUser
from app.db.session import get_db
from app.schemas.audit import (
    AuditLogList,
    ReportGenerate,
    ReportList,
    ReportRead,
)
from app.services import audit as audit_service
from app.services import projects as project_service
from app.services import reports as report_service

router = APIRouter(tags=["audit and reports"], responses=PROTECTED_RESPONSES)


@router.get(
    "/projects/{project_id}/audit-logs",
    response_model=AuditLogList,
    summary="Page through a project's audit history",
)
def list_audit_logs(
    actor: CurrentUser,
    db: Session = Depends(get_db),
    project_id: int = Path(ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    action: str | None = Query(default=None, max_length=60),
    since: datetime | None = Query(default=None, alias="from"),
    until: datetime | None = Query(default=None, alias="to"),
) -> AuditLogList:
    # Authorising the project first is what prevents one project's history leaking to
    # someone who can see a different one.
    project_service.get_project_for_view(db, project_id, actor)
    items, total = audit_service.list_audit_logs(
        db, project_id=project_id, limit=limit, offset=offset, action=action, since=since, until=until
    )
    return AuditLogList(items=items, total=total, limit=limit, offset=offset)


@router.get(
    "/projects/{project_id}/reports",
    response_model=ReportList,
    summary="List generated reports",
)
def list_reports(
    actor: CurrentUser,
    db: Session = Depends(get_db),
    project_id: int = Path(ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> ReportList:
    project_service.get_project_for_view(db, project_id, actor)
    items, total = report_service.list_reports(db, project_id=project_id, limit=limit, offset=offset)
    return ReportList(items=items, total=total, limit=limit, offset=offset)


@router.post(
    "/projects/{project_id}/reports/generate",
    response_model=ReportRead,
    status_code=status.HTTP_201_CREATED,
    summary="Render a new report from current project records",
)
def generate_report(
    payload: ReportGenerate,
    actor: EngineerUser,
    db: Session = Depends(get_db),
    project_id: int = Path(ge=1),
) -> ReportRead:
    project = project_service.get_project_for_edit(db, project_id, actor)
    report = report_service.generate_report(
        db,
        project=project,
        actor=actor,
        report_format=payload.report_format,
        title=payload.title,
    )
    audit_service.record(
        db,
        action="report.generated",
        actor=actor,
        project_id=project_id,
        entity_type="report",
        entity_id=report.id,
        description=f"{payload.report_format.value.upper()} report '{report.title}' generated.",
        payload={"format": payload.report_format.value, "size_bytes": report.size_bytes},
        commit=True,
    )
    return ReportRead.model_validate(report)


@router.get(
    "/reports/{report_id}",
    response_model=ReportRead,
    summary="Metadata for one report",
)
def get_report(
    actor: CurrentUser,
    db: Session = Depends(get_db),
    report_id: int = Path(ge=1),
) -> ReportRead:
    report = report_service.get_report(db, report_id)
    if report is None:
        from app.core.errors import NotFoundError

        raise NotFoundError("No report with that id.", code="report_not_found")
    project_service.get_project_for_view(db, report.project_id, actor)
    return ReportRead.model_validate(report)


@router.get(
    "/reports/{report_id}/download",
    summary="Download the stored report bytes",
    response_class=Response,
)
def download_report(
    actor: CurrentUser,
    db: Session = Depends(get_db),
    report_id: int = Path(ge=1),
) -> Response:
    report = report_service.get_report(db, report_id)
    if report is None:
        from app.core.errors import NotFoundError

        raise NotFoundError("No report with that id.", code="report_not_found")
    project_service.get_project_for_view(db, report.project_id, actor)
    audit_service.record(
        db,
        action="report.downloaded",
        actor=actor,
        project_id=report.project_id,
        entity_type="report",
        entity_id=report.id,
        description=f"Report '{report.title}' downloaded.",
        commit=True,
    )
    return Response(
        content=report.content,
        media_type=report_service.MIME.get(report.report_format, "application/octet-stream"),
        headers={
            "Content-Disposition": f'attachment; filename="{report.file_name}"',
            "X-Report-Checksum": report.checksum,
        },
    )
