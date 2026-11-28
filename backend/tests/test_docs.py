"""Tests for the generated documentation.

Documentation that is not tested rots. These three tests fail the moment a route
is renamed without updating the contract, or Swagger is accidentally disabled.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.config import settings


def test_openapi_schema_is_served(client: TestClient) -> None:
    response = client.get("/openapi.json")

    assert response.status_code == 200
    schema = response.json()
    assert schema["info"]["title"] == settings.app_name
    assert schema["info"]["version"] == settings.app_version


def test_openapi_contains_every_public_path(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]

    assert "/" in paths
    assert "/health" in paths
    assert f"{settings.api_v1_prefix}/info" in paths
    assert f"{settings.api_v1_prefix}/health" in paths


def test_swagger_ui_is_available(client: TestClient) -> None:
    response = client.get("/docs")

    assert response.status_code == 200
    assert "swagger" in response.text.lower()


def test_schemas_are_published(client: TestClient) -> None:
    components = client.get("/openapi.json").json()["components"]["schemas"]

    # The frontend generates its TypeScript types from these names in Phase 11.
    assert "HealthReport" in components
    assert "ErrorResponse" in components
    assert "ServiceInfo" in components
