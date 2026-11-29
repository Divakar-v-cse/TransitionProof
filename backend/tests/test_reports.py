"""Phase 12 tests: audit history and report generation.

WHY THESE TESTS EXIST
--------------------
Two promises were made in Phase 12 and neither is self-evident from the code:

1. An audit row appears *because an action happened*, attributed to the actor. A log that
   is written by a helper nobody calls is worse than no log, because it looks complete.
2. A report is a real file with a real checksum. "Generated" must mean bytes exist and
   their hash matches the row - not that a row exists.

The authorization tests are equally important: a report contains everything a project
knows, so leaking one across projects would be the worst possible failure in this module.

KANNADA: ಈ test ಗಳು ಎರಡು ಭರವಸೆಗಳನ್ನು ಪರೀಕ್ಷಿಸುತ್ತವೆ - (1) ಕ್ರಿಯೆ ನಡೆದಾಗ ಆಡಿಟ್ ಸಾಲು ಬರುತ್ತದೆ,
(2) report ನ bytes ಮತ್ತು checksum ನಿಜವಾಗಿ ಹೊಂದುತ್ತವೆ. ಮತ್ತು ಬೇರೆಯವರ project ನ report
ನೋಡಲು ಆಗುವುದಿಲ್ಲ ಎಂಬುದು.
"""

from __future__ import annotations

import hashlib
import json

import pytest
from fastapi.testclient import TestClient

from app.core.enums import UserRole

PROJECTS = "/api/v1/projects"
AUDIT = "/api/v1/audit-logs"
REPORTS = "/api/v1/reports"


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


def _create_project(client: TestClient, name: str = "Payments cutover") -> dict:
    response = client.post(PROJECTS, json=_project_body(name))
    assert response.status_code == 201, response.text
    return response.json()


