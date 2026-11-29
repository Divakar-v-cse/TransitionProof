"""Phase 10 tests: weighted scoring, gates, history and staleness.

THE SCORE IS CHECKED BY HAND
----------------------------
`test_partial_progress_scores_exactly_as_documented` computes 17.5 from the weights and
the dimension values, rather than asserting whatever the code returned. A test that
asserts the implementation's own output only proves the implementation is stable - not
that it is right.

KANNADA: ಅಂಕವನ್ನು ಕೈಯಿಂದ ಲೆಕ್ಕ ಮಾಡಿ ಪರೀಕ್ಷಿಸುತ್ತೇವೆ (17.5). ಕೋಡ್ ಏನು ಕೊಟ್ಟಿತೋ ಅದನ್ನೇ
ಅಳೆಯುವ test ಸರಿಯಾದದ್ದನ್ನು ಸಾಬೀತು ಮಾಡುವುದಿಲ್ಲ.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.core.assessment_enums import ReadinessLevel
from app.core.enums import EvidenceCategory, UserRole
from app.verification.readiness import (
    DEFAULT_WEIGHTS,
    DIMENSION_KEYS,
    level_for,
    validate_weights,
)

PROJECTS = "/api/v1/projects"


# ---------------------------------------------------------------------------
# Pure rules
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("score", "level"),
    [
        (100.0, ReadinessLevel.READY),
        (90.0, ReadinessLevel.READY),
        (89.99, ReadinessLevel.CONDITIONALLY_READY),
        (75.0, ReadinessLevel.CONDITIONALLY_READY),
        (74.99, ReadinessLevel.NEEDS_IMPROVEMENT),
        (50.0, ReadinessLevel.NEEDS_IMPROVEMENT),
        (49.99, ReadinessLevel.NOT_READY),
        (0.0, ReadinessLevel.NOT_READY),
    ],
)
def test_level_bands(score: float, level: ReadinessLevel):
    assert level_for(score) is level


def test_default_weights_are_valid_and_sum_to_one_hundred():
    assert validate_weights(DEFAULT_WEIGHTS) == DEFAULT_WEIGHTS
    assert sum(DEFAULT_WEIGHTS.values()) == 100.0
    assert set(DEFAULT_WEIGHTS) == set(DIMENSION_KEYS)


def test_invalid_weights_are_rejected_with_a_reason():
    with pytest.raises(ValueError, match="sum to 100"):
        validate_weights({**DEFAULT_WEIGHTS, "security_verification": 20.0})

    with pytest.raises(ValueError, match="missing dimensions"):
        validate_weights({"evidence_completeness": 100.0})

    with pytest.raises(ValueError, match="negative"):
        validate_weights({**DEFAULT_WEIGHTS, "evidence_completeness": -1.0})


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


def _create_project(client: TestClient, name: str = "Readiness project") -> dict:
    response = client.post(PROJECTS, json=_project_body(name))
    assert response.status_code == 201, response.text
    return response.json()


def _upload_all_categories(client: TestClient, project_id: int, payload: dict | None = None) -> None:
    """One JSON file per evidence category, so evidence completeness is 100%."""
    base = payload or {"security": {"tls_enabled": False}}
    for category in EvidenceCategory:
        # `upload_marker` keeps each document byte-distinct: Phase 6 refuses two identical
        # files in one project, which is correct behaviour and not what this test is about.
        body = {**base, "upload_marker": category.value}
        response = client.post(
            f"{PROJECTS}/{project_id}/evidence",
            files={"file": (f"{category.value}.json", json.dumps(body).encode(), "application/json")},
            data={"category": category.value},
        )
        assert response.status_code == 201, response.text


def _run(client: TestClient, project_id: int, rule_key: str) -> dict:
    created = client.post(f"{PROJECTS}/{project_id}/verifications", json={"rule_key": rule_key})
    assert created.status_code == 201, created.text
    executed = client.post(f"/api/v1/verifications/{created.json()['id']}/execute")
    assert executed.status_code == 200, executed.text
    return executed.json()


def _assess(client: TestClient, project_id: int, body: dict | None = None):
    return client.post(f"{PROJECTS}/{project_id}/readiness-assessment", json=body or {})


def _weights_only(dimension: str) -> dict[str, float]:
    """A valid weight map with all 100 points on one dimension."""
    return {key: (100.0 if key == dimension else 0.0) for key in DIMENSION_KEYS}


# ---------------------------------------------------------------------------
# The arithmetic
# ---------------------------------------------------------------------------
def test_a_brand_new_project_scores_zero_and_says_why(engineer_client: TestClient):
    project = _create_project(engineer_client)

    body = _assess(engineer_client, project["id"]).json()

    assert body["overall_score"] == 0.0
    assert body["readiness_level"] == "not_ready"
    # No data is not a pass: every dimension is 0, not 100.
    assert all(item["score"] == 0 for item in body["dimension_scores"])
    reasons = " ".join(body["blocking_reasons"])
    assert "Configuration drift has never been checked" in reasons
    assert "Risk assessment has never been run" in reasons


def test_partial_progress_scores_exactly_as_documented(engineer_client: TestClient):
    """3 of 10 evidence categories + 1 of 2 security checks:
          evidence  30/100 x 10%  = 3.0
          security  50/100 x 15%  = 7.5
          everything else          0.0
                                    ----
                                    10.5
    """
    project = _create_project(engineer_client)
    for category in (
        EvidenceCategory.SECURITY_CONFIGURATION,
        EvidenceCategory.TARGET_INFRASTRUCTURE,
        EvidenceCategory.VALIDATION_REPORT,
    ):
        response = engineer_client.post(
            f"{PROJECTS}/{project['id']}/evidence",
            files={
                "file": (
                    f"{category.value}.json",
                    json.dumps(
                        {"security": {"tls_enabled": True}, "upload_marker": category.value}
                    ).encode(),
                    "application/json",
                )
            },
            data={"category": category.value},
        )
        assert response.status_code == 201, response.text

    verdict = _run(engineer_client, project["id"], "security.tls_enabled")
    assert verdict["status"] == "passed"

    body = _assess(engineer_client, project["id"]).json()

    scores = {item["dimension"]: item["score"] for item in body["dimension_scores"]}
    assert scores["evidence_completeness"] == 30.0
    assert scores["security_verification"] == 50.0
    assert scores["network_verification"] == 0.0
    assert body["overall_score"] == 10.5
    # The stored sum must equal the stored total - no rounding drift between fields.
    assert round(sum(item["weighted_points"] for item in body["dimension_scores"]), 2) == 10.5


def test_weight_override_is_applied_and_stored(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _upload_all_categories(engineer_client, project["id"])

    body = _assess(
        engineer_client, project["id"], {"weights": _weights_only("evidence_completeness")}
    ).json()

    assert body["overall_score"] == 100.0
    assert body["weights"]["evidence_completeness"] == 100.0
    assert body["weights"]["security_verification"] == 0.0


def test_bad_weights_are_a_validation_error(engineer_client: TestClient):
    project = _create_project(engineer_client)

    response = _assess(engineer_client, project["id"], {"weights": {"security_verification": 100}})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


# ---------------------------------------------------------------------------
# Gates
# ---------------------------------------------------------------------------
def test_a_perfect_score_is_not_ready_while_a_critical_risk_is_open(
    engineer_client: TestClient
):
    """The whole point of the product: 100/100 cannot buy past a critical failure."""
    project = _create_project(engineer_client)
    _upload_all_categories(engineer_client, project["id"])
    verdict = _run(engineer_client, project["id"], "security.tls_enabled")
    assert verdict["status"] == "failed"
    engineer_client.post(f"{PROJECTS}/{project['id']}/risk-assessment", json={})

    body = _assess(
        engineer_client, project["id"], {"weights": _weights_only("evidence_completeness")}
    ).json()

    assert body["overall_score"] == 100.0
    # Arithmetic says READY, the gate says otherwise - and the gate wins.
    assert body["readiness_level"] == "conditionally_ready"
    reasons = " ".join(body["blocking_reasons"])
    assert "Mandatory verification failed" in reasons
    assert "CRITICAL security risk" in reasons


def test_a_blocked_project_cannot_be_ready(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _upload_all_categories(engineer_client, project["id"])
    engineer_client.put(f"{PROJECTS}/{project['id']}", json={"status": "blocked"})

    body = _assess(
        engineer_client, project["id"], {"weights": _weights_only("evidence_completeness")}
    ).json()

    assert body["overall_score"] == 100.0
    assert body["readiness_level"] == "conditionally_ready"
    assert "project status is BLOCKED" in " ".join(body["blocking_reasons"])


def test_missing_mandatory_evidence_blocks_ready(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _upload_all_categories(engineer_client, project["id"])
    # A check that runs but finds nothing usable: the proof is not there.
    _run(engineer_client, project["id"], "recovery.restore_tested")

    body = _assess(
        engineer_client, project["id"], {"weights": _weights_only("evidence_completeness")}
    ).json()

    reasons = " ".join(body["blocking_reasons"])
    assert body["readiness_level"] == "conditionally_ready"
    assert "missing or unusable" in reasons


# ---------------------------------------------------------------------------
# History and staleness
# ---------------------------------------------------------------------------
def test_history_is_append_only(engineer_client: TestClient):
    project = _create_project(engineer_client)
    first = _assess(engineer_client, project["id"]).json()
    _upload_all_categories(engineer_client, project["id"])
    second = _assess(engineer_client, project["id"]).json()

    history = engineer_client.get(f"{PROJECTS}/{project['id']}/readiness-history").json()

    assert history["total"] == 2
    assert {item["id"] for item in history["items"]} == {first["id"], second["id"]}
    # The older assessment is untouched: still 0, still its original level.
    older = engineer_client.get(f"/api/v1/readiness/{first['id']}").json()
    assert older["overall_score"] == 0.0
    assert second["overall_score"] > first["overall_score"]


def test_assessment_goes_stale_when_inputs_change(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _assess(engineer_client, project["id"])

    fresh = engineer_client.get(f"{PROJECTS}/{project['id']}/readiness").json()
    assert fresh["is_stale"] is False

    # New evidence changes what the score would be, so the stored one is out of date.
    engineer_client.post(
        f"{PROJECTS}/{project['id']}/evidence",
        files={"file": ("a.json", b'{"a": 1}', "application/json")},
        data={"category": "validation_report"},
    )

    stale = engineer_client.get(f"{PROJECTS}/{project['id']}/readiness").json()
    assert stale["is_stale"] is True
    assert stale["latest"]["id"] == fresh["latest"]["id"]  # still the old one, flagged

    _assess(engineer_client, project["id"])
    refreshed = engineer_client.get(f"{PROJECTS}/{project['id']}/readiness").json()
    assert refreshed["is_stale"] is False


def test_readiness_is_null_before_the_first_assessment(engineer_client: TestClient):
    project = _create_project(engineer_client)

    body = engineer_client.get(f"{PROJECTS}/{project['id']}/readiness").json()

    assert body["latest"] is None
    assert body["is_stale"] is False
    assert body["history_count"] == 0


def test_summary_returns_a_chronological_trend(engineer_client: TestClient):
    project = _create_project(engineer_client)
    _assess(engineer_client, project["id"])
    _upload_all_categories(engineer_client, project["id"])
    _assess(engineer_client, project["id"])

    body = engineer_client.get(f"{PROJECTS}/{project['id']}/readiness-summary").json()

    assert len(body["dimension_scores"]) == 10
    assert body["trend"][0]["overall_score"] <= body["trend"][-1]["overall_score"]
    assert body["latest"]["overall_score"] == body["trend"][-1]["overall_score"]


# ---------------------------------------------------------------------------
# Permissions
# ---------------------------------------------------------------------------
def test_viewer_cannot_run_an_assessment_but_can_read_it(
    engineer_client: TestClient, make_user, auth_headers
):
    project = _create_project(engineer_client)
    _assess(engineer_client, project["id"])
    viewer = make_user(UserRole.VIEWER)
    engineer_client.post(
        f"{PROJECTS}/{project['id']}/members",
        json={"user_id": viewer.id},
        headers=auth_headers(make_user(UserRole.ADMIN)),
    )

    write = engineer_client.post(
        f"{PROJECTS}/{project['id']}/readiness-assessment", json={}, headers=auth_headers(viewer)
    )
    read = engineer_client.get(
        f"{PROJECTS}/{project['id']}/readiness", headers=auth_headers(viewer)
    )

    assert write.status_code == 403
    assert read.status_code == 200


def test_assessment_from_another_project_is_invisible(
    engineer_client: TestClient, make_user, auth_headers
):
    project = _create_project(engineer_client)
    assessment = _assess(engineer_client, project["id"]).json()

    outsider = make_user(UserRole.ENGINEER)
    response = engineer_client.get(
        f"/api/v1/readiness/{assessment['id']}", headers=auth_headers(outsider)
    )

    assert response.status_code == 404


def test_default_weights_endpoint_publishes_the_model(engineer_client: TestClient):
    body = engineer_client.get("/api/v1/readiness-weights").json()

    assert body["total"] == 100.0
    assert len(body["dimensions"]) == 10
    assert body["weights"]["security_verification"] == 15.0
