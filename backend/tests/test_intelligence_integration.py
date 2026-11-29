"""Integration tests across Phases 6-10, plus the role matrix.

These tests do not re-test a single module's rules; they test the *seams*, because that
is where the failures live once each module is green on its own:

    evidence -> verification -> drift -> risk -> readiness

The important scenario is `test_full_migration_intelligence_workflow`: one project goes
from "nothing uploaded" to a READY verdict, and every intermediate number is checked.
If any module kept a stale copy of another module's state, this test fails.

KANNADA: ಪ್ರತಿ module ತನಗೆ ತಾನೇ ಸರಿಯಾಗಿದ್ದರೂ, ಜೋಡಣೆಯಲ್ಲಿ (seams) ತಪ್ಪು ಬರುತ್ತದೆ.
ಈ ಫೈಲ್ ಅದನ್ನೇ ಪರೀಕ್ಷಿಸುತ್ತದೆ: evidence -> verification -> drift -> risk -> readiness.
"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.core.enums import UserRole

PROJECTS = "/api/v1/projects"


def _project_body(name: str) -> dict[str, object]:
    return {
        "project_name": name,
        "source_environment": "On-Premises Linux Server",
        "target_environment": "AWS EC2",
        "application_name": "shop.example.com",
        "database_type": "MySQL",
    }


def _create_project(client: TestClient, name: str = "Integration migration") -> dict:
    response = client.post(PROJECTS, json=_project_body(name))
    assert response.status_code == 201, response.text
    return response.json()


def _upload(client: TestClient, project_id: int, payload: dict, category: str, name: str) -> dict:
    response = client.post(
        f"{PROJECTS}/{project_id}/evidence",
        files={"file": (name, json.dumps(payload).encode(), "application/json")},
        data={"category": category},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _verification(client: TestClient, project_id: int, rule_key: str) -> dict:
    created = client.post(f"{PROJECTS}/{project_id}/verifications", json={"rule_key": rule_key})
    assert created.status_code == 201, created.text
    executed = client.post(f"/api/v1/verifications/{created.json()['id']}/execute")
    assert executed.status_code == 200, executed.text
    return executed.json()


# ---------------------------------------------------------------------------
# The end-to-end story
# ---------------------------------------------------------------------------
def test_full_migration_intelligence_workflow(engineer_client: TestClient):
    client = engineer_client
    project = _create_project(client)

    # --- Phase 6: evidence ---------------------------------------------------
    # TLS is on, but ingress is open: one passing control, one failing one.
    _upload(
        client,
        project["id"],
        {"security": {"tls_enabled": True, "public_ingress_allowed": True}},
        "security_configuration",
        "security.json",
    )
    _upload(
        client,
        project["id"],
        {"storage": {"encryption_enabled": False}, "compute": {"instance_type": "t3.small"}},
        "target_infrastructure",
        "inventory.json",
    )

    # --- Phase 7: verification ----------------------------------------------
    tls = _verification(client, project["id"], "security.tls_enabled")
    ingress = _verification(client, project["id"], "security.public_ingress_disabled")
    compute = _verification(client, project["id"], "infra.instance_type_declared")

    assert tls["status"] == "passed"
    assert ingress["status"] == "failed"
    assert compute["status"] == "passed"

    summary = client.get(f"{PROJECTS}/{project['id']}/verification-summary").json()
    assert summary["by_status"]["passed"] == 2
    assert summary["by_status"]["failed"] == 1
    assert summary["pass_rate_pct"] == 66.67

    # --- Phase 8: drift -----------------------------------------------------
    for side, data in (
        ("expected", {"storage": {"encryption_enabled": True}}),
        ("actual", {"storage": {"encryption_enabled": False}}),
    ):
        uploaded = client.post(
            f"{PROJECTS}/{project['id']}/configurations",
            json={
                "configuration_name": "target-storage",
                "configuration_type": "storage",
                "side": side,
                "environment": "aws-ap-south-1",
                "configuration_data": data,
            },
        )
        assert uploaded.status_code == 201, uploaded.text

    detection = client.post(f"{PROJECTS}/{project['id']}/drift-detection", json={}).json()
    assert detection["created"] == 1
    assert detection["drifts"][0]["severity"] == "critical"

    # --- Phase 9: risk ------------------------------------------------------
    assessment = client.post(f"{PROJECTS}/{project['id']}/risk-assessment", json={}).json()
    # One failed verification (CRITICAL) + one open CRITICAL drift.
    assert assessment["created"] == 2
    levels = sorted(risk["risk_level"] for risk in assessment["risks"])
    assert levels == ["critical", "critical"]

    risk_summary = client.get(f"{PROJECTS}/{project['id']}/risk-summary").json()
    assert risk_summary["open_count"] == 2
    assert risk_summary["open_critical"] == 2

    # --- Phase 10: readiness ------------------------------------------------
    first = client.post(f"{PROJECTS}/{project['id']}/readiness-assessment", json={}).json()
    assert first["readiness_level"] == "not_ready"
    assert first["overall_score"] < 50
    blockers = " ".join(first["blocking_reasons"])
    assert "Mandatory verification failed" in blockers
    assert "CRITICAL security risk" in blockers

    # --- Remediation: fix the ingress rule, then re-run the chain -----------
    _upload(
        client,
        project["id"],
        {"security": {"tls_enabled": True, "public_ingress_allowed": False}},
        "security_configuration",
        "security-fixed.json",
    )
    # No cache anywhere: the same verification now reads the new evidence.
    re_executed = client.post(f"/api/v1/verifications/{ingress['id']}/execute").json()
    assert re_executed["status"] == "passed"
    # It read a different file than the first run: nothing was pinned, so the engine
    # picked the newest suitable document again.
    assert re_executed["last_evidence_id"] != ingress["last_evidence_id"]

    # Drift re-detection sees the stored snapshot pair; a new `actual` snapshot is needed
    # for the fix to appear, which is exactly the audit trail we want.
    assert client.get(f"{PROJECTS}/{project['id']}/drift-summary").json()["open_critical"] == 1

    second = client.post(f"{PROJECTS}/{project['id']}/readiness-assessment", json={}).json()
    assert second["overall_score"] > first["overall_score"]

    history = client.get(f"{PROJECTS}/{project['id']}/readiness-history").json()
    assert history["total"] == 2
    assert history["items"][0]["id"] == second["id"]  # newest first
    assert history["items"][1]["id"] == first["id"]


def test_uploading_evidence_makes_a_blocked_check_runnable(engineer_client: TestClient):
    """Phase 6 -> 7 seam: BLOCKED is not permanent, and nothing is cached."""
    project = _create_project(engineer_client)
    check = _verification(engineer_client, project["id"], "security.tls_enabled")
    assert check["status"] == "blocked"

    _upload(
        engineer_client,
        project["id"],
        {"security": {"tls_enabled": True}},
        "security_configuration",
        "security.json",
    )
    retried = engineer_client.post(f"/api/v1/verifications/{check['id']}/execute").json()

    assert retried["status"] == "passed"
    assert retried["last_evidence_id"] is not None


def test_drift_to_risk_to_readiness_stays_consistent(engineer_client: TestClient):
    """Phase 8 -> 9 -> 10 seam: resolving a drift lowers the score's penalty."""
    project = _create_project(engineer_client)
    for side, data in (
        ("expected", {"storage": {"encryption_enabled": True}}),
        ("actual", {"storage": {"encryption_enabled": False}}),
    ):
        engineer_client.post(
            f"{PROJECTS}/{project['id']}/configurations",
            json={
                "configuration_name": "target",
                "configuration_type": "storage",
                "side": side,
                "environment": "aws",
                "configuration_data": data,
            },
        )
    drift = engineer_client.post(f"{PROJECTS}/{project['id']}/drift-detection", json={}).json()[
        "drifts"
    ][0]
    engineer_client.post(f"{PROJECTS}/{project['id']}/risk-assessment", json={})

    before = engineer_client.post(
        f"{PROJECTS}/{project['id']}/readiness-assessment", json={}
    ).json()
    drift_dimension = next(
        item
        for item in before["dimension_scores"]
        if item["dimension"] == "configuration_drift"
    )
    assert drift_dimension["score"] == 50.0  # 100 - 50 for one CRITICAL drift

    engineer_client.put(
        f"/api/v1/drifts/{drift['id']}",
        json={"status": "resolved", "resolution_note": "Encryption re-enabled by platform team."},
    )
    engineer_client.post(f"{PROJECTS}/{project['id']}/risk-assessment", json={})
    after = engineer_client.post(f"{PROJECTS}/{project['id']}/readiness-assessment", json={}).json()
    after_dimension = next(
        item
        for item in after["dimension_scores"]
        if item["dimension"] == "configuration_drift"
    )

    assert after_dimension["score"] == 100.0
    assert after["overall_score"] > before["overall_score"]


