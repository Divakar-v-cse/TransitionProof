"""Tests for error handling: 404, 405, 422, 500 and internal-leak safety."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.errors import AppError, NotFoundError
from app.main import create_app
from app.schemas.common import HealthCheckItem
from app.services import health as health_service

EXPECTED_ENVELOPE_KEYS = {"code", "message", "details", "request_id", "timestamp"}


def test_unknown_path_returns_404_envelope(client: TestClient) -> None:
    response = client.get("/definitely-not-a-route")

    assert response.status_code == 404
    error = response.json()["error"]
    assert set(error) == EXPECTED_ENVELOPE_KEYS
    assert error["code"] == "not_found"
    assert error["request_id"], "an error must always be traceable to a log line"


def test_wrong_method_returns_405(client: TestClient) -> None:
    """POST /health does not exist. 405 (not 404) tells the client the path is
    right but the verb is wrong - a distinction the frontend uses for messages."""
    response = client.post("/health")

    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"


def test_error_request_id_matches_response_header(client: TestClient) -> None:
    response = client.get("/nope")

    assert response.json()["error"]["request_id"] == response.headers["X-Request-ID"]


def test_validation_error_names_the_field(client: TestClient) -> None:
    response = client.get("/api/v1/health", params={"include_details": 123})

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert isinstance(error["details"], list) and error["details"]


@pytest.fixture
def crashing_client() -> Iterator[TestClient]:
    """An app with one route that raises, to test the 500 path.

    `raise_server_exceptions=False` makes the test client return the HTTP
    response instead of re-raising the exception into the test.
    """
    app = create_app()

    @app.get("/_test/crash")
    def crash() -> None:
        raise RuntimeError("internal detail: password=supersecret db host 10.0.0.5")

    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def test_unhandled_exception_returns_500_without_leaking_internals(
    crashing_client: TestClient,
) -> None:
    response = crashing_client.get("/_test/crash")

    assert response.status_code == 500
    error = response.json()["error"]
    assert error["code"] == "internal_error"
    assert "supersecret" not in response.text
    assert "10.0.0.5" not in response.text
    assert len(error["message"]) < 200, "the message must be a short, safe sentence"


def test_app_error_carries_its_own_status_and_code() -> None:
    """Expected failures raise AppError subclasses; the handler must respect them."""
    error = NotFoundError("Project 42 does not exist")

    assert error.status_code == 404
    assert error.code == "not_found"
    assert error.message == "Project 42 does not exist"
    assert isinstance(error, AppError)


def test_a_degraded_check_makes_the_report_degraded(monkeypatch: pytest.MonkeyPatch) -> None:
    """The verdict is derived, not hard-coded: force one check to degrade and the
    whole report must follow."""
    monkeypatch.setattr(
        health_service,
        "_check_storage",
        lambda: HealthCheckItem(name="storage", status="degraded", detail="simulated"),
    )

    report = health_service.build_health_report()

    assert report.status == "degraded"


def test_not_configured_does_not_degrade_the_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`not_configured` is information, not failure - the same rule the
    verification engine will apply to NOT VERIFIED checks.

    Phase 3 made the database check real, so this rule is now asserted by injecting
    a not_configured check instead of relying on the database being absent.
    """
    monkeypatch.setattr(
        health_service,
        "_check_database",
        lambda: HealthCheckItem(
            name="database", status="not_configured", detail="simulated"
        ),
    )

    report = health_service.build_health_report()

    assert any(check.status == "not_configured" for check in report.checks)
    assert report.status == "ok", "an unchecked component must not fail the probe"
