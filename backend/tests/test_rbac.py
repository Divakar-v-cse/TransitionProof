"""Role-based access control on the project APIs.

The matrix under test (from the Phase 4 brief):

| action            | viewer | engineer | admin |
|-------------------|--------|----------|-------|
| list / read       |  yes   |   yes    |  yes  |
| create            |  no    |   yes    |  yes  |
| update            |  no    |   yes    |  yes  |
| delete            |  no    |   no     |  yes  |
| manage users      |  no    |   no     |  yes  |

Everything is asserted against the API, never the UI: a permission that only the
frontend enforces is not a permission.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from app.core.enums import UserRole
from app.models.user import User

PROJECTS = "/api/v1/projects"


def _project_body(name: str = "E-Commerce Infrastructure Migration") -> dict[str, object]:
    return {
        "project_name": name,
        "description": "Move the checkout stack to AWS.",
        "source_environment": "On-Premises Linux Server",
        "target_environment": "AWS EC2",
        "cloud_provider": "aws",
        "database_type": "MySQL",
    }


# ---------------------------------------------------------------------------
# Anonymous
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", PROJECTS),
        ("get", f"{PROJECTS}/1"),
        ("post", PROJECTS),
        ("put", f"{PROJECTS}/1"),
        ("delete", f"{PROJECTS}/1"),
    ],
)
def test_anonymous_cannot_touch_projects(
    db_client: TestClient, method: str, path: str
) -> None:
    response = getattr(db_client, method)(path)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_401_comes_before_403(db_client: TestClient) -> None:
    """An anonymous request must not learn that a route needs a specific role."""
    response = db_client.delete(f"{PROJECTS}/1")

    assert response.status_code == 401, "not 403 - we do not know who you are yet"


# ---------------------------------------------------------------------------
# Viewer
# ---------------------------------------------------------------------------
def test_viewer_without_access_sees_nothing(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    """Phase 5 tightened this deliberately.

    Phase 4 let every authenticated user read every project. "Authorized projects"
    now means owned or assigned, so an unassigned viewer sees an empty list - and a
    404 (not a 403) on a specific id, so the API does not confirm the project
    exists.
    """
    created = admin_client.post(PROJECTS, json=_project_body()).json()
    viewer_headers = auth_headers(make_user(UserRole.VIEWER))

    listing = db_client.get(PROJECTS, headers=viewer_headers)
    single = db_client.get(f"{PROJECTS}/{created['id']}", headers=viewer_headers)

    assert listing.status_code == 200
    assert listing.json()["total"] == 0
    assert single.status_code == 404
    assert single.json()["error"]["code"] == "not_found"


def test_viewer_can_read_a_project_they_are_assigned_to(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    created = admin_client.post(PROJECTS, json=_project_body()).json()
    viewer = make_user(UserRole.VIEWER)
    viewer_headers = auth_headers(viewer)

    granted = admin_client.post(
        f"{PROJECTS}/{created['id']}/members", json={"user_id": viewer.id}
    )
    assert granted.status_code == 201

    listing = db_client.get(PROJECTS, headers=viewer_headers)
    single = db_client.get(f"{PROJECTS}/{created['id']}", headers=viewer_headers)

    assert listing.status_code == 200
    assert listing.json()["total"] == 1
    assert single.status_code == 200
    assert "password_hash" not in single.json()


def test_viewer_cannot_create_update_or_delete(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    created = admin_client.post(PROJECTS, json=_project_body()).json()
    headers = auth_headers(make_user(UserRole.VIEWER))

    create = db_client.post(PROJECTS, json=_project_body("Another"), headers=headers)
    update = db_client.put(f"{PROJECTS}/{created['id']}", json={"status": "completed"}, headers=headers)
    delete = db_client.delete(f"{PROJECTS}/{created['id']}", headers=headers)

    for response in (create, update, delete):
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "insufficient_role"


# ---------------------------------------------------------------------------
# Engineer
# ---------------------------------------------------------------------------
def test_engineer_can_create_and_update(
    db_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    headers = auth_headers(make_user(UserRole.ENGINEER))

    created = db_client.post(PROJECTS, json=_project_body(), headers=headers)
    assert created.status_code == 201

    updated = db_client.put(
        f"{PROJECTS}/{created.json()['id']}", json={"status": "in_progress"}, headers=headers
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "in_progress"


def test_engineer_cannot_delete(
    db_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    headers = auth_headers(make_user(UserRole.ENGINEER))
    created = db_client.post(PROJECTS, json=_project_body(), headers=headers).json()

    response = db_client.delete(f"{PROJECTS}/{created['id']}", headers=headers)

    assert response.status_code == 403


# ---------------------------------------------------------------------------
# Admin
# ---------------------------------------------------------------------------
def test_admin_can_delete(admin_client: TestClient) -> None:
    created = admin_client.post(PROJECTS, json=_project_body()).json()

    response = admin_client.delete(f"{PROJECTS}/{created['id']}")

    assert response.status_code == 204


# ---------------------------------------------------------------------------
# Role is re-read from the database, not trusted from the token
# ---------------------------------------------------------------------------
def test_role_change_takes_effect_immediately(
    db_session,
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    """A demoted admin must lose power at once, with the token still in hand.

    The token carries `role=admin`, but `require_roles` authorises against the
    *database* row. That is why an old token cannot preserve old privileges.
    """
    first = admin_client.post(PROJECTS, json=_project_body()).json()
    victim = make_user(UserRole.ADMIN)
    headers = auth_headers(victim)

    assert db_client.delete(f"{PROJECTS}/{first['id']}", headers=headers).status_code == 204

    # Demote in the database. `db_session` is the same session the API is using,
    # because `db_client` overrides get_db with it.
    victim.role = UserRole.VIEWER
    db_session.add(victim)
    db_session.commit()

    blocked = db_client.post(PROJECTS, json=_project_body("Blocked"), headers=headers)
    assert blocked.status_code == 403


def test_deactivated_user_is_blocked_even_with_a_valid_token(
    db_session,
    db_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    user = make_user(UserRole.ENGINEER)
    headers = auth_headers(user)

    user.is_active = False
    db_session.add(user)
    db_session.commit()

    response = db_client.get(PROJECTS, headers=headers)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "account_disabled"
