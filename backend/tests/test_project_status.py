"""The project status lifecycle: DRAFT -> IN_PROGRESS -> UNDER_VERIFICATION -> COMPLETED.

A status is not a label, it is a claim. "completed" says a migration is finished and
was verified, so the API must refuse to reach it by skipping the middle. These tests
assert the state machine from the outside - through HTTP - because that is where a
client will try to break it.

KANNADA: status ಕೇವಲ ಬಣ್ಣದ ಚೀಟಿ ಅಲ್ಲ - ಅದೊಂದು ಹೇಳಿಕೆ. "completed" ಎಂದರೆ
migration ಮುಗಿದು ಪರಿಶೀಲನೆ ಕೂಡ ಆಗಿದೆ. ಹಾಗಾಗಿ ನಡುವಿನ ಹಂತಗಳನ್ನು ದಾಟಿಸದೆ ನೇರವಾಗಿ
completed ಗೆ ಹೋಗಲು ಬಿಡುವುದಿಲ್ಲ.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from app.core.enums import UserRole
from app.models.user import User

PROJECTS = "/api/v1/projects"


def _body(name: str = "E-Commerce Infrastructure Migration", **overrides: object) -> dict:
    payload: dict[str, object] = {
        "project_name": name,
        "description": "Move the checkout stack to AWS.",
        "source_environment": "On-Premises Linux Server",
        "target_environment": "AWS EC2",
        "cloud_provider": "aws",
        "application_name": "shop.example.com",
        "database_type": "MySQL",
        "migration_date": "2026-03-14",
    }
    payload.update(overrides)
    return payload


def _create(client: TestClient, name: str = "E-Commerce Infrastructure Migration") -> dict:
    response = client.post(PROJECTS, json=_body(name))
    assert response.status_code == 201, response.text
    return response.json()


def _put(client: TestClient, project_id: int, **changes: object):
    return client.put(f"{PROJECTS}/{project_id}", json=changes)


# ---------------------------------------------------------------------------
# Creation
# ---------------------------------------------------------------------------
def test_new_project_defaults_to_draft(admin_client: TestClient) -> None:
    body = _create(admin_client)

    assert body["status"] == "draft"
    assert body["allowed_transitions"] == ["in_progress", "blocked"]


def test_new_project_may_start_in_progress(admin_client: TestClient) -> None:
    """A migration already under way is a real case; draft-ing it would be a lie."""
    response = admin_client.post(PROJECTS, json=_body(status="in_progress"))

    assert response.status_code == 201
    assert response.json()["status"] == "in_progress"


@pytest.mark.parametrize("status_value", ["under_verification", "completed", "blocked"])
def test_new_project_cannot_start_further_along(
    admin_client: TestClient, status_value: str
) -> None:
    """422, not 409: the *input* is invalid for creation, nothing conflicts yet."""
    response = admin_client.post(PROJECTS, json=_body(status=status_value))

    assert response.status_code == 422
    details = response.json()["error"]["details"]
    assert any("draft" in item["message"] for item in details)


def test_unknown_status_value_is_rejected(admin_client: TestClient) -> None:
    """The old Phase 4 vocabulary is gone, including 'planning'."""
    response = admin_client.post(PROJECTS, json=_body(status="planning"))

    assert response.status_code == 422


# ---------------------------------------------------------------------------
# The happy path
# ---------------------------------------------------------------------------
def test_full_lifecycle_walk(admin_client: TestClient) -> None:
    created = _create(admin_client)
    project_id = created["id"]

    walk = [
        ("in_progress", ["under_verification", "blocked"]),
        ("under_verification", ["in_progress", "completed", "blocked"]),
        ("completed", []),
    ]
    for target, expected_next in walk:
        response = _put(admin_client, project_id, status=target)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == target
        assert body["allowed_transitions"] == expected_next


def test_sending_the_same_status_twice_is_not_a_conflict(admin_client: TestClient) -> None:
    """Idempotent by design: a retrying client must not see a spurious 409."""
    created = _create(admin_client)
    _put(admin_client, created["id"], status="in_progress")

    response = _put(admin_client, created["id"], status="in_progress")

    assert response.status_code == 200
    assert response.json()["status"] == "in_progress"


# ---------------------------------------------------------------------------
# Illegal moves
# ---------------------------------------------------------------------------
def test_cannot_skip_verification(admin_client: TestClient) -> None:
    """draft -> completed is the exact shortcut this state machine exists to stop."""
    created = _create(admin_client)

    response = _put(admin_client, created["id"], status="completed")

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "invalid_status_transition"
    assert "in_progress" in error["message"], "the message must name what IS allowed"


def test_completed_is_terminal(admin_client: TestClient) -> None:
    created = _create(admin_client)
    _put(admin_client, created["id"], status="in_progress")
    _put(admin_client, created["id"], status="under_verification")
    _put(admin_client, created["id"], status="completed")

    response = _put(admin_client, created["id"], status="in_progress")

    assert response.status_code == 409
    assert "terminal" in response.json()["error"]["message"]


def test_blocking_and_unblocking(admin_client: TestClient) -> None:
    created = _create(admin_client)

    blocked = _put(admin_client, created["id"], status="blocked")
    assert blocked.status_code == 200
    assert blocked.json()["allowed_transitions"] == ["draft", "in_progress"]

    unblocked = _put(admin_client, created["id"], status="in_progress")
    assert unblocked.status_code == 200


def test_blocked_cannot_jump_straight_to_completed(admin_client: TestClient) -> None:
    created = _create(admin_client)
    _put(admin_client, created["id"], status="blocked")

    response = _put(admin_client, created["id"], status="completed")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "invalid_status_transition"


# ---------------------------------------------------------------------------
# Who may move it
# ---------------------------------------------------------------------------
def test_engineer_can_advance_work_but_not_sign_it_off(
    db_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    """An engineer runs the migration; an admin certifies it.

    This is the difference between "status edit" and "sign-off". Without it, the
    person doing the work could also declare the work verified.
    """
    headers = auth_headers(make_user(UserRole.ENGINEER))
    created = db_client.post(PROJECTS, json=_body(), headers=headers).json()
    project_id = created["id"]

    assert db_client.put(f"{PROJECTS}/{project_id}", json={"status": "in_progress"}, headers=headers).status_code == 200
    assert (
        db_client.put(
            f"{PROJECTS}/{project_id}", json={"status": "under_verification"}, headers=headers
        ).status_code
        == 200
    )

    sign_off = db_client.put(f"{PROJECTS}/{project_id}", json={"status": "completed"}, headers=headers)

    assert sign_off.status_code == 403
    assert sign_off.json()["error"]["code"] == "completion_requires_admin"


def test_engineer_can_still_block_a_project(
    db_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    """Raising a blocker is an engineering action, not an executive one."""
    headers = auth_headers(make_user(UserRole.ENGINEER))
    created = db_client.post(PROJECTS, json=_body(), headers=headers).json()

    response = db_client.put(
        f"{PROJECTS}/{created['id']}", json={"status": "blocked"}, headers=headers
    )

    assert response.status_code == 200


def test_status_filter_uses_the_new_vocabulary(admin_client: TestClient) -> None:
    _create(admin_client, "Draft one")
    _create(admin_client, "Live one")
    _put(admin_client, _create(admin_client, "Live two")["id"], status="in_progress")

    draft_page = admin_client.get(PROJECTS, params={"status": "draft"}).json()
    live_page = admin_client.get(PROJECTS, params={"status": "in_progress"}).json()

    assert draft_page["total"] == 2
    assert live_page["total"] == 1
    assert live_page["items"][0]["project_name"] == "Live two"
