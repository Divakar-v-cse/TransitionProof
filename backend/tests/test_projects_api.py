"""End-to-end tests for /api/v1/projects: create, read, update, delete, errors.

Every test gets its own transaction, rolled back afterwards, so the project names
used here can repeat without collision.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def project_payload() -> dict[str, object]:
    """A valid creation body. Individual tests copy and override one field."""
    return {
        "project_name": "E-Commerce Infrastructure Migration",
        "description": "Move the checkout stack from the Chennai data centre to AWS.",
        "source_environment": "On-Premises Linux Server",
        "target_environment": "AWS EC2",
        "cloud_provider": "aws",
        "application_name": "shop.example.com",
        "database_type": "MySQL",
        "migration_date": "2026-03-14",
        "status": "draft",
    }


def _create(admin_client: TestClient, payload: dict[str, object]) -> dict:
    response = admin_client.post("/api/v1/projects", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def test_create_project_returns_201(admin_client: TestClient, project_payload: dict) -> None:
    response = admin_client.post("/api/v1/projects", json=project_payload)

    assert response.status_code == 201
    body = response.json()
    assert body["id"] > 0
    assert body["project_name"] == project_payload["project_name"]
    assert body["status"] == "draft"
    assert body["application_name"] == "shop.example.com"
    assert body["migration_date"] == "2026-03-14", "a date stays a date, not a timestamp"
    assert body["owner_id"] > 0, "the creator owns the project"
    assert body["owner_username"]
    assert body["allowed_transitions"] == ["in_progress", "blocked"]
    assert body["created_at"].endswith("Z"), "timestamps must be explicit UTC"
    assert body["updated_at"] is not None


def test_create_project_persists(admin_client: TestClient, project_payload: dict) -> None:
    created = _create(admin_client, project_payload)

    fetched = admin_client.get(f"/api/v1/projects/{created['id']}")

    assert fetched.status_code == 200
    assert fetched.json()["project_name"] == project_payload["project_name"]


def test_duplicate_project_name_returns_409(admin_client: TestClient, project_payload: dict) -> None:
    _create(admin_client, project_payload)

    response = admin_client.post("/api/v1/projects", json=project_payload)

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "conflict"
    assert "already exists" in error["message"]


def test_missing_required_field_returns_422(admin_client: TestClient, project_payload: dict) -> None:
    payload = dict(project_payload)
    payload.pop("source_environment")

    response = admin_client.post("/api/v1/projects", json=payload)

    assert response.status_code == 422
    details = response.json()["error"]["details"]
    assert any("source_environment" in item["field"] for item in details)


def test_unknown_field_is_rejected(admin_client: TestClient, project_payload: dict) -> None:
    """`extra="forbid"`: a typo must fail loudly, not create a half-empty row."""
    payload = dict(project_payload)
    payload["projectname"] = "typo"

    response = admin_client.post("/api/v1/projects", json=payload)

    assert response.status_code == 422


def test_invalid_status_is_rejected(admin_client: TestClient, project_payload: dict) -> None:
    payload = dict(project_payload)
    payload["status"] = "almost_ready"

    response = admin_client.post("/api/v1/projects", json=payload)

    assert response.status_code == 422


def test_blank_name_is_rejected(admin_client: TestClient, project_payload: dict) -> None:
    """Whitespace is stripped, so "   " becomes too short to be a name."""
    payload = dict(project_payload)
    payload["project_name"] = "   "

    response = admin_client.post("/api/v1/projects", json=payload)

    assert response.status_code == 422


def test_list_is_empty_initially(admin_client: TestClient) -> None:
    body = admin_client.get("/api/v1/projects").json()

    assert body["items"] == []
    assert body["total"] == 0


def test_list_returns_newest_first(admin_client: TestClient, project_payload: dict) -> None:
    for i in range(3):
        payload = dict(project_payload)
        payload["project_name"] = f"Migration {i}"
        _create(admin_client, payload)

    body = admin_client.get("/api/v1/projects").json()

    assert body["total"] == 3
    assert [item["project_name"] for item in body["items"]] == [
        "Migration 2",
        "Migration 1",
        "Migration 0",
    ]


def test_list_filters_by_status(admin_client: TestClient, project_payload: dict) -> None:
    _create(admin_client, project_payload)  # planning
    second = dict(project_payload)
    second["project_name"] = "Database cutover"
    second["status"] = "in_progress"
    _create(admin_client, second)

    body = admin_client.get("/api/v1/projects", params={"status": "in_progress"}).json()

    assert body["total"] == 1
    assert body["items"][0]["project_name"] == "Database cutover"


def test_list_search_is_case_insensitive(admin_client: TestClient, project_payload: dict) -> None:
    _create(admin_client, project_payload)
    other = dict(project_payload)
    other["project_name"] = "Warehouse rehost"
    _create(admin_client, other)

    # Note: "ECOMMERCE" would NOT match "E-Commerce" (the hyphen is part of the
    # name), so the case-insensitivity check uses a name without punctuation.
    body = admin_client.get("/api/v1/projects", params={"search": "WAREHOUSE"}).json()

    assert body["total"] == 1
    assert body["items"][0]["project_name"] == "Warehouse rehost"


def test_list_pagination_reports_total_not_page_size(admin_client: TestClient, project_payload: dict) -> None:
    for i in range(5):
        payload = dict(project_payload)
        payload["project_name"] = f"Migration {i}"
        _create(admin_client, payload)

    body = admin_client.get("/api/v1/projects", params={"limit": 2, "offset": 2}).json()

    assert len(body["items"]) == 2
    assert body["total"] == 5, "total must describe the filter, not the page"
    assert body["limit"] == 2 and body["offset"] == 2


def test_get_missing_project_returns_404(admin_client: TestClient) -> None:
    response = admin_client.get("/api/v1/projects/999999")

    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "not_found"
    assert "999999" in error["message"]
    assert error["request_id"]


def test_project_id_zero_is_invalid_input(admin_client: TestClient) -> None:
    """0 can never be a valid primary key, so it is a validation error (422),
    not a lookup that fails (404)."""
    response = admin_client.get("/api/v1/projects/0")

    assert response.status_code == 422


def test_update_only_changes_supplied_fields(admin_client: TestClient, project_payload: dict) -> None:
    created = _create(admin_client, project_payload)

    response = admin_client.put(
        f"/api/v1/projects/{created['id']}", json={"status": "in_progress"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "in_progress"
    assert body["description"] == project_payload["description"], "omitted fields must survive"
    assert body["updated_at"] >= created["updated_at"]


def test_update_can_clear_description(admin_client: TestClient, project_payload: dict) -> None:
    """Sending an explicit null is different from omitting the field."""
    created = _create(admin_client, project_payload)

    body = admin_client.put(f"/api/v1/projects/{created['id']}", json={"description": None}).json()

    assert body["description"] is None
    assert body["project_name"] == project_payload["project_name"]


def test_update_to_existing_name_returns_409(admin_client: TestClient, project_payload: dict) -> None:
    _create(admin_client, project_payload)
    second = dict(project_payload)
    second["project_name"] = "Second project"
    created = _create(admin_client, second)

    response = admin_client.put(
        f"/api/v1/projects/{created['id']}",
        json={"project_name": project_payload["project_name"]},
    )

    assert response.status_code == 409


def test_update_missing_project_returns_404(admin_client: TestClient) -> None:
    response = admin_client.put("/api/v1/projects/424242", json={"status": "blocked"})

    assert response.status_code == 404


def test_delete_returns_204_without_body(admin_client: TestClient, project_payload: dict) -> None:
    created = _create(admin_client, project_payload)

    response = admin_client.delete(f"/api/v1/projects/{created['id']}")

    assert response.status_code == 204
    assert response.content == b""
    assert admin_client.get(f"/api/v1/projects/{created['id']}").status_code == 404


def test_delete_missing_project_returns_404(admin_client: TestClient) -> None:
    response = admin_client.delete("/api/v1/projects/777777")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_openapi_documents_the_project_endpoints(admin_client: TestClient) -> None:
    paths = admin_client.get("/openapi.json").json()["paths"]

    assert "/api/v1/projects" in paths
    assert "/api/v1/projects/{project_id}" in paths
    methods = set(paths["/api/v1/projects/{project_id}"])
    assert {"get", "put", "delete"} <= methods
