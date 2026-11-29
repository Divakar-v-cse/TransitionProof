"""Phase 9 tests: deterministic risk derivation, scoring and remediation.

The scoring table is tested directly first (`score_of`, `risk_level_for`), because it is
the part an interviewer will ask about and the part that must never drift silently. The
API tests then prove the rules actually fire from real verifications and drifts.

KANNADA: ಮೊದಲು score ಲೆಕ್ಕದ ಪರೀಕ್ಷೆ (ನೇರವಾಗಿ), ನಂತರ ನಿಜವಾದ verification/drift ನಿಂದ
risk ಹುಟ್ಟುತ್ತದೆಯೇ ಎಂದು API ಮೂಲಕ ಪರೀಕ್ಷೆ.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.core.assessment_enums import RiskLevel, Severity
from app.core.enums import UserRole
from app.verification.risks import risk_level_for, score_of

PROJECTS = "/api/v1/projects"


# ---------------------------------------------------------------------------
# Pure scoring
# ---------------------------------------------------------------------------
def test_score_is_probability_times_impact():
    assert score_of(5, 5) == 25
    assert score_of(3, 4) == 12
    with pytest.raises(ValueError):
        score_of(0, 3)
    with pytest.raises(ValueError):
        score_of(3, 6)


@pytest.mark.parametrize(
    ("score", "level"),
    [
        (1, RiskLevel.LOW),
        (4, RiskLevel.LOW),
        (5, RiskLevel.MEDIUM),
        (9, RiskLevel.MEDIUM),
        (10, RiskLevel.HIGH),
        (16, RiskLevel.HIGH),
        (17, RiskLevel.CRITICAL),
        (25, RiskLevel.CRITICAL),
    ],
)
def test_level_bands_are_inclusive_at_the_edges(score: int, level: RiskLevel):
    assert risk_level_for(score) is level


def test_scores_outside_the_scale_are_rejected():
    with pytest.raises(ValueError):
        risk_level_for(26)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _project_body(name: str) -> dict[str, object]:
    return {
        "project_name": name,
        "source_environment": "On-Premises Linux Server",
        "target_environment": "AWS EC2",
        "application_name": "shop.example.com",
        "database_type": "MySQL",
    }


def _create_project(client: TestClient, name: str = "Risk project") -> dict:
    response = client.post(PROJECTS, json=_project_body(name))
    assert response.status_code == 201, response.text
    return response.json()


def _upload_json(client: TestClient, project_id: int, payload: dict, *, name: str, category: str):
    response = client.post(
        f"{PROJECTS}/{project_id}/evidence",
        files={"file": (name, json.dumps(payload).encode(), "application/json")},
        data={"category": category},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _register(client: TestClient, project_id: int, rule_key: str) -> dict:
    response = client.post(
        f"{PROJECTS}/{project_id}/verifications", json={"rule_key": rule_key}
    )
    assert response.status_code == 201, response.text
    return response.json()


def _execute(client: TestClient, verification_id: int) -> dict:
    response = client.post(f"/api/v1/verifications/{verification_id}/execute")
    assert response.status_code == 200, response.text
    return response.json()


def _run(client: TestClient, project_id: int, rule_key: str) -> dict:
    """Register a rule and execute it: PENDING is not a finding, a verdict is."""
    verification = _register(client, project_id, rule_key)
    return _execute(client, verification["id"])


def _assess(client: TestClient, project_id: int):
    return client.post(f"{PROJECTS}/{project_id}/risk-assessment", json={})


# ---------------------------------------------------------------------------
# Derivation from real findings
# ---------------------------------------------------------------------------
def test_failed_critical_verification_becomes_a_critical_risk(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _upload_json(
        engineer_client,
        project["id"],
        {"security": {"tls_enabled": False}},
        name="security.json",
        category="security_configuration",
    )
    verdict = _run(engineer_client, project["id"], "security.tls_enabled")
    assert verdict["status"] == "failed"

    body = _assess(engineer_client, project["id"]).json()

    assert body["created"] == 1
    risk = body["risks"][0]
    assert risk["rule_key"] == "VRF-FAILED"
    assert risk["risk_category"] == "security_risk"
    assert (risk["probability"], risk["impact"], risk["risk_score"]) == (5, 5, 25)
    assert risk["risk_level"] == "critical"
    assert risk["priority"] == "P1"
    assert risk["status"] == "open"
    assert risk["source_type"] == "verification"
    assert risk["source_id"] == verdict["id"]
    # The recommendation must be usable, not a placeholder.
    assert risk["responsible_role"] == "Security Engineer"
    assert "TLS" in risk["recommended_action"] or "tls" in risk["recommended_action"]
    assert "PASSED" in risk["verification_requirement"]


def test_missing_evidence_becomes_a_compliance_risk(engineer_client: TestClient):
    project = _create_project(engineer_client)
    # No evidence uploaded, so the verdict is BLOCKED - which is a finding.
    _run(engineer_client, project["id"], "recovery.restore_tested")

    body = _assess(engineer_client, project["id"]).json()

    risk = body["risks"][0]
    assert risk["rule_key"] == "EVD-MISSING"
    assert risk["risk_category"] == "compliance_risk"
    assert risk["risk_level"] == "high"
    assert risk["risk_score"] == 16  # 4 x 4: critical-severity rule with no proof


def test_critical_drift_becomes_a_risk_and_medium_drift_does_not(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _upload_json(
        engineer_client,
        project["id"],
        {"storage": {"encryption_enabled": True, "throughput": 100}},
        name="expected.json",
        category="target_infrastructure",
    )
    # Upload as configuration snapshots instead - that is the drift input.
    engineer_client.post(
        f"{PROJECTS}/{project['id']}/configurations",
        json={
            "configuration_name": "target",
            "configuration_type": "storage",
            "side": "expected",
            "environment": "aws",
            "configuration_data": {"storage": {"encryption_enabled": True, "iops": 3000}},
        },
    )
    engineer_client.post(
        f"{PROJECTS}/{project['id']}/configurations",
        json={
            "configuration_name": "target",
            "configuration_type": "storage",
            "side": "actual",
            "environment": "aws",
            "configuration_data": {"storage": {"encryption_enabled": False, "iops": 1000}},
        },
    )
    engineer_client.post(f"{PROJECTS}/{project['id']}/drift-detection", json={})

    body = _assess(engineer_client, project["id"]).json()

    keys = {risk["rule_key"] for risk in body["risks"]}
    # encryption off -> CRITICAL drift -> risk; iops change is HIGH -> also a risk.
    assert keys == {"DRF-CRITICAL", "DRF-HIGH"}
    critical = next(risk for risk in body["risks"] if risk["rule_key"] == "DRF-CRITICAL")
    assert critical["risk_category"] == "infrastructure_risk"
    assert critical["risk_score"] == 20
    assert critical["source_type"] == "drift"


def test_medium_drift_stays_out_of_the_risk_list(engineer_client: TestClient):
    project = _create_project(engineer_client)
    snapshots = [
        # `timeout` and `debug` match no SEC-*, CAP-* or RES-* rule, so both land at
        # MEDIUM/LOW - below the documented risk threshold.
        ("expected", {"app": {"timeout": 30}}),
        ("actual", {"app": {"timeout": 120, "debug": True}}),
    ]
    for side, data in snapshots:
        engineer_client.post(
            f"{PROJECTS}/{project['id']}/configurations",
            json={
                "configuration_name": "app",
                "configuration_type": "application",
                "side": side,
                "environment": "aws",
                "configuration_data": data,
            },
        )
    detection = engineer_client.post(f"{PROJECTS}/{project['id']}/drift-detection", json={}).json()
    assert detection["created"] == 2  # two MEDIUM differences

    body = _assess(engineer_client, project["id"]).json()

    assert body["assessed_findings"] == 0
    assert body["risks"] == []


def test_reassessment_is_idempotent(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _run(engineer_client, project["id"], "security.tls_enabled")
    _run(engineer_client, project["id"], "infra.instance_type_declared")

    first = _assess(engineer_client, project["id"]).json()
    second = _assess(engineer_client, project["id"]).json()

    assert first["created"] == 2
    assert second["created"] == 0
    assert second["unchanged"] == 2
    listing = engineer_client.get(f"{PROJECTS}/{project['id']}/risks").json()
    assert listing["total"] == 2


def test_a_settled_risk_is_not_reopened_by_reassessment(admin_client: TestClient):
    project = _create_project(admin_client)
    _run(admin_client, project["id"], "security.tls_enabled")
    _assess(admin_client, project["id"])
    risk = admin_client.get(f"{PROJECTS}/{project['id']}/risks").json()["items"][0]

    accepted = admin_client.put(
        f"/api/v1/risks/{risk['id']}",
        json={"status": "accepted", "note": "Pilot only; TLS terminates at the edge proxy."},
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "accepted"

    second = _assess(admin_client, project["id"]).json()

    assert second["created"] == 0
    assert second["skipped_settled"] == 1
    still = admin_client.get(f"/api/v1/risks/{risk['id']}").json()
    assert still["status"] == "accepted"


# ---------------------------------------------------------------------------
# Scoring overrides
# ---------------------------------------------------------------------------
def test_axes_can_be_overridden_and_derived_fields_follow(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _run(engineer_client, project["id"], "security.tls_enabled")
    _assess(engineer_client, project["id"])
    risk = engineer_client.get(f"{PROJECTS}/{project['id']}/risks").json()["items"][0]

    response = engineer_client.put(
        f"/api/v1/risks/{risk['id']}", json={"probability": 2, "impact": 3}
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["probability"], body["impact"], body["risk_score"]) == (2, 3, 6)
    assert body["risk_level"] == "medium"
    assert body["severity"] == "medium"
    assert body["priority"] == "P3"


def test_risk_score_cannot_be_written_directly(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _run(engineer_client, project["id"], "security.tls_enabled")
    _assess(engineer_client, project["id"])
    risk = engineer_client.get(f"{PROJECTS}/{project['id']}/risks").json()["items"][0]

    response = engineer_client.put(f"/api/v1/risks/{risk['id']}", json={"risk_score": 1})

    assert response.status_code == 422  # extra="forbid"


# ---------------------------------------------------------------------------
# Assignment, permissions, sign-off
# ---------------------------------------------------------------------------
def test_assigning_a_risk_moves_it_out_of_open(
    engineer_client: TestClient, make_user, auth_headers
):
    project = _create_project(engineer_client)
    _run(engineer_client, project["id"], "security.tls_enabled")
    _assess(engineer_client, project["id"])
    risk = engineer_client.get(f"{PROJECTS}/{project['id']}/risks").json()["items"][0]
    assignee = make_user(UserRole.ENGINEER)

    response = engineer_client.put(f"/api/v1/risks/{risk['id']}", json={"assigned_to": assignee.id})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "assigned"
    assert body["assigned_to"] == assignee.id
    assert body["assignee_username"] == assignee.username


def test_engineer_cannot_close_or_accept_a_risk(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _run(engineer_client, project["id"], "security.tls_enabled")
    _assess(engineer_client, project["id"])
    risk = engineer_client.get(f"{PROJECTS}/{project['id']}/risks").json()["items"][0]

    response = engineer_client.put(
        f"/api/v1/risks/{risk['id']}",
        json={"status": "accepted", "note": "Trying to sign off my own risk here."},
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "risk_signoff_requires_admin"


def test_admin_sign_off_requires_a_note(admin_client: TestClient):
    project = _create_project(admin_client)
    _run(admin_client, project["id"], "security.tls_enabled")
    _assess(admin_client, project["id"])
    risk = admin_client.get(f"{PROJECTS}/{project['id']}/risks").json()["items"][0]

    response = admin_client.put(f"/api/v1/risks/{risk['id']}", json={"status": "closed"})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "risk_note_required"


def test_illegal_status_transition_is_rejected(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _run(engineer_client, project["id"], "security.tls_enabled")
    _assess(engineer_client, project["id"])
    risk = engineer_client.get(f"{PROJECTS}/{project['id']}/risks").json()["items"][0]

    # open -> mitigated is not a legal move: nothing was ever worked on.
    response = engineer_client.put(f"/api/v1/risks/{risk['id']}", json={"status": "mitigated"})

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "invalid_risk_transition"


def test_viewer_cannot_assess_or_update(engineer_client: TestClient, make_user, auth_headers):
    project = _create_project(engineer_client)
    _run(engineer_client, project["id"], "security.tls_enabled")
    _assess(engineer_client, project["id"])
    risk = engineer_client.get(f"{PROJECTS}/{project['id']}/risks").json()["items"][0]

    viewer = make_user(UserRole.VIEWER)
    engineer_client.post(
        f"{PROJECTS}/{project['id']}/members",
        json={"user_id": viewer.id},
        headers=auth_headers(make_user(UserRole.ADMIN)),
    )

    assess = engineer_client.post(
        f"{PROJECTS}/{project['id']}/risk-assessment", json={}, headers=auth_headers(viewer)
    )
    update = engineer_client.put(
        f"/api/v1/risks/{risk['id']}", json={"status": "in_progress"}, headers=auth_headers(viewer)
    )

    assert assess.status_code == 403
    assert update.status_code == 403


def test_risk_from_another_project_is_invisible(
    engineer_client: TestClient, make_user, auth_headers
):
    project = _create_project(engineer_client)
    _run(engineer_client, project["id"], "security.tls_enabled")
    _assess(engineer_client, project["id"])
    risk = engineer_client.get(f"{PROJECTS}/{project['id']}/risks").json()["items"][0]

    outsider = make_user(UserRole.ENGINEER)
    response = engineer_client.get(f"/api/v1/risks/{risk['id']}", headers=auth_headers(outsider))

    assert response.status_code == 404


# ---------------------------------------------------------------------------
# Remediation
# ---------------------------------------------------------------------------
def test_remediation_task_inherits_the_recommendation(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _run(engineer_client, project["id"], "security.tls_enabled")
    _assess(engineer_client, project["id"])
    risk = engineer_client.get(f"{PROJECTS}/{project['id']}/risks").json()["items"][0]

    response = engineer_client.post(f"/api/v1/risks/{risk['id']}/remediation", json={})

    assert response.status_code == 201, response.text
    task = response.json()
    assert task["risk_id"] == risk["id"]
    assert task["priority"] == risk["priority"]
    assert task["owner_role"] == risk["responsible_role"]
    assert task["verification_requirement"] == risk["verification_requirement"]
    assert task["status"] == "open"

    plans = engineer_client.get(f"{PROJECTS}/{project['id']}/remediation-plans").json()
    assert plans["total"] == 1
    assert plans["items"][0]["risk_name"] == risk["risk_name"]
    assert plans["items"][0]["risk_level"] == risk["risk_level"]

    # Creating a plan is also the act of taking ownership.
    assert engineer_client.get(f"/api/v1/risks/{risk['id']}").json()["status"] == "assigned"


def test_summary_counts_open_risks_and_categories(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _upload_json(
        engineer_client,
        project["id"],
        {"security": {"tls_enabled": False}},
        name="security.json",
        category="security_configuration",
    )
    _run(engineer_client, project["id"], "security.tls_enabled")  # FAILED -> 5 x 5
    _run(engineer_client, project["id"], "backup.last_backup_age_hours")  # BLOCKED -> 4 x 3
    _assess(engineer_client, project["id"])

    body = engineer_client.get(f"{PROJECTS}/{project['id']}/risk-summary").json()

    assert body["total"] == 2
    assert body["open_count"] == 2
    assert body["open_critical"] == 1
    assert body["highest_open_score"] == 25
    assert body["by_category"]["security_risk"] == 1
    assert body["by_category"]["compliance_risk"] == 1
    assert len(body["top_open"]) == 2
    assert body["top_open"][0]["risk_score"] >= body["top_open"][1]["risk_score"]


def test_severity_of_a_risk_mirrors_its_level(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _run(engineer_client, project["id"], "performance.p95_latency_ms")
    _assess(engineer_client, project["id"])

    risk = engineer_client.get(f"{PROJECTS}/{project['id']}/risks").json()["items"][0]
    # BLOCKED on a HIGH-severity rule -> 4 x 3 = 12 -> HIGH
    assert risk["risk_level"] == "high"
    assert risk["severity"] == Severity.HIGH.value
