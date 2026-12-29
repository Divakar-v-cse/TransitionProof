"""Tests for the advanced assurance capabilities (Phase K): dependency intelligence,
predictive failure detection, alert correlation, DR simulator, security assessment, cost
analysis, troubleshooting assistant and the migration confidence score."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import EvidenceCategory
from app.models.advanced import Alert
from app.models.evidence import Evidence
from app.models.user import User

PROJECTS = "/api/v1/projects"
SHA = hashlib.sha256(b"advanced-backup-artifact").hexdigest()


def _iso(minutes_from_base: int) -> str:
    base = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)
    return (base + timedelta(minutes=minutes_from_base)).isoformat()


def _project(client: TestClient, name: str = "advanced-alpha") -> int:
    response = client.post(
        PROJECTS,
        json={
            "project_name": name,
            "source_environment": "On-Premises VMware",
            "target_environment": "Hybrid Cloud",
            "application_name": "portal.example.com",
            "database_type": "PostgreSQL",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _add(client: TestClient, project_id: int, name: str, rtype: str = "server", side: str = "source", **extra) -> dict:
    body = {"name": name, "resource_type": rtype, "environment": "production", "side": side, **extra}
    response = client.post(f"{PROJECTS}/{project_id}/infrastructure", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _dep(client: TestClient, project_id: int, source_id: int, target_id: int) -> None:
    response = client.post(f"{PROJECTS}/{project_id}/dependencies", json={"source_id": source_id, "target_id": target_id})
    assert response.status_code == 201, response.text


def _backup(client: TestClient, project_id: int, resource_id: int) -> None:
    created = client.post(
        f"{PROJECTS}/{project_id}/backups",
        json={"resource_id": resource_id, "backup_name": "nightly", "status": "valid",
              "checksum_sha256": SHA, "taken_at": datetime.now(UTC).isoformat(), "restore_tested": True},
    )
    assert created.status_code == 201, created.text
    verified = client.post(f"/api/v1/backups/{created.json()['id']}/verify", json={"checksum": SHA})
    assert verified.status_code == 200, verified.text


def _complete_project(client: TestClient, db_session: Session, name: str) -> int:
    pid = _project(client, name)
    _add(client, pid, "srv-01", os_name="Ubuntu 22.04", cpu_cores=4, ram_gb=16, storage_gb=100, encryption_at_rest=True)
    _add(client, pid, "srv-01", side="target", os_name="Ubuntu 22.04", cpu_cores=4, ram_gb=16, storage_gb=100,
         encryption_at_rest=True, network_verified=True, health_status="healthy")
    src_db = _add(client, pid, "db-01", "database", os_name="PostgreSQL 16", cpu_cores=4, ram_gb=16, storage_gb=200, encryption_at_rest=True)
    _add(client, pid, "db-01", "database", side="target", os_name="PostgreSQL 16", cpu_cores=4, ram_gb=16,
         storage_gb=200, encryption_at_rest=True, network_verified=True, health_status="healthy")
    app_src = _add(client, pid, "portal-app", "application")
    app_tgt = _add(client, pid, "portal-app", "application", side="target", encryption_at_rest=True, network_verified=True, health_status="healthy")
    _dep(client, pid, app_src["id"], src_db["id"])
    _dep(client, pid, app_tgt["id"], src_db["id"])
    _backup(client, pid, src_db["id"])
    _backup(client, pid, next(r["id"] for r in client.get(f"{PROJECTS}/{pid}/infrastructure").json()["items"]
                              if r["name"] == "srv-01" and r["side"] == "source"))
    user = db_session.scalars(select(User)).first()
    for index in range(3):
        db_session.add(Evidence(project_id=pid, uploaded_by=user.id, file_name=f"e{index}.txt",
                                storage_key=f"evidence/{pid}/{uuid4().hex}.txt", file_type="text/plain", file_size=8,
                                category=EvidenceCategory.OTHER, checksum=hashlib.sha256(f"{pid}-{index}".encode()).hexdigest()))
    db_session.commit()
    rollback = client.post(f"{PROJECTS}/{pid}/rollback-assessments", json={
        "rollback_plan_documented": True, "previous_configuration_available": True, "backup_available": True,
        "recovery_procedure_documented": True, "dependencies_identified": True, "recovery_verified": True})
    assert rollback.status_code == 201
    return pid


# --------------------------------------------------------------------------- 1. dependency intelligence
def test_dependency_intelligence_and_failure_simulation(engineer_client: TestClient):
    pid = _project(engineer_client)
    web = _add(engineer_client, pid, "web-01", "application")
    app = _add(engineer_client, pid, "app-01", "application")
    db = _add(engineer_client, pid, "db-01", "database", os_name="PostgreSQL 16")
    san = _add(engineer_client, pid, "san-01", "storage")
    _dep(engineer_client, pid, web["id"], app["id"])
    _dep(engineer_client, pid, app["id"], db["id"])
    _dep(engineer_client, pid, db["id"], san["id"])

    intel = engineer_client.get(f"{PROJECTS}/{pid}/dependency-intelligence").json()
    assert intel["node_count"] == 4 and intel["edge_count"] == 3
    top = intel["critical_components"][0]
    assert top["resource_name"] == "san-01" and top["affected_count"] == 3 and top["single_point_of_failure"] is True
    assert intel["cycles"] == []

    sim = engineer_client.post(f"{PROJECTS}/{pid}/dependency-intelligence/simulate-failure", json={"resource_id": san["id"]}).json()
    assert sim["impact_count"] == 3
    assert {item["resource_name"] for item in sim["impacted"]} == {"web-01", "app-01", "db-01"}
    assert sim["severity_estimate"] == "critical"  # a production database is downstream
    assert sim["executed_actions"] == []

    bad = engineer_client.post(f"{PROJECTS}/{pid}/dependency-intelligence/simulate-failure", json={"resource_id": 99999})
    assert bad.status_code == 422


# --------------------------------------------------------------------------- 2. predictive failure detection
def test_metrics_and_statistical_predictions(engineer_client: TestClient):
    pid = _project(engineer_client)
    srv = _add(engineer_client, pid, "srv-01", cpu_cores=4, ram_gb=16, storage_gb=100)
    samples = []
    # disk: rising 4 points per day -> threshold 85 within ~30 hours (forecast, not breached)
    for day, value in enumerate([60, 64, 68, 72, 76, 80]):
        samples.append({"resource_id": srv["id"], "metric": "disk_percent", "value": value,
                        "sampled_at": (datetime(2026, 12, 1, tzinfo=UTC) + timedelta(days=day)).isoformat(), "is_simulated": True})
    # memory: stable ~50 % then one spike to 58 % -> statistical anomaly, still under 85
    for hour, value in enumerate([50.0, 50.2, 49.8, 50.1, 49.9, 50.3, 49.7, 50.0, 50.1, 49.9, 50.2, 49.8, 50.0, 50.1, 49.9, 58.0]):
        samples.append({"resource_id": srv["id"], "metric": "memory_percent", "value": value,
                        "sampled_at": (datetime(2026, 12, 1, tzinfo=UTC) + timedelta(hours=hour)).isoformat(), "is_simulated": True})
    # availability: already below the 99 % threshold
    for hour, value in enumerate([100.0, 99.9, 99.8, 99.7, 99.5, 99.4, 99.3, 99.2, 99.1, 98.9]):
        samples.append({"resource_id": srv["id"], "metric": "availability_percent", "value": value,
                        "sampled_at": (datetime(2026, 12, 1, tzinfo=UTC) + timedelta(hours=hour)).isoformat(), "is_simulated": True})
    ingest = engineer_client.post(f"{PROJECTS}/{pid}/metrics", json={"samples": samples})
    assert ingest.status_code == 201 and ingest.json()["ingested"] == len(samples)

    result = engineer_client.get(f"{PROJECTS}/{pid}/predictions").json()
    by_metric = {p["metric"]: p for p in result["predictions"]}
    disk = by_metric["disk_percent"]
    assert disk["threshold_breached_now"] is False
    assert disk["predicted_risk"] == "high"  # forecast within 72h
    assert 20 <= disk["forecast_hours_to_threshold"] <= 40
    assert disk["prediction"] is True
    memory = by_metric["memory_percent"]
    assert memory["anomaly_detected"] is True and memory["predicted_risk"] == "medium"
    assert memory["z_score"] >= 3
    availability = by_metric["availability_percent"]
    assert availability["threshold_breached_now"] is True and availability["predicted_risk"] == "high"
    assert "not confirmed failures" in result["disclaimer"]

    bad = engineer_client.post(f"{PROJECTS}/{pid}/metrics", json={"samples": [{"resource_id": 99999, "metric": "cpu_percent", "value": 10}]})
    assert bad.status_code == 422


# --------------------------------------------------------------------------- 3. alert correlation
def test_alert_correlation_groups_related_alerts_and_flags_duplicates(engineer_client: TestClient):
    pid = _project(engineer_client)
    app = _add(engineer_client, pid, "portal-app", "application")
    db = _add(engineer_client, pid, "db-01", "database", os_name="PostgreSQL 16")
    _dep(engineer_client, pid, app["id"], db["id"])
    other = _add(engineer_client, pid, "batch-01")

    alerts = [
        {"resource_id": db["id"], "alert_type": "disk_full", "severity": "high", "message": "disk 94%", "occurred_at": _iso(0)},
        {"resource_id": db["id"], "alert_type": "disk_full", "severity": "high", "message": "disk 94% again", "occurred_at": _iso(5)},
        {"resource_id": app["id"], "alert_type": "service_down", "severity": "critical", "message": "app down", "occurred_at": _iso(10)},
        {"resource_id": other["id"], "alert_type": "high_cpu", "severity": "high", "message": "cpu 95%", "occurred_at": _iso(90)},
    ]
    assert engineer_client.post(f"{PROJECTS}/{pid}/alerts", json={"alerts": alerts}).status_code == 201

    summary = engineer_client.post(f"{PROJECTS}/{pid}/alerts/correlate").json()
    assert summary["alerts_processed"] == 4
    assert summary["incidents_created"] == 2  # db+app related; batch-01 separate
    assert summary["duplicates_flagged"] == 1

    incidents = engineer_client.get(f"{PROJECTS}/{pid}/incidents").json()
    assert incidents["total"] == 2
    first, second = incidents["items"]
    assert first["severity"] == "critical" and first["business_impact"] == 5
    assert first["alert_count"] == 3 and first["unique_alert_count"] == 2 and first["duplicate_alert_count"] == 1
    assert first["priority_score"] > second["priority_score"]
    assert second["alert_count"] == 1

    detail = engineer_client.get(f"/api/v1/incidents/{first['id']}").json()
    assert len(detail["alerts"]) == 3  # original alert history kept
    assert sum(1 for a in detail["alerts"] if a["is_duplicate"]) == 1

    # Idempotent: nothing unlinked is left to process.
    assert engineer_client.post(f"{PROJECTS}/{pid}/alerts/correlate").json()["alerts_processed"] == 0

    status_change = engineer_client.patch(f"/api/v1/incidents/{first['id']}/status", json={"status": "acknowledged"})
    assert status_change.status_code == 200 and status_change.json()["status"] == "acknowledged"


# --------------------------------------------------------------------------- 4. DR simulator
def test_dr_simulator_pass_fail_and_unverified(engineer_client: TestClient):
    pid = _project(engineer_client)
    srv = _add(engineer_client, pid, "srv-01")

    passed = engineer_client.post(f"{PROJECTS}/{pid}/dr-simulations", json={
        "name": "db-primary-failure", "failure_resource_id": srv["id"], "rto_target_minutes": 30, "rpo_target_minutes": 30,
        "measured_rpo_minutes": 12, "is_simulated": True,
        "steps": [{"name": "Failover", "duration_minutes": 10, "verified": True},
                  {"name": "Smoke tests", "duration_minutes": 5, "verified": True}]})
    assert passed.status_code == 201, passed.text
    body = passed.json()
    assert body["outcome"] == "passed" and body["measured_rto_minutes"] == 15
    assert body["failure_resource_name"] == "srv-01" and body["executed_actions"] == []
    assert "no recovery action" in body["note"].lower()

    failed = engineer_client.post(f"{PROJECTS}/{pid}/dr-simulations", json={
        "name": "slow-restore", "rto_target_minutes": 30, "rpo_target_minutes": 30, "measured_rpo_minutes": 45,
        "steps": [{"name": "Restore", "duration_minutes": 40, "verified": True}]}).json()
    assert failed["outcome"] == "failed"
    codes = {c["code"]: c["passed"] for c in failed["checks"]}
    assert codes["rto_within_target"] is False and codes["rpo_within_target"] is False

    unverified = engineer_client.post(f"{PROJECTS}/{pid}/dr-simulations", json={
        "name": "no-evidence", "rto_target_minutes": 30, "rpo_target_minutes": 30, "measured_rto_minutes": 10}).json()
    assert unverified["outcome"] == "unverified"  # missing RPO / step verification is never "passed"

    history = engineer_client.get(f"{PROJECTS}/{pid}/dr-simulations").json()
    assert history["total"] == 3


# --------------------------------------------------------------------------- 5. security assessment
def test_security_assessment_findings_map_to_control_categories(engineer_client: TestClient):
    pid = _project(engineer_client)
    _add(engineer_client, pid, "legacy-01", os_name="CentOS 7", cpu_cores=2, ram_gb=8, storage_gb=50, encryption_at_rest=False)
    _add(engineer_client, pid, "legacy-01", side="target", os_name="CentOS 7", cpu_cores=2, ram_gb=8, storage_gb=50,
         encryption_at_rest=False, network_verified=False, health_status="healthy")

    response = engineer_client.post(f"{PROJECTS}/{pid}/security-assessment")
    assert response.status_code == 201, response.text
    body = response.json()
    codes = {f["code"] for f in body["findings"]}
    assert {"SEC-ENC-001", "SEC-NET-001", "SEC-OS-001", "SEC-EVD-001", "SEC-RB-001"} <= codes
    assert all(f["control_category"] and f["explanation"] and f["remediation"] for f in body["findings"])
    assert body["score"] < 100 and body["severity"] == "high"
    assert "not a certification" in body["disclaimer"].lower()
    assert "Data Protection" in body["control_summary"]

    latest = engineer_client.get(f"{PROJECTS}/{pid}/security-assessment").json()
    assert latest["id"] == body["id"]


# --------------------------------------------------------------------------- 6. cost optimisation
def test_cost_analysis_recommends_right_sizing_with_configurable_pricing(engineer_client: TestClient):
    pid = _project(engineer_client)
    used = _add(engineer_client, pid, "web-01", side="target", cpu_cores=8, ram_gb=32, storage_gb=200,
                encryption_at_rest=True, network_verified=True, health_status="healthy")
    _add(engineer_client, pid, "idle-01", side="target", cpu_cores=4, ram_gb=16, storage_gb=100)  # no metrics

    samples = []
    for hour in range(8):
        for metric, value in (("cpu_percent", 10.0), ("memory_percent", 20.0), ("disk_percent", 15.0)):
            samples.append({"resource_id": used["id"], "metric": metric, "value": value,
                            "sampled_at": (datetime(2026, 12, 1, tzinfo=UTC) + timedelta(hours=hour)).isoformat()})
    assert engineer_client.post(f"{PROJECTS}/{pid}/metrics", json={"samples": samples}).status_code == 201

    default = engineer_client.post(f"{PROJECTS}/{pid}/cost-analysis").json()
    assert default["pricing_source"] == "sample_pricing"
    assert default["resources_analysed"] == 1 and default["resources_skipped_no_metrics"] == 1
    row = default["resources"][0]
    assert row["overprovisioned"] is True
    dims = {r["dimension"]: r for r in row["recommendations"]}
    assert dims["cpu"]["recommended"] == 2  # ceil(8 * 10 / 60)
    assert dims["ram"]["recommended"] == 11  # ceil(32 * 20 / 60)
    assert row["estimated_monthly_savings_usd"] > 0
    assert default["total_potential_monthly_savings_usd"] > 0

    custom = engineer_client.post(f"{PROJECTS}/{pid}/cost-analysis", json={"pricing": {"cpu_core_month_usd": 100.0}}).json()
    assert custom["pricing_source"] == "user_provided" and custom["pricing"]["cpu_core_month_usd"] == 100.0
    assert custom["total_potential_monthly_savings_usd"] > default["total_potential_monthly_savings_usd"]
    assert "not a cloud billing quote" in custom["disclaimer"].lower()


# --------------------------------------------------------------------------- 7. troubleshooting assistant
def test_troubleshooting_recommendations_require_approval_for_modifying_steps(engineer_client: TestClient):
    pid = _project(engineer_client)
    srv = _add(engineer_client, pid, "srv-01")
    engineer_client.post(f"{PROJECTS}/{pid}/alerts", json={"alerts": [
        {"resource_id": srv["id"], "alert_type": "high_cpu", "severity": "high", "message": "cpu 96%", "occurred_at": _iso(0)}]})
    engineer_client.post(f"{PROJECTS}/{pid}/alerts/correlate")
    incident_id = engineer_client.get(f"{PROJECTS}/{pid}/incidents").json()["items"][0]["id"]

    plan = engineer_client.get(f"/api/v1/incidents/{incident_id}/troubleshooting").json()
    assert plan["alert_types"] == ["high_cpu"] and plan["diagnoses"]["high_cpu"]
    read_only = [s for s in plan["plan"] if s["read_only"]]
    mutating = [s for s in plan["plan"] if not s["read_only"]]
    assert read_only and mutating
    assert all(s["executed"] is False for s in plan["plan"])
    assert any("ps -eo" in s["command"] for s in read_only)
    assert all(s["requires_approval"] is True and s["executed"] is False for s in mutating)

    refused = engineer_client.post(f"/api/v1/incidents/{incident_id}/troubleshooting/approvals",
                                   json={"step_order": read_only[0]["order"], "decision": "approved"})
    assert refused.status_code == 422  # read-only steps need no approval

    approved = engineer_client.post(f"/api/v1/incidents/{incident_id}/troubleshooting/approvals",
                                    json={"step_order": mutating[0]["order"], "decision": "approved", "notes": "change window"})
    assert approved.status_code == 200
    assert approved.json()["recorded"] is True and approved.json()["executed"] is False


# --------------------------------------------------------------------------- 8. migration confidence score
def test_migration_confidence_score_is_transparent_and_blocks_go(engineer_client: TestClient, db_session: Session):
    good = _complete_project(engineer_client, db_session, "confidence-good")
    result = engineer_client.get(f"{PROJECTS}/{good}/migration-confidence").json()
    assert result["score"] == 100.0 and result["band"] == "high"
    assert result["recommendation"] == "go" and result["go_blocked"] is False
    weights = sum(c["weight"] for c in result["breakdown"])
    assert weights == 100 and len(result["breakdown"]) == 6
    assert {c["category"] for c in result["breakdown"]} == {"backup", "security", "dependencies", "configuration", "capacity", "rollback"}

    bad = _project(engineer_client, "confidence-bad")
    _add(engineer_client, bad, "srv-01", os_name="Ubuntu 22.04", cpu_cores=4, ram_gb=16, storage_gb=100)
    _add(engineer_client, bad, "srv-01", side="target", os_name="Ubuntu 22.04", cpu_cores=4, ram_gb=16, storage_gb=100)
    blocked = engineer_client.get(f"{PROJECTS}/{bad}/migration-confidence").json()
    backup = next(c for c in blocked["breakdown"] if c["category"] == "backup")
    assert backup["earned"] == 0  # missing backup never scores as validated
    assert blocked["go_blocked"] is True and blocked["recommendation"] == "no_go"
    assert "backup_availability" in blocked["blocking_checks"]
    assert blocked["score"] < 100


# --------------------------------------------------------------------------- RBAC
def test_viewer_cannot_write_advanced_endpoints(viewer_client: TestClient):
    write = viewer_client.post("/api/v1/projects/1/metrics", json={"samples": [{"resource_id": 1, "metric": "cpu_percent", "value": 5}]})
    assert write.status_code == 403
    correlate = viewer_client.post("/api/v1/projects/1/alerts/correlate")
    assert correlate.status_code == 403
    assert viewer_client.get("/api/v1/projects/1/predictions").status_code == 404  # invisible project


def test_alert_rows_are_preserved_after_correlation(engineer_client: TestClient, db_session: Session):
    pid = _project(engineer_client)
    srv = _add(engineer_client, pid, "srv-01")
    engineer_client.post(f"{PROJECTS}/{pid}/alerts", json={"alerts": [
        {"resource_id": srv["id"], "alert_type": "high_memory", "severity": "high", "message": "mem 91%", "occurred_at": _iso(0)}]})
    engineer_client.post(f"{PROJECTS}/{pid}/alerts/correlate")
    rows = list(db_session.scalars(select(Alert).where(Alert.project_id == pid)))
    assert len(rows) == 1 and rows[0].incident_id is not None