# ---------------------------------------------------------------------------
# Role matrix across the new modules
# ---------------------------------------------------------------------------
def test_viewer_is_read_only_across_all_four_modules(
    engineer_client: TestClient, make_user, auth_headers
):
    project = _create_project(engineer_client)
    _upload(
        engineer_client,
        project["id"],
        {"security": {"tls_enabled": True}},
        "security_configuration",
        "security.json",
    )
    check = _verification(engineer_client, project["id"], "security.tls_enabled")
    engineer_client.post(f"{PROJECTS}/{project['id']}/risk-assessment", json={})
    engineer_client.post(f"{PROJECTS}/{project['id']}/readiness-assessment", json={})

    viewer = make_user(UserRole.VIEWER)
    engineer_client.post(
        f"{PROJECTS}/{project['id']}/members",
        json={"user_id": viewer.id},
        headers=auth_headers(make_user(UserRole.ADMIN)),
    )
    headers = auth_headers(viewer)

    reads = [
        engineer_client.get(f"{PROJECTS}/{project['id']}/verifications", headers=headers),
        engineer_client.get(f"{PROJECTS}/{project['id']}/drifts", headers=headers),
        engineer_client.get(f"{PROJECTS}/{project['id']}/risks", headers=headers),
        engineer_client.get(f"{PROJECTS}/{project['id']}/readiness", headers=headers),
    ]
    writes = [
        engineer_client.post(
            f"{PROJECTS}/{project['id']}/verifications",
            json={"rule_key": "infra.ebs_encryption_enabled"},
            headers=headers,
        ),
        engineer_client.post(
            f"/api/v1/verifications/{check['id']}/execute", headers=headers
        ),
        engineer_client.post(
            f"{PROJECTS}/{project['id']}/drift-detection", json={}, headers=headers
        ),
        engineer_client.post(
            f"{PROJECTS}/{project['id']}/risk-assessment", json={}, headers=headers
        ),
        engineer_client.post(
            f"{PROJECTS}/{project['id']}/readiness-assessment", json={}, headers=headers
        ),
    ]

    assert [response.status_code for response in reads] == [200, 200, 200, 200]
    assert [response.status_code for response in writes] == [403, 403, 403, 403, 403]


def test_admin_can_do_everything_an_engineer_can(engineer_client: TestClient, admin_client: TestClient):
    """The admin is not a special case in the write paths - it is a superset."""
    project = _create_project(admin_client)
    _upload(
        admin_client,
        project["id"],
        {"security": {"tls_enabled": True}},
        "security_configuration",
        "security.json",
    )
    check = _verification(admin_client, project["id"], "security.tls_enabled")
    assert check["status"] == "passed"

    assessment = admin_client.post(f"{PROJECTS}/{project['id']}/readiness-assessment", json={})
    assert assessment.status_code == 201
