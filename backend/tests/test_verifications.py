"""Phase 7 tests: the verification engine, its permissions and its honesty.

THE TESTS THAT MATTER MOST
--------------------------
`test_execute_passes_...` and `test_execute_fails_...` are the point of the engine.
`test_execute_blames_nobody_without_evidence` and
`test_execute_needs_review_for_a_screenshot` are the point of *this* product: a verdict
of PASSED requires a value that was actually compared - never the mere existence of a
file, and never a guess in the absence of one.

KANNADA: ಈ ಫೈಲ್‌ನಲ್ಲಿ ಮುಖ್ಯವಾದುದು - ಪುರಾವೆ ಇಲ್ಲದಿದ್ದರೆ BLOCKED, ಓದಲಾಗದಿದ್ದರೆ
NEEDS_REVIEW, ಮತ್ತು ನಿಜವಾಗಿ ಹೋಲಿಸಿದಾಗ ಮಾತ್ರ PASSED.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.core.enums import UserRole

PROJECTS = "/api/v1/projects"
VERIFICATIONS = "/api/v1/verifications"
RULES = "/api/v1/verification-rules"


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


def _create_project(client: TestClient, name: str = "Checkout cutover") -> dict:
    response = client.post(PROJECTS, json=_project_body(name))
    assert response.status_code == 201, response.text
    return response.json()


def _upload(
    client: TestClient,
    project_id: int,
    *,
    name: str,
    content: bytes,
    content_type: str,
    category: str,
) -> dict:
    response = client.post(
        f"{PROJECTS}/{project_id}/evidence",
        files={"file": (name, content, content_type)},
        data={"category": category},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _upload_json(
    client: TestClient, project_id: int, payload: dict, *, name: str, category: str
) -> dict:
    return _upload(
        client,
        project_id,
        name=name,
        content=json.dumps(payload).encode(),
        content_type="application/json",
        category=category,
    )


def _register(client: TestClient, project_id: int, rule_key: str, **extra) -> dict:
    response = client.post(
        f"{PROJECTS}/{project_id}/verifications", json={"rule_key": rule_key, **extra}
    )
    assert response.status_code == 201, response.text
    return response.json()


def _execute(client: TestClient, verification_id: int):
    return client.post(f"{VERIFICATIONS}/{verification_id}/execute")


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------
def test_create_takes_its_defaults_from_the_rule(engineer_client: TestClient):
    project = _create_project(engineer_client)

    body = _register(engineer_client, project["id"], "security.tls_enabled")

    assert body["status"] == "pending"
    assert body["verification_type"] == "security_verification"
    assert body["severity"] == "critical"
    assert body["verification_name"] == "TLS is enabled in transit"
    assert body["expected_result"] == "security.tls_enabled == true"
    assert body["actual_result"] is None
    assert body["verified_by"] is None
    # A fresh check has not been executed, and the API says so rather than implying a
    # verdict: the only legal move is into progress (or to a blocked/needs-review state).
    assert "in_progress" in body["allowed_transitions"]


def test_unknown_rule_is_rejected(engineer_client: TestClient):
    project = _create_project(engineer_client)

    response = engineer_client.post(
        f"{PROJECTS}/{project['id']}/verifications", json={"rule_key": "security.no_such_rule"}
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unknown_rule"


def test_one_rule_cannot_be_registered_twice(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _register(engineer_client, project["id"], "security.tls_enabled")

    response = engineer_client.post(
        f"{PROJECTS}/{project['id']}/verifications", json={"rule_key": "security.tls_enabled"}
    )

    assert response.status_code == 409


def test_rule_catalogue_publishes_the_real_engine(engineer_client: TestClient):
    response = engineer_client.get(RULES)

    assert response.status_code == 200
    rules = response.json()
    assert len(rules) == 12
    keys = {rule["rule_key"] for rule in rules}
    assert {"security.tls_enabled", "recovery.restore_tested"} <= keys
    # The catalogue must state the comparison, otherwise a UI cannot explain a failure.
    tls = next(rule for rule in rules if rule["rule_key"] == "security.tls_enabled")
    assert tls["expected"] == "security.tls_enabled == true"
    assert tls["evidence_categories"] == ["security_configuration"]


# ---------------------------------------------------------------------------
# Execution - the three honest outcomes
# ---------------------------------------------------------------------------
def test_execute_blames_nobody_without_evidence(engineer_client: TestClient):
    project = _create_project(engineer_client)
    verification = _register(engineer_client, project["id"], "security.tls_enabled")

    response = _execute(engineer_client, verification["id"])

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "blocked"
    assert body["details"]["reason"] == "evidence_missing"
    assert "No evidence" in body["actual_result"]
    assert body["verified_by"] is not None  # the run is attributed even when it fails


def test_execute_passes_when_the_document_agrees(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _upload_json(
        engineer_client,
        project["id"],
        {"security": {"tls_enabled": True, "public_ingress_allowed": False}},
        name="security-config.json",
        category="security_configuration",
    )
    verification = _register(engineer_client, project["id"], "security.tls_enabled")

    body = _execute(engineer_client, verification["id"]).json()

    assert body["status"] == "passed"
    assert body["actual_result"] == "true"
    assert body["expected_result"] == "security.tls_enabled == true"
    assert body["verification_date"] is not None
    assert body["details"]["reason"] == "value_match"


def test_execute_fails_when_the_document_disagrees(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _upload_json(
        engineer_client,
        project["id"],
        {"security": {"tls_enabled": False}},
        name="security-config.json",
        category="security_configuration",
    )
    verification = _register(engineer_client, project["id"], "security.tls_enabled")

    body = _execute(engineer_client, verification["id"]).json()

    assert body["status"] == "failed"
    assert body["actual_result"] == "false"
    assert body["details"]["reason"] == "value_mismatch"
    # `actual_result` is the raw observation; the sentence lives in `explanation`.
    assert body["actual_result"] == "false"
    assert "must be true" in body["explanation"]


def test_execute_needs_review_for_a_screenshot(engineer_client: TestClient):
    """A PNG cannot prove a boolean. It is evidence of record, not of configuration."""
    project = _create_project(engineer_client)
    _upload(
        engineer_client,
        project["id"],
        name="console.png",
        content=b"\x89PNG\r\n\x1a\n" + b"\x00" * 32,
        content_type="image/png",
        category="security_configuration",
    )
    verification = _register(engineer_client, project["id"], "security.tls_enabled")

    body = _execute(engineer_client, verification["id"]).json()

    assert body["status"] == "needs_review"
    assert body["details"]["reason"] == "unsupported_format"
    assert "JSON" in body["actual_result"]


def test_execute_needs_review_when_the_field_is_absent(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _upload_json(
        engineer_client,
        project["id"],
        {"security": {"public_ingress_allowed": False}},
        name="partial.json",
        category="security_configuration",
    )
    verification = _register(engineer_client, project["id"], "security.tls_enabled")

    body = _execute(engineer_client, verification["id"]).json()

    assert body["status"] == "needs_review"
    assert body["details"]["reason"] == "field_missing"


def test_execute_rejects_invalid_json(engineer_client: TestClient):
    project = _create_project(engineer_client)
    # `{oops` is valid UTF-8, so Phase 6's parser-level check (which requires parseable
    # JSON) would refuse it at upload. Store it as .txt to reach the engine instead.
    _upload(
        engineer_client,
        project["id"],
        name="broken.txt",
        content=b"{oops",
        content_type="text/plain",
        category="security_configuration",
    )
    verification = _register(engineer_client, project["id"], "security.tls_enabled")

    body = _execute(engineer_client, verification["id"]).json()

    assert body["status"] == "needs_review"
    assert body["details"]["reason"] == "wrong_document_kind"


def test_csv_rule_passes_when_every_row_is_healthy(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _upload(
        engineer_client,
        project["id"],
        name="validation.csv",
        content=b"host,status\nweb-01,ok\nweb-02,healthy\n",
        content_type="text/csv",
        category="validation_report",
    )
    verification = _register(engineer_client, project["id"], "application.validation_rows_healthy")

    body = _execute(engineer_client, verification["id"]).json()

    assert body["status"] == "passed"
    assert "2 row(s)" in body["actual_result"]


def test_csv_rule_reports_the_offending_rows(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _upload(
        engineer_client,
        project["id"],
        name="validation.csv",
        content=b"host,status\nweb-01,ok\nweb-02,error\nweb-03,timeout\n",
        content_type="text/csv",
        category="validation_report",
    )
    verification = _register(engineer_client, project["id"], "application.validation_rows_healthy")

    body = _execute(engineer_client, verification["id"]).json()

    assert body["status"] == "failed"
    assert "2 of 3" in body["actual_result"]
    assert "line 3=error" in body["actual_result"]


def test_execute_is_idempotent_for_the_same_evidence(engineer_client: TestClient):
    """Running twice must not flip a verdict or silently change counts."""
    project = _create_project(engineer_client)
    _upload_json(
        engineer_client,
        project["id"],
        {"security": {"tls_enabled": True}},
        name="security.json",
        category="security_configuration",
    )
    verification = _register(engineer_client, project["id"], "security.tls_enabled")

    first = _execute(engineer_client, verification["id"]).json()
    second = _execute(engineer_client, verification["id"]).json()

    assert first["status"] == second["status"] == "passed"


# ---------------------------------------------------------------------------
# History
# ---------------------------------------------------------------------------
def test_history_records_every_state_change(engineer_client: TestClient):
    project = _create_project(engineer_client)
    verification = _register(engineer_client, project["id"], "security.tls_enabled")
    _execute(engineer_client, verification["id"])

    response = engineer_client.get(f"{VERIFICATIONS}/{verification['id']}/history")

    assert response.status_code == 200
    events = response.json()
    assert [event["to_status"] for event in events] == ["pending", "in_progress", "blocked"]
    assert events[1]["reason"] == "execution_started"
    assert events[2]["reason"] == "evidence_missing"
    assert events[0]["actor_id"] is not None


# ---------------------------------------------------------------------------
# Permissions
# ---------------------------------------------------------------------------
def test_viewer_may_not_register_a_verification(
    engineer_client: TestClient,
    make_user,
    auth_headers,
):
    project = _create_project(engineer_client)
    viewer = make_user(UserRole.VIEWER)
    engineer_client.post(
        f"{PROJECTS}/{project['id']}/members",
        json={"user_id": viewer.id},
        headers=auth_headers(make_user(UserRole.ADMIN)),
    )

    response = engineer_client.post(
        f"{PROJECTS}/{project['id']}/verifications",
        json={"rule_key": "security.tls_enabled"},
        headers=auth_headers(viewer),
    )

    assert response.status_code == 403
    # The role gate answers before the project check (401 -> 403 ordering, ADR-010), so
    # a viewer never reaches `read_only_project`. Both are correct; this documents which
    # one a real request sees.
    assert response.json()["error"]["code"] == "insufficient_role"


def test_viewer_may_read_but_not_execute(
    engineer_client: TestClient,
    make_user,
    auth_headers,
):
    project = _create_project(engineer_client)
    verification = _register(engineer_client, project["id"], "security.tls_enabled")
    viewer = make_user(UserRole.VIEWER)
    admin = make_user(UserRole.ADMIN)
    engineer_client.post(
        f"{PROJECTS}/{project['id']}/members",
        json={"user_id": viewer.id},
        headers=auth_headers(admin),
    )

    read = engineer_client.get(
        f"{VERIFICATIONS}/{verification['id']}", headers=auth_headers(viewer)
    )
    executed = engineer_client.post(
        f"{VERIFICATIONS}/{verification['id']}/execute", headers=auth_headers(viewer)
    )

    assert read.status_code == 200
    assert executed.status_code == 403


def test_a_verification_from_another_project_is_invisible(
    engineer_client: TestClient, auth_headers, make_user
):
    """IDOR guard: holding the id is not permission."""
    project = _create_project(engineer_client, "Team A migration")
    verification = _register(engineer_client, project["id"], "security.tls_enabled")

    outsider = make_user(UserRole.ENGINEER)
    response = engineer_client.get(
        f"{VERIFICATIONS}/{verification['id']}", headers=auth_headers(outsider)
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_engineer_cannot_write_a_passed_verdict(engineer_client: TestClient):
    """The engine decides PASSED; an engineer may not type it."""
    project = _create_project(engineer_client)
    verification = _register(engineer_client, project["id"], "security.tls_enabled")

    response = engineer_client.put(
        f"{VERIFICATIONS}/{verification['id']}", json={"status": "passed"}
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "manual_status_requires_admin"


def test_admin_override_needs_written_justification(admin_client: TestClient):
    project = _create_project(admin_client)
    verification = _register(admin_client, project["id"], "security.tls_enabled")

    response = admin_client.put(
        f"{VERIFICATIONS}/{verification['id']}", json={"status": "passed"}
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "override_requires_justification"


def test_admin_override_is_allowed_and_recorded(admin_client: TestClient):
    project = _create_project(admin_client)
    verification = _register(admin_client, project["id"], "security.tls_enabled")

    response = admin_client.put(
        f"{VERIFICATIONS}/{verification['id']}",
        json={
            "status": "passed",
            "remarks": "TLS verified manually against the ALB listener screenshot (ticket OPS-91).",
        },
    )

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "passed"

    history = admin_client.get(f"{VERIFICATIONS}/{verification['id']}/history").json()
    assert [event["reason"] for event in history] == [
        "created",
        "manual_review_started",
        "manual_override",
    ]
    assert "OPS-91" in history[-1]["note"]


def test_illegal_transition_is_a_conflict(admin_client: TestClient):
    project = _create_project(admin_client)
    verification = _register(admin_client, project["id"], "security.tls_enabled")
    admin_client.put(
        f"{VERIFICATIONS}/{verification['id']}",
        json={"status": "needs_review", "remarks": "Waiting for the network team to confirm."},
    )

    # needs_review -> needs_review is allowed (idempotent); needs_review -> blocked is not.
    response = admin_client.put(
        f"{VERIFICATIONS}/{verification['id']}",
        json={"status": "pending", "remarks": "Trying to go backwards on purpose."},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "invalid_verification_transition"


def test_pinned_evidence_must_belong_to_the_same_project(engineer_client: TestClient):
    first = _create_project(engineer_client, "Project one")
    second = _create_project(engineer_client, "Project two")
    foreign = _upload_json(
        engineer_client,
        second["id"],
        {"security": {"tls_enabled": True}},
        name="security.json",
        category="security_configuration",
    )

    response = engineer_client.post(
        f"{PROJECTS}/{first['id']}/verifications",
        json={"rule_key": "security.tls_enabled", "evidence_id": foreign["id"]},
    )

    assert response.status_code == 404


# ---------------------------------------------------------------------------
# Summary and filters
# ---------------------------------------------------------------------------
def test_summary_is_null_before_anything_is_registered(engineer_client: TestClient):
    project = _create_project(engineer_client)

    body = engineer_client.get(f"{PROJECTS}/{project['id']}/verification-summary").json()

    assert body["total"] == 0
    # null, not 0 and not 100: no claim can be made from no data.
    assert body["pass_rate_pct"] is None
    assert body["last_executed_at"] is None


def test_summary_counts_reality(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _upload_json(
        engineer_client,
        project["id"],
        {"security": {"tls_enabled": True, "public_ingress_allowed": True}},
        name="security.json",
        category="security_configuration",
    )
    tls = _register(engineer_client, project["id"], "security.tls_enabled")
    ingress = _register(engineer_client, project["id"], "security.public_ingress_disabled")
    _register(engineer_client, project["id"], "backup.last_backup_age_hours")
    _execute(engineer_client, tls["id"])
    _execute(engineer_client, ingress["id"])

    body = engineer_client.get(f"{PROJECTS}/{project['id']}/verification-summary").json()

    assert body["total"] == 3
    assert body["by_status"]["passed"] == 1
    assert body["by_status"]["failed"] == 1
    assert body["by_status"]["pending"] == 1
    assert body["pass_rate_pct"] == pytest.approx(33.33)
    assert body["blocking_count"] == 1
    assert [item["rule_key"] for item in body["failed_verifications"]] == [
        "security.public_ingress_disabled"
    ]
    assert body["last_executed_at"] is not None

    security = next(
        item for item in body["by_type"] if item["verification_type"] == "security_verification"
    )
    assert security["total"] == 2
    assert security["passed"] == 1
    assert security["failed"] == 1


def test_list_filters_by_type_and_status(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _register(engineer_client, project["id"], "security.tls_enabled")
    _register(engineer_client, project["id"], "recovery.restore_tested")

    response = engineer_client.get(
        f"{PROJECTS}/{project['id']}/verifications",
        params={"verification_type": "recovery_verification"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1
    assert body["items"][0]["rule_key"] == "recovery.restore_tested"
