"""Tests for the unversioned probes: GET / and GET /health.

These are the first tests in the project, so the comments explain the *shape* of
a test: arrange -> act -> assert. Keep that shape in every test you write.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.config import settings


def test_root_returns_service_card(client: TestClient) -> None:
    # ARRANGE + ACT: one call
    response = client.get("/")

    # ASSERT
    assert response.status_code == 200
    body = response.json()
    assert body["service"] == settings.app_name
    assert body["version"] == settings.app_version
    assert body["environment"] == settings.environment
    assert body["status"] == "ok"
    assert body["api_prefix"] == settings.api_v1_prefix
    # The card must point at real locations, not invented ones.
    assert body["docs_url"] == "/docs"


def test_root_sets_request_id_header(client: TestClient) -> None:
    response = client.get("/")

    assert response.headers["X-Request-ID"]
    # Duration header is observability, not decoration: it must be numeric.
    assert float(response.headers["X-Process-Time-ms"]) >= 0


def test_request_id_is_reused_when_the_caller_supplies_one(client: TestClient) -> None:
    """A gateway that already traced the request must not lose its correlation id."""
    response = client.get("/", headers={"X-Request-ID": "trace-abc-123"})

    assert response.headers["X-Request-ID"] == "trace-abc-123"


def test_health_returns_200_and_ok(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == settings.app_name
    assert body["uptime_seconds"] >= 0


def test_health_lists_every_check(client: TestClient) -> None:
    body = client.get("/health").json()
    names = {check["name"] for check in body["checks"]}

    assert {"application", "configuration", "storage", "database"} <= names


def test_health_reports_database_as_ok(client: TestClient) -> None:
    """Phase 3 replaced the honest placeholder with a real `SELECT 1` round trip.

    The status changed from `not_configured` to `ok` because the check is now
    actually performed - not because the bar was lowered.
    """
    body = client.get("/health").json()
    database = next(c for c in body["checks"] if c["name"] == "database")

    assert database["status"] == "ok"
    assert "sqlite" in database["detail"]


def test_health_storage_check_is_ok(client: TestClient) -> None:
    body = client.get("/health").json()
    storage = next(c for c in body["checks"] if c["name"] == "storage")

    assert storage["status"] == "ok"
