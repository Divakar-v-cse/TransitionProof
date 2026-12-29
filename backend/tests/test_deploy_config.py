"""Deployment-configuration checks: database URL forms, CORS and the Render blueprint.

These cover the blockers that only appear once frontend and backend run on two different
hosts: a cross-origin browser call is stopped at the preflight OPTIONS request unless the
app answers it, and a free host's `postgresql://` URL must be mapped to the psycopg 3
driver this project installs.
"""

from __future__ import annotations

from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from app.core.config import PROJECT_ROOT, Settings


def _settings(**overrides: object) -> Settings:
    # `_env_file=None` so a developer's local .env cannot change what a test expects.
    return Settings(_env_file=None, **overrides)


def test_postgres_urls_are_rewritten_to_psycopg3() -> None:
    assert _settings(database_url="postgresql://u:p@host:5432/db").database_url == (
        "postgresql+psycopg://u:p@host:5432/db"
    )
    assert _settings(database_url="postgres://u:p@host:5432/db").database_url == (
        "postgresql+psycopg://u:p@host:5432/db"
    )
    assert _settings(database_url="postgresql+psycopg2://u:p@host/db").database_url == (
        "postgresql+psycopg://u:p@host/db"
    )


def test_sqlite_and_psycopg_urls_are_untouched() -> None:
    assert _settings(database_url="sqlite:///./x.db").database_url == "sqlite:///./x.db"
    already = "postgresql+psycopg://u:p@host/db"
    assert _settings(database_url=already).database_url == already


def test_cors_preflight_is_answered_for_a_configured_origin(client: TestClient) -> None:
    origin = "http://localhost:5173"  # a default CORS_ORIGINS entry
    response = client.options(
        "/api/v1/auth/login",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,authorization",
        },
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == origin
    assert "POST" in response.headers.get("access-control-allow-methods", "")
    assert "authorization" in response.headers.get("access-control-allow-headers", "").lower()


def test_cors_does_not_allow_an_unknown_origin(client: TestClient) -> None:
    response = client.options(
        "/api/v1/auth/login",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert response.headers.get("access-control-allow-origin") is None


def test_render_blueprint_is_consistent() -> None:
    blueprint_path: Path = PROJECT_ROOT / "render.yaml"
    assert blueprint_path.is_file(), "render.yaml must exist at the repository root"
    blueprint = yaml.safe_load(blueprint_path.read_text(encoding="utf-8"))
    services = {service["name"]: service for service in blueprint["services"]}
    databases = {database["name"]: database for database in blueprint["databases"]}
    api = services["transitionproof-api"]
    web = services["transitionproof-web"]

    env = {item["key"]: item for item in api["envVars"]}
    assert env["DATABASE_URL"]["fromDatabase"]["name"] == "transitionproof-db"
    assert "transitionproof-db" in databases
    assert databases["transitionproof-db"]["plan"] == "free"
    assert api["plan"] == "free"
    assert api["healthCheckPath"] == "/api/v1/health"
    assert "alembic upgrade head" in api["startCommand"]

    web_env = {item["key"]: item["value"] for item in web["envVars"]}
    api_url = "https://transitionproof-api.onrender.com"
    web_url = "https://transitionproof-web.onrender.com"
    assert web_env["VITE_API_BASE"] == f"{api_url}/api/v1"
    assert web_url in env["CORS_ORIGINS"]["value"]
    assert any(route.get("destination") == "/index.html" for route in web["routes"])
