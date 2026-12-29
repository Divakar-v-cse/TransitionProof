"""Tests for the Migration Assurance modules (inventory, dependencies, risk, cutover
validation, backups, rollback, dashboard, executive report)."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.enums import EvidenceCategory
from app.models.evidence import Evidence
from app.models.user import User

PROJECTS = "/api/v1/projects"
SHA_A = hashlib.sha256(b"backup-artifact-a").hexdigest()


def _project(client: TestClient, name: str = "migration-alpha") -> int:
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


def _add(client: TestClient, project_id: int, name: str = "srv-01", **extra) -> dict:
    body: dict = {
        "name": name,
        "resource_type": extra.pop("resource_type", "server"),
        "environment": extra.pop("environment", "production"),
        "side": extra.pop("side", "source"),
    }
    body.update(extra)
    response = client.post(f"{PROJECTS}/{project_id}/infrastructure", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _dep(client: TestClient, project_id: int, source_id: int, target_id: int) -> None:
    response = client.post(
        f"{PROJECTS}/{project_id}/dependencies",
        json={"source_id": source_id, "target_id": target_id},
    )
    assert response.status_code == 201, response.text


def _backup(
    client: TestClient,
    project_id: int,
    resource_id: int,
    *,
    name: str = "nightly-full",
    checksum: str | None = SHA_A,
    status: str = "valid",
    restore_tested: bool = True,
    verify: bool = True,
) -> dict:
    response = client.post(
        f"{PROJECTS}/{project_id}/backups",
        json={
            "resource_id": resource_id,
            "backup_name": name,
            "status": status,
            "checksum_sha256": checksum,
            "taken_at": datetime.now(UTC).isoformat(),
            "restore_tested": restore_tested,
        },
    )
    assert response.status_code == 201, response.text
    backup = response.json()
    if verify and checksum:
        verified = client.post(
            f"/api/v1/backups/{backup['id']}/verify", json={"checksum": checksum}
        )
        assert verified.status_code == 200, verified.text
        backup = verified.json()
    return backup


def _add_evidence(db_session: Session, project_id: int, count: int = 3) -> None:
    user = db_session.scalars(select(User)).first()
    for index in range(count):
        db_session.add(
            Evidence(
                project_id=project_id,
                uploaded_by=user.id,
                file_name=f"evidence-{index}.txt",
                storage_key=f"evidence/{project_id}/{uuid4().hex}.txt",
                file_type="text/plain",
                file_size=16,
                category=EvidenceCategory.OTHER,
                checksum=hashlib.sha256(f"{project_id}-{index}".encode()).hexdigest(),
            )
        )
    db_session.commit()


def _rollback_all(client: TestClient, project_id: int) -> None:
    response = client.post(
        f"{PROJECTS}/{project_id}/rollback-assessments",
        json={
            "rollback_plan_documented": True,
            "previous_configuration_available": True,
            "backup_available": True,
            "recovery_procedure_documented": True,
            "dependencies_identified": True,
            "recovery_verified": True,
        },
    )
    assert response.status_code == 201, response.text


def _good_project(
    client: TestClient, db_session: Session, name: str = "migration-alpha"
) -> dict:
    """A project in which every rule and every validation check should pass."""
    project_id = _project(client, name)
    _add(
        client, project_id, "app-srv-01", resource_type="server", os_name="Ubuntu 22.04",
        cpu_cores=4, ram_gb=16, storage_gb=100, encryption_at_rest=True,
    )
    _add(
        client, project_id, "app-srv-01", resource_type="server", side="target",
        os_name="Ubuntu 22.04", cpu_cores=4, ram_gb=16, storage_gb=100,
        encryption_at_rest=True, network_verified=True, health_status="healthy",
    )
    source_db = _add(
        client, project_id, "db-01", resource_type="database", os_name="PostgreSQL 16",
        cpu_cores=4, ram_gb=16, storage_gb=200, encryption_at_rest=True,
    )
    target_db = _add(
        client, project_id, "db-01", resource_type="database", side="target",
        os_name="PostgreSQL 16", cpu_cores=4, ram_gb=16, storage_gb=200,
        encryption_at_rest=True, network_verified=True, health_status="healthy",
    )
    source_app = _add(client, project_id, "portal-app", resource_type="application")
    target_app = _add(
        client, project_id, "portal-app", resource_type="application", side="target",
        encryption_at_rest=True, network_verified=True, health_status="healthy",
    )
    _dep(client, project_id, source_app["id"], source_db["id"])
    _dep(client, project_id, target_app["id"], target_db["id"])
    _add_evidence(db_session, project_id, 3)
    _rollback_all(client, project_id)
    return {
        "id": project_id,
        "source_db": source_db,
        "target_db": target_db,
        "source_server": client.get(f"{PROJECTS}/{project_id}/infrastructure").json()["items"][0],
        "target_app": target_app,
        "target_server": next(
            r
            for r in client.get(f"{PROJECTS}/{project_id}/infrastructure").json()["items"]
            if r["side"] == "target" and r["resource_type"] == "server"
        ),
    }


def _add_good_backups(client: TestClient, project_id: int, infra: dict) -> None:
    _backup(client, project_id, infra["source_server"]["id"], checksum=SHA_A)
    _backup(client, project_id, infra["source_db"]["id"], checksum=SHA_A)
    _backup(client, project_id, infra["target_db"]["id"], checksum=SHA_A)


# --------------------------------------------------------------------------- inventory
def test_inventory_crud_and_access_control(engineer_client: TestClient):
    project_id = _project(engineer_client)
    created = _add(
        engineer_client, project_id, "web-01", resource_type="vm", os_name="RHEL 9",
        cpu_cores=8, ram_gb=32, storage_gb=500, location="dc1",
    )
    assert created["name"] == "web-01" and created["side"] == "source"

    listed = engineer_client.get(f"{PROJECTS}/{project_id}/infrastructure", params={"resource_type": "vm"})
    assert listed.status_code == 200
    assert listed.json()["total"] == 1

    updated = engineer_client.put(
        f"/api/v1/infrastructure/{created['id']}", json={"ram_gb": 64, "notes": "resized"}
    )
    assert updated.status_code == 200
    assert updated.json()["ram_gb"] == 64

    duplicate = engineer_client.post(
        f"{PROJECTS}/{project_id}/infrastructure",
        json={"name": "web-01", "resource_type": "vm", "side": "source"},
    )
    assert duplicate.status_code == 409

    deleted = engineer_client.delete(f"/api/v1/infrastructure/{created['id']}")
    assert deleted.status_code == 204
    assert engineer_client.get(f"{PROJECTS}/{project_id}/infrastructure").json()["total"] == 0


def test_inventory_csv_import_export_and_validation(engineer_client: TestClient):
    project_id = _project(engineer_client)
    csv_text = (
        "name,resource_type,environment,side,os_name,cpu_cores,ram_gb,storage_gb,ip_address,"
        "location,encryption_at_rest,network_verified,health_status,notes\n"
        "web-01,server,production,source,Ubuntu 22.04,4,16,100,10.0.0.11,dc1,true,,,frontend\n"
        "db-01,database,production,source,PostgreSQL 16,8,32,500,10.0.0.21,dc1,true,,,primary\n"
    )
    first = engineer_client.post(
        f"{PROJECTS}/{project_id}/infrastructure/import", json={"csv": csv_text}
    )
    assert first.status_code == 201, first.text
    assert first.json()["imported"] == 2

    again = engineer_client.post(
        f"{PROJECTS}/{project_id}/infrastructure/import", json={"csv": csv_text}
    )
    assert again.json()["imported"] == 0
    assert sorted(again.json()["skipped_duplicates"]) == ["db-01", "web-01"]

    bad = "name,resource_type,environment,side\nweb-02,mainframe,production,source\n"
    rejected = engineer_client.post(
        f"{PROJECTS}/{project_id}/infrastructure/import", json={"csv": bad}
    )
    assert rejected.status_code == 422
    assert "row 2" in rejected.text

    exported = engineer_client.get(f"{PROJECTS}/{project_id}/infrastructure/export")
    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("text/csv")
    assert "web-01" in exported.text and "encryption_at_rest" in exported.text


# --------------------------------------------------------------------------- dependencies
def test_dependency_graph_cycles_impact_and_missing_dependencies(engineer_client: TestClient):
    project_id = _project(engineer_client)
    web = _add(engineer_client, project_id, "web-01", resource_type="application")
    app = _add(engineer_client, project_id, "app-01", resource_type="application")
    db = _add(engineer_client, project_id, "db-01", resource_type="database")
    storage = _add(engineer_client, project_id, "san-01", resource_type="storage")

    # First: web has no path to a data store -> reported as a missing dependency.
    graph = engineer_client.get(f"{PROJECTS}/{project_id}/dependency-graph").json()
    assert any(item["resource_name"] == "web-01" for item in graph["missing_dependencies"])

    _dep(engineer_client, project_id, web["id"], app["id"])
    _dep(engineer_client, project_id, app["id"], db["id"])
    _dep(engineer_client, project_id, db["id"], storage["id"])

    graph = engineer_client.get(f"{PROJECTS}/{project_id}/dependency-graph").json()
    assert graph["cycles"] == []
    assert graph["missing_dependencies"] == []
    assert graph["high_impact"][0]["resource_name"] == "san-01"
    assert graph["high_impact"][0]["affected_count"] == 3

    impact = engineer_client.get(f"/api/v1/infrastructure/{storage['id']}/impact").json()
    affected = {item["name"] for item in impact["failure_impact"]}
    assert affected == {"web-01", "app-01", "db-01"}
    upstream = engineer_client.get(f"/api/v1/infrastructure/{web['id']}/impact").json()
    assert {item["name"] for item in upstream["depends_on"]} == {"app-01", "db-01", "san-01"}

    # Closing the loop creates a cycle that the graph reports.
    _dep(engineer_client, project_id, storage["id"], web["id"])
    graph = engineer_client.get(f"{PROJECTS}/{project_id}/dependency-graph").json()
    assert graph["cycles"], "expected a cycle through web -> app -> db -> san -> web"

    # Invalid edges are rejected.
    assert (
        engineer_client.post(
            f"{PROJECTS}/{project_id}/dependencies",
            json={"source_id": web["id"], "target_id": web["id"]},
        ).status_code
        == 422
    )
    assert (
        engineer_client.post(
            f"{PROJECTS}/{project_id}/dependencies",
            json={"source_id": web["id"], "target_id": app["id"]},
        ).status_code
        == 409
    )


# --------------------------------------------------------------------------- risk engine
def test_risk_engine_is_clean_for_a_fully_prepared_project(
    engineer_client: TestClient, db_session: Session
):
    infra = _good_project(engineer_client, db_session)
    _add_good_backups(engineer_client, infra["id"], infra)

    risk = engineer_client.get(f"{PROJECTS}/{infra['id']}/migration-risk").json()
    assert risk["findings"] == [], risk["findings"]
    assert risk["score"] == 0
    assert risk["severity"] == "low"
    assert len(risk["rules_checked"]) == 10


def test_risk_engine_reports_missing_backup_then_unverified_integrity(
    engineer_client: TestClient, db_session: Session
):
    infra = _good_project(engineer_client, db_session)
    project_id = infra["id"]

    risk = engineer_client.get(f"{PROJECTS}/{project_id}/migration-risk").json()
    codes = {finding["code"] for finding in risk["findings"]}
    assert "missing_backup" in codes
    finding = next(f for f in risk["findings"] if f["code"] == "missing_backup")
    assert finding["severity"] == "high"
    assert finding["remediation"] and finding["evidence"]["count"] == 2
    assert risk["severity"] == "high" and risk["score"] >= 20

    # Backups exist but were never verified or restore-tested -> integrity is unverified.
    _backup(
        engineer_client, project_id, infra["source_server"]["id"],
        checksum=SHA_A, restore_tested=False, verify=False,
    )
    _backup(
        engineer_client, project_id, infra["source_db"]["id"],
        checksum=SHA_A, restore_tested=False, verify=False,
    )
    risk = engineer_client.get(f"{PROJECTS}/{project_id}/migration-risk").json()
    codes = {finding["code"] for finding in risk["findings"]}
    assert "missing_backup" not in codes
    assert "unverified_data_integrity" in codes


# --------------------------------------------------------------------------- backups
def test_backup_checksum_verification_and_alerts(
    engineer_client: TestClient, db_session: Session
):
    infra = _good_project(engineer_client, db_session)
    project_id = infra["id"]
    resource_id = infra["source_db"]["id"]

    alerts = engineer_client.get(f"{PROJECTS}/{project_id}/backup-alerts").json()
    assert any(a["code"] == "missing_backup" and a["resource_name"] == "db-01" for a in alerts["alerts"])

    backup = _backup(
        engineer_client, project_id, resource_id, checksum=SHA_A, restore_tested=False, verify=False
    )
    assert backup["verified_at"] is None

    wrong = engineer_client.post(
        f"/api/v1/backups/{backup['id']}/verify", json={"checksum": "0" * 64}
    )
    assert wrong.status_code == 409
    assert "Checksum mismatch" in wrong.json()["error"]["message"]

    right = engineer_client.post(
        f"/api/v1/backups/{backup['id']}/verify", json={"checksum": SHA_A}
    )
    assert right.status_code == 200 and right.json()["verified_at"] is not None

    restore = engineer_client.post(f"/api/v1/backups/{backup['id']}/restore-test")
    assert restore.status_code == 200 and restore.json()["restore_tested"] is True

    # A backup recorded without a checksum cannot be verified.
    no_checksum = _backup(
        engineer_client, project_id, infra["source_server"]["id"],
        checksum=None, restore_tested=False, verify=False,
    )
    refused = engineer_client.post(
        f"/api/v1/backups/{no_checksum['id']}/verify", json={"checksum": SHA_A}
    )
    assert refused.status_code == 409

    bad_format = engineer_client.post(
        f"{PROJECTS}/{project_id}/backups",
        json={"resource_id": resource_id, "backup_name": "bad", "checksum_sha256": "not-a-sha"},
    )
    assert bad_format.status_code == 422


# --------------------------------------------------------------------------- cutover
def test_pre_cutover_no_go_without_backups_then_go_when_ready(
    engineer_client: TestClient, db_session: Session
):
    infra = _good_project(engineer_client, db_session)
    project_id = infra["id"]

    blocked = engineer_client.post(f"{PROJECTS}/{project_id}/pre-cutover-validation")
    assert blocked.status_code == 201, blocked.text
    assert blocked.json()["outcome"] == "no_go"
    checks = {c["code"]: c for c in blocked.json()["checks"]}
    assert checks["backup_availability"]["status"] == "failed"
    assert "prevent a GO" in blocked.json()["decision_reason"]
    assert blocked.json()["summary"]["failed"] >= 1

    _add_good_backups(engineer_client, project_id, infra)
    passed = engineer_client.post(f"{PROJECTS}/{project_id}/pre-cutover-validation")
    body = passed.json()
    assert body["outcome"] == "go", body
    assert body["summary"]["failed"] == 0 and body["summary"]["unverified"] == 0
    assert body["summary"]["passed"] == len(body["checks"])

    history = engineer_client.get(f"{PROJECTS}/{project_id}/validations").json()
    assert history["total"] == 2 and history["items"][0]["outcome"] == "go"


def test_pre_cutover_unverified_network_gives_conditional_go(
    engineer_client: TestClient, db_session: Session
):
    infra = _good_project(engineer_client, db_session)
    project_id = infra["id"]
    _add_good_backups(engineer_client, project_id, infra)
    # Unknown connectivity must not be treated as passed.
    engineer_client.put(
        f"/api/v1/infrastructure/{infra['target_server']['id']}", json={"network_verified": None}
    )
    result = engineer_client.post(f"{PROJECTS}/{project_id}/pre-cutover-validation").json()
    assert result["outcome"] == "go_with_conditions"
    checks = {c["code"]: c for c in result["checks"]}
    assert checks["network_connectivity"]["status"] == "unverified"


def test_post_cutover_reports_failed_and_unverified_never_passes(
    engineer_client: TestClient, db_session: Session
):
    infra = _good_project(engineer_client, db_session)
    project_id = infra["id"]

    # No target backups yet -> data integrity must be unverified, not passed.
    first = engineer_client.post(f"{PROJECTS}/{project_id}/post-cutover-validation").json()
    checks = {c["code"]: c for c in first["checks"]}
    assert checks["data_integrity"]["status"] == "unverified"
    assert first["outcome"] == "unverified"

    # A target backup that was never restore-tested -> failed data integrity.
    _backup(
        engineer_client, project_id, infra["target_db"]["id"],
        checksum=SHA_A, restore_tested=False, verify=True,
    )
    failed = engineer_client.post(f"{PROJECTS}/{project_id}/post-cutover-validation").json()
    checks = {c["code"]: c for c in failed["checks"]}
    assert checks["data_integrity"]["status"] == "failed"
    assert failed["outcome"] == "failed"

    # Checksum verified + restore tested -> every check passes.
    engineer_client.post(
        f"/api/v1/backups/{engineer_client.get(f'{PROJECTS}/{project_id}/backups').json()['items'][0]['id']}/restore-test"
    )
    verified = engineer_client.post(f"{PROJECTS}/{project_id}/post-cutover-validation").json()
    assert verified["outcome"] == "passed", verified["checks"]
    assert verified["summary"]["failed"] == 0 and verified["summary"]["unverified"] == 0


# --------------------------------------------------------------------------- rollback
def test_rollback_readiness_partial_then_complete(engineer_client: TestClient, db_session: Session):
    project_id = _project(engineer_client)
    partial = engineer_client.post(
        f"{PROJECTS}/{project_id}/rollback-assessments",
        json={"rollback_plan_documented": True, "backup_available": True},
    )
    assert partial.status_code == 201
    assert partial.json()["status"] == "not_ready"
    assert "recovery_verified" in partial.json()["missing"]

    assert engineer_client.get(f"{PROJECTS}/{project_id}/rollback-assessment").json()["status"] == "not_ready"

    _rollback_all(engineer_client, project_id)
    latest = engineer_client.get(f"{PROJECTS}/{project_id}/rollback-assessment").json()
    assert latest["status"] == "ready" and latest["missing"] == []


# --------------------------------------------------------------------------- dashboard & report
def test_dashboard_metrics_and_project_filter(engineer_client: TestClient, db_session: Session):
    ready_infra = _good_project(engineer_client, db_session, name="migration-ready")
    _add_good_backups(engineer_client, ready_infra["id"], ready_infra)
    engineer_client.post(f"{PROJECTS}/{ready_infra['id']}/pre-cutover-validation")

    blocked_project = _project(engineer_client, "migration-blocked")
    _add(engineer_client, blocked_project, "legacy-db", resource_type="database", side="source")
    engineer_client.post(f"{PROJECTS}/{blocked_project}/pre-cutover-validation")

    dashboard = engineer_client.get("/api/v1/migration-ops/dashboard").json()
    metrics = dashboard["metrics"]
    assert metrics["total_projects"] == 2
    assert metrics["ready_migrations"] == 1
    assert metrics["at_risk_migrations"] == 1
    assert metrics["passed_validation_checks"] > 0
    assert metrics["failed_validation_checks"] > 0
    assert "backup_verification" in metrics and "rollback_readiness" in metrics
    assert "recent_incidents" in dashboard and "recent_audit_activity" in dashboard
    assert any(item["type"] == "pre_cutover_no_go" for item in dashboard["recent_incidents"])

    filtered = engineer_client.get(
        "/api/v1/migration-ops/dashboard", params={"at_risk_only": True}
    ).json()
    assert [row["project_name"] for row in filtered["projects"]] == ["migration-blocked"]


def test_executive_report_json_csv_and_pdf(engineer_client: TestClient, db_session: Session):
    infra = _good_project(engineer_client, db_session, name="migration-report")
    project_id = infra["id"]
    engineer_client.post(f"{PROJECTS}/{project_id}/pre-cutover-validation")

    as_json = engineer_client.get(f"{PROJECTS}/{project_id}/executive-report")
    assert as_json.status_code == 200
    report = as_json.json()
    for key in (
        "project", "overview", "risk_assessment", "pre_cutover", "post_cutover",
        "backup_verification", "rollback_readiness", "evidence_summary",
        "outstanding_risks", "recommended_next_steps",
    ):
        assert key in report
    assert report["project"]["project_name"] == "migration-report"
    assert report["pre_cutover"]["outcome"] == "no_go"

    as_csv = engineer_client.get(f"{PROJECTS}/{project_id}/executive-report", params={"format": "csv"})
    assert as_csv.status_code == 200
    assert as_csv.headers["content-type"].startswith("text/csv")
    assert "risk_assessment" in as_csv.text and "pre_cutover_check" in as_csv.text

    as_pdf = engineer_client.get(f"{PROJECTS}/{project_id}/executive-report", params={"format": "pdf"})
    assert as_pdf.status_code == 200
    assert as_pdf.headers["content-type"].startswith("application/pdf")
    assert as_pdf.content.startswith(b"%PDF") and len(as_pdf.content) > 1500

def test_viewer_role_cannot_write_or_read_other_projects(viewer_client: TestClient):
    # Role guard first: a viewer may never write, even to a project that exists.
    write = viewer_client.post(
        "/api/v1/projects/1/infrastructure",
        json={"name": "rogue", "resource_type": "server", "side": "source"},
    )
    assert write.status_code == 403
    # A project the viewer is not a member of is invisible (404, not 403 - no existence leak).
    read = viewer_client.get("/api/v1/projects/999/infrastructure")
    assert read.status_code == 404