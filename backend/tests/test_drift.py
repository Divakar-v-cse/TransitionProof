"""Phase 8 tests: recursive JSON comparison, severity rules and drift triage.

TWO KINDS OF TEST IN ONE FILE
-----------------------------
The first block tests the **pure engine** directly (no HTTP, no database): given two
documents, exactly these differences. That is where a comparison bug would live, and it
is far easier to reason about than through an API.
The second block tests the **service and permissions** through the real HTTP stack.

KANNADA: ಮೊದಲ ಭಾಗ ಶುದ್ಧ ಎಂಜಿನ್ ಪರೀಕ್ಷೆ (HTTP ಇಲ್ಲ). ಎರಡನೇ ಭಾಗ ನಿಜವಾದ API ಮತ್ತು
ಅನುಮತಿಗಳ ಪರೀಕ್ಷೆ.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.assessment_enums import DriftType, Severity
from app.core.enums import UserRole
from app.verification.drift import classify, compare_configurations

PROJECTS = "/api/v1/projects"


EXPECTED_DOC = {
    "compute": {"instance_type": "t3.medium", "disk_size": 100},
    "storage": {"encryption_enabled": True},
    "network": {"public_ingress_allowed": False},
}

ACTUAL_DOC = {
    "compute": {"instance_type": "t3.small", "disk_size": 50},
    "storage": {"encryption_enabled": False},
    "network": {"public_ingress_allowed": False},
    "audit": {"enabled": True},
}


# ---------------------------------------------------------------------------
# Pure engine
# ---------------------------------------------------------------------------
def test_the_brief_example_produces_three_drifts_with_the_right_severity():
    drifts = compare_configurations(EXPECTED_DOC, ACTUAL_DOC)
    by_path = {drift.configuration_path: drift for drift in drifts}

    assert set(by_path) == {
        "compute.disk_size",
        "compute.instance_type",
        "storage.encryption_enabled",
        "audit",
    }

    encryption = by_path["storage.encryption_enabled"]
    assert encryption.drift_type is DriftType.MODIFIED
    assert encryption.severity is Severity.CRITICAL
    assert encryption.severity_reason.startswith("SEC-1")
    assert (encryption.expected_value, encryption.actual_value) == ("true", "false")

    instance = by_path["compute.instance_type"]
    assert instance.severity is Severity.HIGH
    assert instance.severity_reason.startswith("CAP-1")

    disk = by_path["compute.disk_size"]
    assert disk.severity is Severity.HIGH

    # A whole unexpected top-level block is a resource, not a property.
    assert by_path["audit"].drift_type is DriftType.UNEXPECTED_RESOURCE
    assert by_path["audit"].severity is Severity.MEDIUM


def test_identical_documents_report_nothing():
    assert compare_configurations(EXPECTED_DOC, EXPECTED_DOC) == []


def test_removed_and_added_properties_are_distinguished():
    expected = {"app": {"replicas": 3, "debug": False}}
    actual = {"app": {"replicas": 3, "timeout": 30}}

    drifts = {drift.configuration_path: drift for drift in compare_configurations(expected, actual)}

    assert drifts["app.debug"].drift_type is DriftType.REMOVED
    assert drifts["app.timeout"].drift_type is DriftType.ADDED
    assert drifts["app.timeout"].severity is Severity.LOW  # CFG-3


def test_missing_top_level_resource_is_high():
    drifts = compare_configurations({"database": {"engine": "mysql"}}, {"compute": {}})
    kinds = {(drift.configuration_path, drift.drift_type) for drift in drifts}

    assert ("database", DriftType.MISSING_RESOURCE) in kinds
    assert ("compute", DriftType.UNEXPECTED_RESOURCE) in kinds
    assert next(d for d in drifts if d.configuration_path == "database").severity is Severity.HIGH


def test_named_list_items_are_matched_by_name_not_position():
    expected = {"security_groups": [{"name": "web", "port": 80}, {"name": "db", "port": 3306}]}
    actual = {"security_groups": [{"name": "web", "port": 22}, {"name": "cache", "port": 6379}]}

    drifts = {drift.configuration_path: drift for drift in compare_configurations(expected, actual)}

    assert drifts["security_groups.web.port"].drift_type is DriftType.MODIFIED
    assert drifts["security_groups.db"].drift_type is DriftType.MISSING_RESOURCE
    assert drifts["security_groups.cache"].drift_type is DriftType.UNEXPECTED_RESOURCE


def test_scalar_lists_are_compared_by_index():
    drifts = compare_configurations({"az": ["a", "b", "c"]}, {"az": ["a", "z"]})

    assert [(d.configuration_path, d.drift_type) for d in drifts] == [
        ("az[1]", DriftType.MODIFIED),
        ("az[2]", DriftType.REMOVED),
    ]


def test_public_ingress_turned_on_is_critical():
    drifts = compare_configurations(
        {"network": {"public_ingress_allowed": False}},
        {"network": {"public_ingress_allowed": True}},
    )

    assert drifts[0].severity is Severity.CRITICAL
    # Found by this test: SEC-1 only looked for controls being switched OFF, so opening
    # ingress to the world came out as HIGH. Exposure needs its own rule (SEC-0), because
    # here TRUE is the dangerous value.
    assert drifts[0].severity_reason.startswith("SEC-0")


def test_severity_rule_table_is_deterministic():
    assert classify("network.public_ingress_allowed", DriftType.MODIFIED, True).code == "SEC-0"
    assert classify("storage.encryption_enabled", DriftType.MODIFIED, False).code == "SEC-1"
    assert classify("storage.encryption_enabled", DriftType.MODIFIED, True).code == "SEC-2"
    assert classify("compute.instance_type", DriftType.MODIFIED, "t3.small").code == "CAP-1"
    assert classify("app.timeout", DriftType.ADDED, 30).code == "CFG-3"
    assert classify("app.timeout", DriftType.REMOVED, None).code == "CFG-1"


# ---------------------------------------------------------------------------
# Helpers for the API tests
# ---------------------------------------------------------------------------
def _project_body(name: str) -> dict[str, object]:
    return {
        "project_name": name,
        "source_environment": "On-Premises Linux Server",
        "target_environment": "AWS EC2",
        "application_name": "shop.example.com",
        "database_type": "MySQL",
    }


def _create_project(client: TestClient, name: str = "Drift project") -> dict:
    response = client.post(PROJECTS, json=_project_body(name))
    assert response.status_code == 201, response.text
    return response.json()


def _upload(client: TestClient, project_id: int, side: str, data: dict, **overrides):
    body = {
        "configuration_name": "target-compute",
        "configuration_type": "compute",
        "side": side,
        "environment": "aws-ap-south-1",
        "configuration_data": data,
        **overrides,
    }
    return client.post(f"{PROJECTS}/{project_id}/configurations", json=body)


def _detect(client: TestClient, project_id: int, payload: dict | None = None):
    return client.post(f"{PROJECTS}/{project_id}/drift-detection", json=payload or {})


# ---------------------------------------------------------------------------
# Snapshots
# ---------------------------------------------------------------------------
def test_snapshot_upload_assigns_versions_and_a_checksum(engineer_client: TestClient):
    project = _create_project(engineer_client)

    first = _upload(engineer_client, project["id"], "expected", {"compute": {"instance_type": "t3.medium"}})
    second = _upload(engineer_client, project["id"], "expected", {"compute": {"instance_type": "t3.large"}})

    assert first.status_code == second.status_code == 201
    assert first.json()["version"] == 1
    assert second.json()["version"] == 2
    assert len(first.json()["checksum"]) == 64
    # Same document -> same hash, on any machine.
    third = _upload(
        engineer_client,
        project["id"],
        "actual",
        {"compute": {"instance_type": "t3.medium"}},
        configuration_name="other",
    )
    assert third.json()["checksum"] == first.json()["checksum"]


def test_empty_configuration_is_rejected(engineer_client: TestClient):
    project = _create_project(engineer_client)

    response = _upload(engineer_client, project["id"], "expected", {})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_duplicate_version_is_a_conflict(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _upload(engineer_client, project["id"], "expected", {"a": 1}, version=1)

    response = _upload(engineer_client, project["id"], "expected", {"a": 2}, version=1)

    assert response.status_code == 409


# ---------------------------------------------------------------------------
# Detection
# ---------------------------------------------------------------------------
def test_detection_needs_both_sides(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _upload(engineer_client, project["id"], "expected", {"a": 1})

    response = _detect(engineer_client, project["id"])

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "no_snapshot_pair"


def test_detection_creates_records_and_is_idempotent(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _upload(engineer_client, project["id"], "expected", EXPECTED_DOC)
    _upload(engineer_client, project["id"], "actual", ACTUAL_DOC)

    first = _detect(engineer_client, project["id"]).json()
    second = _detect(engineer_client, project["id"]).json()

    assert first["compared_pairs"] == 1
    assert first["created"] == 4
    assert first["reused"] == 0
    # Re-running must not duplicate four identical problems.
    assert second["created"] == 0
    assert second["reused"] == 4
    assert second["run_id"] != first["run_id"]

    summary = engineer_client.get(f"{PROJECTS}/{project['id']}/drift-summary").json()
    assert summary["total"] == 4
    assert summary["open_count"] == 4
    assert summary["open_critical"] == 1
    assert summary["by_severity"]["critical"] == 1
    assert summary["by_severity"]["high"] == 2
    assert summary["by_severity"]["medium"] == 1
    assert summary["latest_snapshot_version"]["compute:expected"] == 1


def test_pinned_snapshots_of_the_wrong_side_are_rejected(engineer_client: TestClient):
    project = _create_project(engineer_client)
    expected = _upload(engineer_client, project["id"], "expected", {"a": 1}).json()
    actual = _upload(engineer_client, project["id"], "actual", {"a": 2}).json()

    response = _detect(
        engineer_client,
        project["id"],
        {"expected_snapshot_id": actual["id"], "actual_snapshot_id": expected["id"]},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "snapshot_sides_mismatch"


# ---------------------------------------------------------------------------
# Triage
# ---------------------------------------------------------------------------
def test_resolution_requires_a_note(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _upload(engineer_client, project["id"], "expected", EXPECTED_DOC)
    _upload(engineer_client, project["id"], "actual", ACTUAL_DOC)
    drift = _detect(engineer_client, project["id"]).json()["drifts"][0]

    response = engineer_client.put(f"/api/v1/drifts/{drift['id']}", json={"status": "resolved"})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "resolution_note_required"


def test_acknowledge_then_resolve_is_recorded_and_history_is_kept(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _upload(engineer_client, project["id"], "expected", EXPECTED_DOC)
    _upload(engineer_client, project["id"], "actual", ACTUAL_DOC)
    drift = next(
        item
        for item in _detect(engineer_client, project["id"]).json()["drifts"]
        if item["configuration_path"] == "compute.disk_size"
    )

    ack = engineer_client.put(
        f"/api/v1/drifts/{drift['id']}",
        json={"status": "acknowledged", "resolution_note": "Known: volume resized tomorrow."},
    )
    resolved = engineer_client.put(
        f"/api/v1/drifts/{drift['id']}",
        json={"status": "resolved", "resolution_note": "Volume expanded to 100 GiB (CHG-4471)."},
    )

    assert ack.status_code == 200, ack.text
    assert ack.json()["allowed_transitions"] == ["in_progress", "resolved", "accepted_risk"]
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "resolved"
    assert resolved.json()["resolved_at"] is not None
    assert resolved.json()["resolved_by"] is not None

    # A settled record still exists: history is never silently removed.
    listing = engineer_client.get(f"{PROJECTS}/{project['id']}/drifts").json()
    assert listing["total"] == 4
    assert any(item["id"] == drift["id"] and item["status"] == "resolved" for item in listing["items"])


def test_reappearing_drift_after_resolution_creates_a_new_record(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _upload(engineer_client, project["id"], "expected", {"compute": {"disk_size": 100}})
    _upload(engineer_client, project["id"], "actual", {"compute": {"disk_size": 50}})
    first = _detect(engineer_client, project["id"]).json()["drifts"][0]

    engineer_client.put(
        f"/api/v1/drifts/{first['id']}",
        json={"status": "resolved", "resolution_note": "Disk expanded; closing this finding."},
    )
    # Reality regresses: a new actual snapshot says 50 again.
    _upload(engineer_client, project["id"], "actual", {"compute": {"disk_size": 40}})
    second = _detect(engineer_client, project["id"]).json()

    assert second["created"] == 1
    assert second["drifts"][0]["id"] != first["id"]
    assert second["drifts"][0]["actual_value"] == "40"


def test_settled_drift_cannot_be_reopened(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _upload(engineer_client, project["id"], "expected", {"compute": {"disk_size": 100}})
    _upload(engineer_client, project["id"], "actual", {"compute": {"disk_size": 50}})
    drift = _detect(engineer_client, project["id"]).json()["drifts"][0]
    engineer_client.put(
        f"/api/v1/drifts/{drift['id']}",
        json={"status": "accepted_risk", "resolution_note": "Accepted for the pilot; revisit in Q1."},
    )

    response = engineer_client.put(
        f"/api/v1/drifts/{drift['id']}", json={"status": "in_progress"}
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "invalid_drift_transition"


# ---------------------------------------------------------------------------
# Permissions and isolation
# ---------------------------------------------------------------------------
def test_viewer_cannot_upload_a_snapshot(
    engineer_client: TestClient, make_user, auth_headers
):
    project = _create_project(engineer_client)
    viewer = make_user(UserRole.VIEWER)
    engineer_client.post(
        f"{PROJECTS}/{project['id']}/members",
        json={"user_id": viewer.id},
        headers=auth_headers(make_user(UserRole.ADMIN)),
    )

    response = engineer_client.post(
        f"{PROJECTS}/{project['id']}/configurations",
        json={
            "configuration_name": "x",
            "configuration_type": "compute",
            "side": "expected",
            "environment": "aws",
            "configuration_data": {"a": 1},
        },
        headers=auth_headers(viewer),
    )

    assert response.status_code == 403


def test_drift_from_another_project_is_invisible(engineer_client: TestClient, make_user, auth_headers):
    project = _create_project(engineer_client)
    _upload(engineer_client, project["id"], "expected", {"compute": {"disk_size": 100}})
    _upload(engineer_client, project["id"], "actual", {"compute": {"disk_size": 50}})
    drift = _detect(engineer_client, project["id"]).json()["drifts"][0]

    outsider = make_user(UserRole.ENGINEER)
    response = engineer_client.get(f"/api/v1/drifts/{drift['id']}", headers=auth_headers(outsider))

    assert response.status_code == 404
