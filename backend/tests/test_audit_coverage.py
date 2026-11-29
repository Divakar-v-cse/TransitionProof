"""Phase 12 follow-up: does every important action actually leave an audit row?

WHY THIS FILE EXISTS
--------------------
`test_reports.py` proves the audit *plumbing* works: one row is written, secrets are
scrubbed, a viewer cannot read the trail. It does not prove the trail is *complete*.
A hook that was never wired is invisible to those tests, because "no row" and "no
reason to write a row" look identical.

This file walks one realistic migration and then asks the trail to account for itself.
Every action asserted below is produced by a real HTTP request, so a removed hook fails
here rather than silently leaving a gap in production.

KANNADA: ಇಲ್ಲಿ ನಾವು ಒಂದು ನಿಜವಾದ migration ಕೆಲಸವನ್ನು ಮಾಡಿ, ನಂತರ audit trail ಗೆ
"ನೀನು ಎಲ್ಲವನ್ನೂ ದಾಖಲಿಸಿದ್ದೀಯಾ?" ಎಂದು ಕೇಳುತ್ತೇವೆ. Hook ತೆಗೆದುಹಾಕಿದರೆ ಈ test fail ಆಗುತ್ತದೆ.

ONE CLIENT, ONE HEADER
----------------------
`admin_client`, `engineer_client` and `viewer_client` all wrap the *same* `db_client`
object, so asking for two of them in one test overwrites the `Authorization` header.
Every test here takes exactly one client fixture and switches identity explicitly.
"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.core.enums import UserRole

PROJECTS = "/api/v1/projects"

# Actions that a complete trail must contain after the workflow below.
EXPECTED_ACTIONS = {
    "project.created",
    "project.updated",
    "evidence.uploaded",
    "evidence.updated",
    "configuration.snapshot_created",
    "drift.detected",
    "drift.status_changed",
    "risk.assessed",
    "risk.updated",
    "remediation.created",
    "readiness.assessed",
    "verification.executed",
}


def _project_body(name: str) -> dict[str, object]:
    return {
        "project_name": name,
        "source_environment": "On-Premises Linux Server",
        "target_environment": "AWS EC2",
        "application_name": "shop.example.com",
        "database_type": "MySQL",
    }


def _actions(client: TestClient, project_id: int, limit: int = 100) -> list[str]:
    response = client.get(f"{PROJECTS}/{project_id}/audit-logs", params={"limit": limit})
    assert response.status_code == 200, response.text
    return [row["action"] for row in response.json()["items"]]


def _run_full_workflow(client: TestClient) -> dict:
    """One project, driven from creation to remediation. Returns useful ids."""
    project = client.post(PROJECTS, json=_project_body("Audit coverage migration"))
    assert project.status_code == 201, project.text
    project_id = project.json()["id"]

    # project.updated - rename the project.
    updated = client.put(
        f"{PROJECTS}/{project_id}",
        json={**_project_body("Audit coverage migration"), "description": "Trail test."},
    )
    assert updated.status_code == 200, updated.text

    # evidence.uploaded - one security document with a failing control.
    uploaded = client.post(
        f"{PROJECTS}/{project_id}/evidence",
        files={
            "file": (
                "security.json",
                json.dumps({"security": {"tls_enabled": True, "public_ingress_allowed": True}}).encode(),
                "application/json",
            )
        },
        data={"category": "security_configuration"},
    )
    assert uploaded.status_code == 201, uploaded.text
    evidence_id = uploaded.json()["id"]

    # evidence.updated - metadata only, no new file.
    changed = client.put(
        f"/api/v1/evidence/{evidence_id}",
        json={"description": "Exported from the security console at cutover."},
    )
    assert changed.status_code == 200, changed.text

    # verification.executed
    verification = client.post(
        f"{PROJECTS}/{project_id}/verifications", json={"rule_key": "security.tls_enabled"}
    )
    assert verification.status_code == 201, verification.text
    executed = client.post(f"/api/v1/verifications/{verification.json()['id']}/execute")
    assert executed.status_code == 200, executed.text

    # configuration.snapshot_created x2, then drift.detected
    for side, data in (
        ("expected", {"storage": {"encryption_enabled": True}}),
        ("actual", {"storage": {"encryption_enabled": False}}),
    ):
        snapshot = client.post(
            f"{PROJECTS}/{project_id}/configurations",
            json={
                "configuration_name": "target-storage",
                "configuration_type": "storage",
                "side": side,
                "environment": "aws-ap-south-1",
                "configuration_data": data,
            },
        )
        assert snapshot.status_code == 201, snapshot.text

    detection = client.post(f"{PROJECTS}/{project_id}/drift-detection", json={})
    assert detection.status_code in (200, 201), detection.text
    drift_id = detection.json()["drifts"][0]["id"]

    # risk.assessed - run while the CRITICAL drift is still open, so the rules have
    # something to turn into a risk. Assessing after resolving it produces zero
    # findings and would leave the update/remediation hooks untested.
    assessment = client.post(f"{PROJECTS}/{project_id}/risk-assessment", json={})
    assert assessment.status_code in (200, 201), assessment.text
    risks = assessment.json()["risks"]
    assert risks, assessment.text
    risk_id = risks[0]["id"]

    # drift.status_changed
    resolved = client.put(
        f"/api/v1/drifts/{drift_id}",
        json={"status": "resolved", "resolution_note": "Encryption re-enabled by the platform team."},
    )
    assert resolved.status_code == 200, resolved.text

    # risk.updated
    acknowledged = client.put(f"/api/v1/risks/{risk_id}", json={"status": "in_progress"})
    assert acknowledged.status_code == 200, acknowledged.text

    # remediation.created
    task = client.post(f"/api/v1/risks/{risk_id}/remediation", json={})
    assert task.status_code == 201, task.text

    # readiness.assessed
    readiness = client.post(f"{PROJECTS}/{project_id}/readiness-assessment", json={})
    assert readiness.status_code == 201, readiness.text

    return {"project_id": project_id, "evidence_id": evidence_id, "risk_id": risk_id}


# ---------------------------------------------------------------------------
# Coverage
# ---------------------------------------------------------------------------
def test_a_full_workflow_writes_one_row_per_action(engineer_client: TestClient):
    ids = _run_full_workflow(engineer_client)
    actions = _actions(engineer_client, ids["project_id"])

    missing = EXPECTED_ACTIONS - set(actions)
    assert not missing, f"no audit row was written for: {sorted(missing)}"

    # The trail is append-only and ordered newest-first, so the run above appears in
    # reverse. This is the chronology check: the newest row is the readiness assessment.
    assert actions[0] == "readiness.assessed"


def test_every_row_names_its_actor_and_target(engineer_client: TestClient):
    ids = _run_full_workflow(engineer_client)

    response = engineer_client.get(f"{PROJECTS}/{ids['project_id']}/audit-logs")
    assert response.status_code == 200, response.text
    rows = response.json()["items"]

    assert rows, "the trail is empty"
    for row in rows:
        assert row["user_id"] is not None, f"{row['action']} has no actor"
        assert row["username"], f"{row['action']} cannot name its actor"
        assert row["project_id"] == ids["project_id"]
        assert row["timestamp"]


def test_the_trail_never_stores_file_content_or_credentials(engineer_client: TestClient):
    """A payload is metadata. If a hook ever passes a document body, this fails."""
    ids = _run_full_workflow(engineer_client)

    rows = engineer_client.get(
        f"{PROJECTS}/{ids['project_id']}/audit-logs", params={"limit": 100}
    ).json()["items"]

    forbidden_keys = {"password", "token", "secret", "authorization", "api_key", "content"}
    for row in rows:
        payload = row["payload"] or {}
        assert not (forbidden_keys & {key.lower() for key in payload}), row["action"]

        # No row may carry a large blob: descriptions and free-text values are short.
        serialised = json.dumps(payload)
        assert len(serialised) < 500, f"{row['action']} carries {len(serialised)} chars"

        # The uploaded document's own body must never appear anywhere in the row.
        assert "public_ingress_allowed" not in json.dumps(row)


def test_the_trail_survives_an_action_that_fails(engineer_client: TestClient):
    """A rejected request must not be recorded as if it happened."""
    project = engineer_client.post(PROJECTS, json=_project_body("Failure trail")).json()
    before = len(_actions(engineer_client, project["id"]))

    # Duplicate name -> 409, nothing created.
    conflict = engineer_client.post(PROJECTS, json=_project_body("Failure trail"))
    assert conflict.status_code == 409, conflict.text

    after = _actions(engineer_client, project["id"])
    assert len(after) == before, f"a rejected request wrote a row: {after}"


# ---------------------------------------------------------------------------
# Authorisation of the trail itself
# ---------------------------------------------------------------------------
def test_a_non_member_cannot_read_the_trail_and_gets_404(
    engineer_client: TestClient, make_user, auth_headers
):
    """Invisible must be indistinguishable from non-existent."""
    ids = _run_full_workflow(engineer_client)

    outsider = make_user(UserRole.ENGINEER)
    response = engineer_client.get(
        f"{PROJECTS}/{ids['project_id']}/audit-logs", headers=auth_headers(outsider)
    )

    assert response.status_code == 404, response.text


def test_a_viewer_member_can_read_the_trail(
    engineer_client: TestClient, make_user, auth_headers
):
    """Read-only role: the trail is a read, so a viewer is allowed to see it."""
    ids = _run_full_workflow(engineer_client)

    viewer = make_user(UserRole.VIEWER)
    engineer_client.post(
        f"{PROJECTS}/{ids['project_id']}/members",
        json={"user_id": viewer.id},
        headers=auth_headers(make_user(UserRole.ADMIN)),
    )

    response = engineer_client.get(
        f"{PROJECTS}/{ids['project_id']}/audit-logs", headers=auth_headers(viewer)
    )
    assert response.status_code == 200, response.text
    assert response.json()["total"] > 0


def test_the_trail_can_be_narrowed_to_one_activity(
    engineer_client: TestClient,
):
    ids = _run_full_workflow(engineer_client)

    response = engineer_client.get(
        f"{PROJECTS}/{ids['project_id']}/audit-logs", params={"action": "readiness"}
    )
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] >= 1
    assert {row["action"] for row in body["items"]} == {"readiness.assessed"}