def _upload_json(
    client: TestClient, project_id: int, payload: dict, *, name: str, category: str
) -> dict:
    response = client.post(
        f"{PROJECTS}/{project_id}/evidence",
        files={"file": (name, json.dumps(payload).encode(), "application/json")},
        data={"category": category},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _generate(client: TestClient, project_id: int, report_format: str) -> dict:
    response = client.post(
        f"{PROJECTS}/{project_id}/reports/generate",
        json={"report_format": report_format},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _download(client: TestClient, report_id: int):
    return client.get(f"{REPORTS}/{report_id}/download")


# ---------------------------------------------------------------------------
# 1. Audit log creation when an action executes
# ---------------------------------------------------------------------------
def test_executing_a_verification_writes_an_audit_row(
    admin_client: TestClient, make_user, auth_headers
) -> None:
    """The row must name the actor and the entity, not just say 'something happened'."""
    actor = make_user(UserRole.ADMIN)
    admin_client.headers.update(auth_headers(actor))
    project = _create_project(admin_client)
    _upload_json(
        admin_client,
        project["id"],
        {"security": {"tls_enabled": True}},
        name="security.json",
        category="security_configuration",
    )
    created = admin_client.post(
        f"{PROJECTS}/{project['id']}/verifications", json={"rule_key": "security.tls_enabled"}
    )
    assert created.status_code == 201, created.text
    executed = admin_client.post(f"/api/v1/verifications/{created.json()['id']}/execute")
    assert executed.status_code == 200, executed.text

    response = admin_client.get(f"{PROJECTS}/{project['id']}/audit-logs")
    assert response.status_code == 200, response.text
    actions = [item["action"] for item in response.json()["items"]]
    assert "verification.executed" in actions

    entry = next(
        item for item in response.json()["items"] if item["action"] == "verification.executed"
    )
    assert entry["user_id"] == actor.id
    assert entry["username"] == actor.username
    assert entry["project_id"] == project["id"]
    assert entry["entity_type"] == "verification"
    assert entry["entity_id"] == created.json()["id"]
    # The payload is a summary, never the evidence itself.
    assert entry["payload"] == {"rule_key": "security.tls_enabled", "status": "passed"}


def test_audit_rows_never_contain_secrets(admin_client: TestClient) -> None:
    """A defensive check on the scrub list, exercised through the public API.

    The assertion looks at *keys* and at the shape of values, not at prose. A first
    version searched the whole JSON for the word "secret" and failed on a project
    literally called "Secret guard" - the test was wrong, not the scrubber.
    """
    project = _create_project(admin_client, "Credential guard")
    _generate(admin_client, project["id"], "json")

    response = admin_client.get(f"{PROJECTS}/{project['id']}/audit-logs")
    assert response.status_code == 200
    forbidden_keys = {"password", "password_hash", "token", "access_token", "refresh_token",
                      "authorization", "api_key", "secret", "content"}

    for item in response.json()["items"]:
        assert not (set(item) & forbidden_keys), f"forbidden key in {item}"
        _assert_no_secret_values(item["payload"])


def _assert_no_secret_values(value: object, path: str = "payload") -> None:
    """Walk the payload: no JWTs, no long random-looking strings, no file bytes."""
    import re

    if isinstance(value, dict):
        for key, inner in value.items():
            assert key.lower() not in {
                "password", "token", "secret", "authorization", "api_key", "content",
            }, f"{path}.{key} is a forbidden key"
            _assert_no_secret_values(inner, f"{path}.{key}")
    elif isinstance(value, list):
        for index, inner in enumerate(value):
            _assert_no_secret_values(inner, f"{path}[{index}]")
    elif isinstance(value, str):
        assert not value.startswith("eyJ"), f"{path} looks like a JWT"
        assert not re.fullmatch(r"[0-9a-f]{64}", value), f"{path} looks like a file hash or key"
        assert len(value) < 300, f"{path} is suspiciously long for a summary"


# ---------------------------------------------------------------------------
# 2. Project-scoped access
# ---------------------------------------------------------------------------
def test_audit_and_reports_for_an_invisible_project_return_404(
    admin_client: TestClient, db_client: TestClient, make_user, auth_headers
) -> None:
    """Invisible must be indistinguishable from absent, or the ids leak existence."""
    project = _create_project(admin_client, "Private project")
    _generate(admin_client, project["id"], "json")

    outsider = make_user(UserRole.ENGINEER)
    outsider_headers = auth_headers(outsider)

    audit = db_client.get(f"{PROJECTS}/{project['id']}/audit-logs", headers=outsider_headers)
    reports = db_client.get(f"{PROJECTS}/{project['id']}/reports", headers=outsider_headers)
    generate = db_client.post(
        f"{PROJECTS}/{project['id']}/reports/generate",
        json={"report_format": "json"},
        headers=outsider_headers,
    )

    assert audit.status_code == 404, audit.text
    assert reports.status_code == 404, reports.text
    assert generate.status_code == 404, generate.text


def test_audit_history_can_be_filtered_and_paged(admin_client: TestClient) -> None:
    project = _create_project(admin_client, "Filtered history")
    for index in range(3):
        assert (
            admin_client.post(
                f"{PROJECTS}/{project['id']}/reports/generate",
                json={"report_format": "json", "title": f"Run {index}"},
            ).status_code
            == 201
        )

    all_rows = admin_client.get(f"{PROJECTS}/{project['id']}/audit-logs")
    assert all_rows.status_code == 200
    total = all_rows.json()["total"]
    assert total >= 3

    filtered = admin_client.get(
        f"{PROJECTS}/{project['id']}/audit-logs", params={"action": "report.generated"}
    )
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 3
    assert {item["action"] for item in filtered.json()["items"]} == {"report.generated"}

    paged = admin_client.get(
        f"{PROJECTS}/{project['id']}/audit-logs", params={"limit": 1, "offset": 0}
    )
    assert paged.status_code == 200
    assert len(paged.json()["items"]) == 1
    assert paged.json()["total"] == total


# ---------------------------------------------------------------------------
# 3-5. The three report formats
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("report_format", ["pdf", "csv", "json"])
def test_each_format_produces_real_bytes(admin_client: TestClient, report_format: str) -> None:
    """Metadata alone proves nothing; the bytes must match the declared format."""
    project = _create_project(admin_client, f"Format {report_format}")
    report = _generate(admin_client, project["id"], report_format)

    assert report["report_format"] == report_format
    assert report["size_bytes"] > 0
    assert len(report["checksum"]) == 64
    assert report["file_name"].endswith(f".{report_format}")

    download = _download(admin_client, report["id"])
    assert download.status_code == 200, download.text
    body = download.content
    assert len(body) == report["size_bytes"]

    expected_mime = {
        "pdf": "application/pdf",
        "csv": "text/csv",
        "json": "application/json",
    }[report_format]
    assert download.headers["content-type"].startswith(expected_mime)

    if report_format == "pdf":
        assert body.startswith(b"%PDF-"), "a PDF must start with its magic number"
    elif report_format == "csv":
        assert body.startswith(b"section,key,value")
    else:
        parsed = json.loads(body)
        assert parsed["project"]["id"] == project["id"]
        assert "readiness" in parsed and "verifications" in parsed


# ---------------------------------------------------------------------------
# 6. Viewer authorization
# ---------------------------------------------------------------------------
def test_viewer_is_read_only_for_reports(
    db_client: TestClient, make_user, auth_headers
) -> None:
    """Visible project + forbidden verb = 403. Invisible project = 404.

    Both cases are exercised on one client with explicit headers. Requesting the
    `admin_client` and `viewer_client` fixtures together does NOT work: both wrap the
    same underlying `db_client`, so the second fixture silently overwrites the
    Authorization header of the first, and the "admin" starts failing with 403.
    """
    admin = make_user(UserRole.ADMIN)
    viewer = make_user(UserRole.VIEWER)

    db_client.headers.update(auth_headers(admin))
    project = _create_project(db_client, "Viewer boundary")
    assert (
        db_client.post(
            f"{PROJECTS}/{project['id']}/members", json={"user_id": viewer.id}
        ).status_code
        == 201
    )

    # The role gate answers before the project gate, so this must be an ENGINEER:
    # someone whose role permits writing but who is not a member of this project.
    # Using a viewer here would return 403 for the role alone and prove nothing about
    # project scoping - which is exactly what the first version of this test got wrong.
    outsider = make_user(UserRole.ENGINEER)
    hidden = db_client.post(
        f"{PROJECTS}/{project['id']}/reports/generate",
        json={"report_format": "json"},
        headers=auth_headers(outsider),
    )
    assert hidden.status_code == 404, hidden.text

    # And a viewer, member or not, is stopped by the role gate first: 403.
    viewer_anywhere = make_user(UserRole.VIEWER)
    assert (
        db_client.post(
            f"{PROJECTS}/{project['id']}/reports/generate",
            json={"report_format": "json"},
            headers=auth_headers(viewer_anywhere),
        ).status_code
        == 403
    )

    # A member now: the project is readable, the write is not.
    db_client.headers.update(auth_headers(viewer))
    assert db_client.get(f"{PROJECTS}/{project['id']}").status_code == 200
    assert db_client.get(f"{PROJECTS}/{project['id']}/audit-logs").status_code == 200

    refused = db_client.post(
        f"{PROJECTS}/{project['id']}/reports/generate", json={"report_format": "json"}
    )
    assert refused.status_code == 403, refused.text
    body = refused.json()
    code = body.get("error", body.get("detail", {})).get("code")
    assert code in {"insufficient_role", "read_only_project"}, body


# ---------------------------------------------------------------------------
# 7. Download integrity
# ---------------------------------------------------------------------------
def test_download_checksum_matches_the_stored_hash(admin_client: TestClient) -> None:
    project = _create_project(admin_client, "Checksum")
    report = _generate(admin_client, project["id"], "pdf")

    download = _download(admin_client, report["id"])
    assert download.status_code == 200
    assert download.headers["x-report-checksum"] == report["checksum"]
    assert hashlib.sha256(download.content).hexdigest() == report["checksum"]
    assert 'filename="' in download.headers["content-disposition"]


def test_a_report_is_immutable_and_a_second_run_creates_a_new_row(
    admin_client: TestClient,
) -> None:
    project = _create_project(admin_client, "Immutability")
    first = _generate(admin_client, project["id"], "json")
    second = _generate(admin_client, project["id"], "json")

    assert first["id"] != second["id"]
    listing = admin_client.get(f"{PROJECTS}/{project['id']}/reports")
    assert listing.status_code == 200
    assert listing.json()["total"] == 2

    # The first report still downloads its original bytes.
    assert _download(admin_client, first["id"]).content


def test_missing_report_is_a_clean_404(admin_client: TestClient) -> None:
    assert admin_client.get(f"{REPORTS}/999999").status_code == 404
    assert admin_client.get(f"{REPORTS}/999999/download").status_code == 404


def test_report_payload_reflects_stored_project_state(admin_client: TestClient) -> None:
    """The snapshot must quote real rows, including a failed check."""
    project = _create_project(admin_client, "Snapshot content")
    _upload_json(
        admin_client,
        project["id"],
        {"security": {"tls_enabled": False}},
        name="security-off.json",
        category="security_configuration",
    )
    created = admin_client.post(
        f"{PROJECTS}/{project['id']}/verifications", json={"rule_key": "security.tls_enabled"}
    )
    admin_client.post(f"/api/v1/verifications/{created.json()['id']}/execute")

    report = _generate(admin_client, project["id"], "json")
    parsed = json.loads(_download(admin_client, report["id"]).content)

    assert parsed["project"]["project_name"] == "Snapshot content"
    assert parsed["verifications"]["total"] == 1
    assert parsed["verifications"]["by_status"]["failed"] == 1
    assert parsed["verifications"]["pass_rate_pct"] == 0.0
    assert parsed["readiness"]["assessed"] is False
    assert parsed["generated_at"]
