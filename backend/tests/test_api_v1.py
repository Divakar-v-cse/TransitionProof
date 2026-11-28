"""Tests for the first versioned router: /api/v1/info and /api/v1/health."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.config import settings


def test_api_info_describes_the_api(client: TestClient) -> None:
    response = client.get("/api/v1/info")

    assert response.status_code == 200
    body = response.json()
    assert body["api_prefix"] == settings.api_v1_prefix
    assert f"GET {settings.api_v1_prefix}/health" in body["endpoints"]
    assert "GET /health" in body["endpoints"]


def test_api_health_ok(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_api_health_compact_mode_omits_checks(client: TestClient) -> None:
    """`include_details=false` is for clients that only need the verdict."""
    response = client.get("/api/v1/health", params={"include_details": "false"})

    assert response.status_code == 200
    body = response.json()
    assert body["checks"] == []
    assert body["status"] == "ok"


def test_api_health_rejects_invalid_query_value(client: TestClient) -> None:
    """`?include_details=maybe` cannot be parsed as a bool - FastAPI answers 422
    and our handler reshapes it into the standard error envelope."""
    response = client.get("/api/v1/health", params={"include_details": "maybe"})

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["details"], "validation errors must name the offending field"
    assert "include_details" in body["error"]["details"][0]["field"]


def test_versioned_probe_is_not_the_unversioned_one(client: TestClient) -> None:
    """Two deliberate entry points: one for infrastructure, one for clients."""
    root_probe = client.get("/health")
    api_probe = client.get("/api/v1/health")

    assert root_probe.status_code == 200
    assert api_probe.status_code == 200
    assert root_probe.json()["timestamp"] != "" and api_probe.json()["timestamp"] != ""
