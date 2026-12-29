"""Advanced assurance API: dependency intelligence, predictive failure detection, alert
correlation, DR simulator, security assessment, cost optimisation, troubleshooting
recommendations and the migration confidence score.

Nothing in this router executes a command on a server, changes a cloud resource or
performs a recovery action. Predictions are labelled as estimates.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.responses import PROTECTED_RESPONSES
from app.core.deps import CurrentUser, EngineerUser
from app.core.errors import NotFoundError
from app.core.time import utcnow
from app.db.session import get_db
from app.migration import advanced, loader, validation
from app.models.advanced import Alert, DrTestRun, Incident, ResourceMetric, SecurityAssessment
from app.services import audit as audit_service
from app.services import projects as projects_service

router = APIRouter(tags=["advanced-assurance"], responses=PROTECTED_RESPONSES)

READ_NOT_FOUND = {404: {"description": "No such project or resource, or no access to it."}}
WRITE_RESPONSES = {
    403: {"description": "Read-only access."},
    404: {"description": "No such project or resource, or no access to it."},
}
ALLOWED_METRICS = set(advanced.METRIC_THRESHOLDS)
ALLOWED_SEVERITIES = {"low", "medium", "high", "critical"}


# --------------------------------------------------------------------------- request models
class MetricSampleIn(BaseModel):
    resource_id: int = Field(ge=1)
    metric: Literal["cpu_percent", "memory_percent", "disk_percent", "availability_percent"]
    value: float = Field(ge=0, le=100)
    sampled_at: datetime | None = None
    is_simulated: bool = False


class MetricsIngest(BaseModel):
    samples: list[MetricSampleIn] = Field(min_length=1, max_length=5000)


class AlertIn(BaseModel):
    resource_id: int | None = Field(default=None, ge=1)
    alert_type: str = Field(min_length=1, max_length=40)
    severity: Literal["low", "medium", "high", "critical"] = "medium"
    message: str = Field(min_length=1, max_length=2000)
    source: str = Field(default="monitoring", max_length=30)
    occurred_at: datetime | None = None
    is_simulated: bool = False


class AlertsIngest(BaseModel):
    alerts: list[AlertIn] = Field(min_length=1, max_length=1000)


class FailureSimulation(BaseModel):
    resource_id: int = Field(ge=1)


class DrStepIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    duration_minutes: float = Field(ge=0, le=100000)
    verified: bool = False


class DrSimulationIn(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    failure_resource_id: int | None = Field(default=None, ge=1)
    rto_target_minutes: float = Field(gt=0, le=100000)
    rpo_target_minutes: float = Field(gt=0, le=100000)
    measured_rto_minutes: float | None = Field(default=None, ge=0, le=100000)
    measured_rpo_minutes: float | None = Field(default=None, ge=0, le=100000)
    steps: list[DrStepIn] = Field(default_factory=list, max_length=50)
    notes: str | None = Field(default=None, max_length=2000)
    is_simulated: bool = True


class CostPricing(BaseModel):
    cpu_core_month_usd: float | None = Field(default=None, ge=0, le=10000)
    ram_gb_month_usd: float | None = Field(default=None, ge=0, le=10000)
    storage_gb_month_usd: float | None = Field(default=None, ge=0, le=1000)
    target_utilization_percent: float | None = Field(default=None, ge=1, le=100)
    overprovision_threshold_percent: float | None = Field(default=None, ge=1, le=100)


class CostAnalysisRequest(BaseModel):
    pricing: CostPricing | None = None


class ApprovalRequest(BaseModel):
    step_order: int = Field(ge=1)
    decision: Literal["approved", "rejected"]
    notes: str | None = Field(default=None, max_length=1000)


class IncidentStatusUpdate(BaseModel):
    status: Literal["open", "acknowledged", "resolved"]


# --------------------------------------------------------------------------- helpers
def _value(item: object) -> str:
    return item.value if hasattr(item, "value") else str(item)


def _iso(moment: datetime | None) -> str | None:
    return moment.isoformat() if moment else None


def _alert_dict(alert: Alert) -> dict:
    return {
        "id": alert.id,
        "project_id": alert.project_id,
        "resource_id": alert.resource_id,
        "alert_type": alert.alert_type,
        "severity": alert.severity,
        "message": alert.message,
        "source": alert.source,
        "occurred_at": _iso(alert.occurred_at),
        "is_simulated": alert.is_simulated,
        "incident_id": alert.incident_id,
        "is_duplicate": alert.is_duplicate,
    }


def _incident_dict(incident: Incident) -> dict:
    return {
        "id": incident.id,
        "project_id": incident.project_id,
        "title": incident.title,
        "severity": incident.severity,
        "priority_score": incident.priority_score,
        "business_impact": incident.business_impact,
        "status": incident.status,
        "alert_count": incident.alert_count,
        "unique_alert_count": incident.unique_alert_count,
        "duplicate_alert_count": incident.alert_count - incident.unique_alert_count,
        "first_seen_at": _iso(incident.first_seen_at),
        "last_seen_at": _iso(incident.last_seen_at),
    }


def _dr_dict(run: DrTestRun) -> dict:
    return {
        "id": run.id,
        "project_id": run.project_id,
        "name": run.name,
        "failure_resource_id": run.failure_resource_id,
        "failure_resource_name": run.failure_resource_name,
        "rto_target_minutes": run.rto_target_minutes,
        "rpo_target_minutes": run.rpo_target_minutes,
        "measured_rto_minutes": run.measured_rto_minutes,
        "measured_rpo_minutes": run.measured_rpo_minutes,
        "outcome": run.outcome,
        "steps": run.steps,
        "checks": run.checks,
        "notes": run.notes,
        "is_simulated": run.is_simulated,
        "created_at": _iso(run.created_at),
        "executed_actions": [],
        "note": "Simulation record only. No recovery action was executed on any system.",
    }


def _audit(db: Session, action: str, actor, project_id: int, entity_type: str, entity_id: int | None, description: str) -> None:
    audit_service.record(
        db, action=action, actor=actor, project_id=project_id, entity_type=entity_type,
        entity_id=entity_id, description=description, commit=True,
    )


def _metrics(db: Session, project_id: int) -> list[ResourceMetric]:
    return list(db.scalars(select(ResourceMetric).where(ResourceMetric.project_id == project_id)))


def _incident(db: Session, incident_id: int, actor, *, edit: bool = False) -> Incident:
    incident = db.get(Incident, incident_id)
    if incident is None:
        raise NotFoundError("Incident not found.")
    if edit:
        projects_service.get_project_for_edit(db, incident.project_id, actor)
    else:
        projects_service.get_project_for_view(db, incident.project_id, actor)
    return incident


# --------------------------------------------------------------------------- 1. dependency intelligence
@router.get("/projects/{project_id}/dependency-intelligence", summary="Dependency graph with critical components", responses=READ_NOT_FOUND)
def dependency_intelligence(actor: CurrentUser, project_id: int = Path(ge=1), db: Session = Depends(get_db)) -> dict:
    project = projects_service.get_project_for_view(db, project_id, actor)
    return advanced.dependency_intelligence(loader.resources(db, project.id), loader.dependencies(db, project.id))


@router.post("/projects/{project_id}/dependency-intelligence/simulate-failure", summary="Impact analysis if a resource fails (read-only)", responses=READ_NOT_FOUND)
def simulate_failure(actor: CurrentUser, payload: FailureSimulation, project_id: int = Path(ge=1), db: Session = Depends(get_db)) -> dict:
    project = projects_service.get_project_for_view(db, project_id, actor)
    resources = loader.resources(db, project.id)
    if not any(r.id == payload.resource_id for r in resources):
        raise HTTPException(status_code=422, detail="resource_id must belong to this project.")
    result = advanced.simulate_failure(resources, loader.dependencies(db, project.id), payload.resource_id)
    result["executed_actions"] = []
    result["note"] = "Read-only planning simulation. Nothing was changed or stopped."
    return result


# --------------------------------------------------------------------------- 2. predictive failure detection
@router.post("/projects/{project_id}/metrics", status_code=status.HTTP_201_CREATED, summary="Ingest metric samples", responses=WRITE_RESPONSES)
def ingest_metrics(actor: EngineerUser, payload: MetricsIngest, project_id: int = Path(ge=1), db: Session = Depends(get_db)) -> dict:
    project = projects_service.get_project_for_edit(db, project_id, actor)
    known = {r.id for r in loader.resources(db, project.id)}
    for index, sample in enumerate(payload.samples):
        if sample.resource_id not in known:
            raise HTTPException(status_code=422, detail=f"sample {index}: resource_id does not belong to this project.")
    now = utcnow()
    for sample in payload.samples:
        db.add(ResourceMetric(project_id=project.id, resource_id=sample.resource_id, metric=sample.metric,
                              value=sample.value, sampled_at=sample.sampled_at or now, is_simulated=sample.is_simulated))
    db.commit()
    return {"ingested": len(payload.samples), "project_id": project.id}


@router.get("/projects/{project_id}/predictions", summary="Statistical capacity and availability risk predictions", responses=READ_NOT_FOUND)
def predictions(actor: CurrentUser, project_id: int = Path(ge=1), db: Session = Depends(get_db)) -> dict:
    project = projects_service.get_project_for_view(db, project_id, actor)
    return advanced.predict_failures(loader.resources(db, project.id), _metrics(db, project.id))


# --------------------------------------------------------------------------- 3. alert correlation
@router.post("/projects/{project_id}/alerts", status_code=status.HTTP_201_CREATED, summary="Record alerts (history is never deleted)", responses=WRITE_RESPONSES)
def ingest_alerts(actor: EngineerUser, payload: AlertsIngest, project_id: int = Path(ge=1), db: Session = Depends(get_db)) -> dict:
    project = projects_service.get_project_for_edit(db, project_id, actor)
    known = {r.id for r in loader.resources(db, project.id)}
    now = utcnow()
    for index, item in enumerate(payload.alerts):
        if item.resource_id is not None and item.resource_id not in known:
            raise HTTPException(status_code=422, detail=f"alert {index}: resource_id does not belong to this project.")
        db.add(Alert(project_id=project.id, resource_id=item.resource_id, alert_type=item.alert_type,
                     severity=item.severity, message=item.message, source=item.source,
                     occurred_at=item.occurred_at or now, is_simulated=item.is_simulated))
    db.commit()
    return {"ingested": len(payload.alerts), "project_id": project.id}


@router.post("/projects/{project_id}/alerts/correlate", summary="Group unlinked alerts into incidents and flag duplicates", responses=WRITE_RESPONSES)
def correlate(actor: EngineerUser, project_id: int = Path(ge=1), db: Session = Depends(get_db)) -> dict:
    project = projects_service.get_project_for_edit(db, project_id, actor)
    result = advanced.correlate_alerts(db, project.id, loader.resources(db, project.id), loader.dependencies(db, project.id))
    _audit(db, "alerts.correlated", actor, project.id, "incident", None,
           f"Correlation: {result['alerts_processed']} alerts, {result['incidents_created']} new incident(s), {result['duplicates_flagged']} duplicate(s).")
    return result


@router.get("/projects/{project_id}/alerts", summary="Original alert history", responses=READ_NOT_FOUND)
def list_alerts(actor: CurrentUser, project_id: int = Path(ge=1), incident_id: int | None = Query(default=None),
                limit: int = Query(default=200, ge=1, le=1000), db: Session = Depends(get_db)) -> dict:
    project = projects_service.get_project_for_view(db, project_id, actor)
    statement = select(Alert).where(Alert.project_id == project.id)
    if incident_id is not None:
        statement = statement.where(Alert.incident_id == incident_id)
    rows = list(db.scalars(statement.order_by(Alert.occurred_at.desc(), Alert.id.desc()).limit(limit)))
    return {"total": len(rows), "items": [_alert_dict(a) for a in rows]}


@router.get("/projects/{project_id}/incidents", summary="Correlated incidents ordered by priority", responses=READ_NOT_FOUND)
def list_incidents(actor: CurrentUser, project_id: int = Path(ge=1), status_filter: Literal["open", "acknowledged", "resolved"] | None = Query(default=None, alias="status"),
                   db: Session = Depends(get_db)) -> dict:
    project = projects_service.get_project_for_view(db, project_id, actor)
    statement = select(Incident).where(Incident.project_id == project.id)
    if status_filter is not None:
        statement = statement.where(Incident.status == status_filter)
    rows = list(db.scalars(statement.order_by(Incident.priority_score.desc(), Incident.id.desc())))
    return {"total": len(rows), "items": [_incident_dict(i) for i in rows]}


@router.get("/incidents/{incident_id}", summary="Incident with its alerts", responses=READ_NOT_FOUND)
def get_incident(actor: CurrentUser, incident_id: int = Path(ge=1), db: Session = Depends(get_db)) -> dict:
    incident = _incident(db, incident_id, actor)
    alerts = list(db.scalars(select(Alert).where(Alert.incident_id == incident.id).order_by(Alert.occurred_at, Alert.id)))
    payload = _incident_dict(incident)
    payload["alerts"] = [_alert_dict(a) for a in alerts]
    return payload


@router.patch("/incidents/{incident_id}/status", summary="Update incident status", responses=WRITE_RESPONSES)
def update_incident_status(actor: EngineerUser, payload: IncidentStatusUpdate, incident_id: int = Path(ge=1), db: Session = Depends(get_db)) -> dict:
    incident = _incident(db, incident_id, actor, edit=True)
    incident.status = payload.status
    db.commit()
    db.refresh(incident)
    _audit(db, "incident.status_changed", actor, incident.project_id, "incident", incident.id, f"Incident status set to {payload.status}.")
    return _incident_dict(incident)


# --------------------------------------------------------------------------- 4. DR simulator
@router.post("/projects/{project_id}/dr-simulations", status_code=status.HTTP_201_CREATED, summary="Run a simulated DR test (no system changes)", responses=WRITE_RESPONSES)
def run_dr_simulation(actor: EngineerUser, payload: DrSimulationIn, project_id: int = Path(ge=1), db: Session = Depends(get_db)) -> dict:
    project = projects_service.get_project_for_edit(db, project_id, actor)
    failure_name = None
    if payload.failure_resource_id is not None:
        resource = next((r for r in loader.resources(db, project.id) if r.id == payload.failure_resource_id), None)
        if resource is None:
            raise HTTPException(status_code=422, detail="failure_resource_id must belong to this project.")
        failure_name = resource.name
    result = advanced.simulate_dr(payload)
    run = DrTestRun(project_id=project.id, name=payload.name, failure_resource_id=payload.failure_resource_id,
                    failure_resource_name=failure_name, rto_target_minutes=result["rto_target_minutes"],
                    rpo_target_minutes=result["rpo_target_minutes"], measured_rto_minutes=result["measured_rto_minutes"],
                    measured_rpo_minutes=result["measured_rpo_minutes"], outcome=result["outcome"],
                    steps=result["steps"], checks=result["checks"], notes=payload.notes,
                    is_simulated=payload.is_simulated, created_by=actor.id)
    db.add(run)
    db.commit()
    db.refresh(run)
    _audit(db, "dr.simulation_recorded", actor, project.id, "dr_test_run", run.id, f"DR simulation '{run.name}' outcome: {run.outcome}.")
    return _dr_dict(run)


@router.get("/projects/{project_id}/dr-simulations", summary="DR simulation history", responses=READ_NOT_FOUND)
def list_dr_simulations(actor: CurrentUser, project_id: int = Path(ge=1), db: Session = Depends(get_db)) -> dict:
    project = projects_service.get_project_for_view(db, project_id, actor)
    rows = list(db.scalars(select(DrTestRun).where(DrTestRun.project_id == project.id).order_by(DrTestRun.created_at.desc(), DrTestRun.id.desc())))
    return {"total": len(rows), "items": [_dr_dict(r) for r in rows]}


# --------------------------------------------------------------------------- 5. security assessment
@router.post("/projects/{project_id}/security-assessment", status_code=status.HTTP_201_CREATED, summary="Run a security and compliance assessment", responses=WRITE_RESPONSES)
def run_security_assessment(actor: EngineerUser, project_id: int = Path(ge=1), db: Session = Depends(get_db)) -> dict:
    project = projects_service.get_project_for_edit(db, project_id, actor)
    result = advanced.evaluate_security(loader.resources(db, project.id), loader.backups(db, project.id),
                                       loader.evidence_count(db, project.id), loader.rollback_dict(loader.latest_rollback(db, project.id)))
    row = SecurityAssessment(project_id=project.id, score=result["score"], severity=result["severity"],
                             findings=result["findings"], control_summary=result["control_summary"], created_by=actor.id)
    db.add(row)
    db.commit()
    db.refresh(row)
    _audit(db, "security.assessed", actor, project.id, "security_assessment", row.id, f"Security assessment score {result['score']} ({result['severity']}).")
    return {"id": row.id, "project_id": project.id, "score": row.score, "severity": row.severity,
            "findings": row.findings, "control_summary": row.control_summary,
            "disclaimer": result["disclaimer"], "created_at": _iso(row.created_at)}


@router.get("/projects/{project_id}/security-assessment", summary="Latest security assessment", responses=READ_NOT_FOUND)
def latest_security_assessment(actor: CurrentUser, project_id: int = Path(ge=1), db: Session = Depends(get_db)) -> dict:
    project = projects_service.get_project_for_view(db, project_id, actor)
    row = db.scalars(select(SecurityAssessment).where(SecurityAssessment.project_id == project.id)
                     .order_by(SecurityAssessment.created_at.desc(), SecurityAssessment.id.desc()).limit(1)).first()
    if row is None:
        raise NotFoundError("No security assessment has been recorded for this project yet.")
    return {"id": row.id, "project_id": row.project_id, "score": row.score, "severity": row.severity,
            "findings": row.findings, "control_summary": row.control_summary, "created_at": _iso(row.created_at)}


# --------------------------------------------------------------------------- 6. cost optimisation
@router.post("/projects/{project_id}/cost-analysis", summary="Cost optimisation analysis with configurable pricing", responses=READ_NOT_FOUND)
def cost_analysis(actor: CurrentUser, project_id: int = Path(ge=1), payload: CostAnalysisRequest | None = None,
                  db: Session = Depends(get_db)) -> dict:
    project = projects_service.get_project_for_view(db, project_id, actor)
    resources = loader.resources(db, project.id)
    targets = [r for r in resources if _value(r.side) == "target"]
    analysed = targets or resources
    pricing = payload.pricing.model_dump(exclude_none=True) if payload and payload.pricing else None
    return advanced.analyse_cost(analysed, _metrics(db, project.id), pricing)


# --------------------------------------------------------------------------- 7. troubleshooting assistant
@router.get("/incidents/{incident_id}/troubleshooting", summary="Troubleshooting recommendations for an incident", responses=READ_NOT_FOUND)
def incident_troubleshooting(actor: CurrentUser, incident_id: int = Path(ge=1), db: Session = Depends(get_db)) -> dict:
    incident = _incident(db, incident_id, actor)
    alerts = list(db.scalars(select(Alert).where(Alert.incident_id == incident.id)))
    plan = advanced.troubleshooting_plan([a.alert_type for a in alerts])
    plan["incident_id"] = incident.id
    plan["incident_title"] = incident.title
    return plan


@router.post("/incidents/{incident_id}/troubleshooting/approvals", summary="Record a human approval decision (nothing is executed)", responses=WRITE_RESPONSES)
def record_troubleshooting_approval(actor: EngineerUser, payload: ApprovalRequest, incident_id: int = Path(ge=1), db: Session = Depends(get_db)) -> dict:
    incident = _incident(db, incident_id, actor, edit=True)
    alerts = list(db.scalars(select(Alert).where(Alert.incident_id == incident.id)))
    plan = advanced.troubleshooting_plan([a.alert_type for a in alerts])
    step = next((s for s in plan["plan"] if s["order"] == payload.step_order), None)
    if step is None:
        raise HTTPException(status_code=422, detail="step_order does not match a recommendation in this incident's plan.")
    if step["read_only"]:
        raise HTTPException(status_code=422, detail="Read-only steps do not need approval; approval applies to steps that modify a system.")
    _audit(db, "troubleshooting.approval_recorded", actor, incident.project_id, "incident", incident.id,
           f"Step {step['order']} ({step['action']}) decision: {payload.decision}. Not executed by TransitionProof.")
    return {"recorded": True, "incident_id": incident.id, "step_order": step["order"], "action": step["action"],
            "decision": payload.decision, "executed": False, "notes": payload.notes,
            "note": "Approval recorded for audit. TransitionProof does not execute the command."}


# --------------------------------------------------------------------------- 8. migration confidence score
@router.get("/projects/{project_id}/migration-confidence", summary="Transparent migration confidence score with breakdown", responses=READ_NOT_FOUND)
def migration_confidence(actor: CurrentUser, project_id: int = Path(ge=1), db: Session = Depends(get_db)) -> dict:
    project = projects_service.get_project_for_view(db, project_id, actor)
    risk = loader.project_risk(db, project.id)
    pre = validation.evaluate_pre_cutover(
        loader.resources(db, project.id), loader.dependencies(db, project.id), loader.backups(db, project.id),
        loader.evidence_count(db, project.id), loader.rollback_dict(loader.latest_rollback(db, project.id)), risk,
    )
    result = advanced.confidence_from_checks(pre["checks"], pre["outcome"])
    result["project_id"] = project.id
    result["decision_reason"] = pre["decision_reason"]
    result["risk_severity"] = risk["severity"]
    return result
