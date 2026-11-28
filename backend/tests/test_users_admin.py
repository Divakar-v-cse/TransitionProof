"""Admin-only user management: listing, role changes, and lockout guards."""

from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from app.core.enums import UserRole
from app.models.user import User

USERS = "/api/v1/users"
ME = "/api/v1/auth/me"
PROJECTS = "/api/v1/projects"


def test_listing_users_requires_admin(
    db_client: TestClient, make_user: Callable[..., User], auth_headers: Callable[[User], dict]
) -> None:
    headers = auth_headers(make_user(UserRole.ENGINEER))

    assert db_client.get(USERS).status_code == 401
    assert db_client.get(USERS, headers=headers).status_code == 403


def test_admin_can_list_users_without_hashes(admin_client: TestClient) -> None:
    response = admin_client.get(USERS)

    assert response.status_code == 200
    body = response.json()
    assert body["total"] >= 1
    assert body["items"][0]["role"] == "admin"
    assert "$argon2id$" not in response.text
    assert "password" not in response.text.lower()


def test_admin_can_search_users(
    admin_client: TestClient, make_user: Callable[..., User]
) -> None:
    make_user(UserRole.ENGINEER, username="raj.kumar", email="raj@example.com")

    body = admin_client.get(USERS, params={"search": "RAJ"}).json()

    assert body["total"] == 1
    assert body["items"][0]["username"] == "raj.kumar"


def test_admin_can_promote_a_viewer(
    admin_client: TestClient, make_user: Callable[..., User]
) -> None:
    user = make_user(UserRole.VIEWER, username="promote.me", email="p@example.com")

    response = admin_client.patch(f"{USERS}/{user.id}", json={"role": "engineer"})

    assert response.status_code == 200
    assert response.json()["role"] == "engineer"


def test_promotion_unlocks_project_creation_immediately(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    """Authorisation reads the database, so a promotion applies to the next request."""
    user = make_user(UserRole.VIEWER)
    headers = auth_headers(user)
    body = {
        "project_name": "After promotion",
        "source_environment": "on-prem",
        "target_environment": "aws",
        "database_type": "MySQL",
    }

    assert db_client.post(PROJECTS, json=body, headers=headers).status_code == 403

    admin_client.patch(f"{USERS}/{user.id}", json={"role": "engineer"})

    assert db_client.post(PROJECTS, json=body, headers=headers).status_code == 201


def test_admin_can_deactivate_and_reactivate(
    admin_client: TestClient, db_client: TestClient, make_user: Callable[..., User]
) -> None:
    user = make_user(UserRole.ENGINEER, username="leaver", email="leaver@example.com")

    off = admin_client.patch(f"{USERS}/{user.id}", json={"is_active": False})
    assert off.status_code == 200
    assert off.json()["is_active"] is False

    on = admin_client.patch(f"{USERS}/{user.id}", json={"is_active": True})
    assert on.json()["is_active"] is True


def test_admin_cannot_demote_themselves(
    admin_client: TestClient, make_user: Callable[..., User]
) -> None:
    """Self-demotion would lock the last admin out of user management."""
    me = admin_client.get(ME).json()

    response = admin_client.patch(f"{USERS}/{me['id']}", json={"role": "viewer"})

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "self_lockout"


def test_admin_cannot_deactivate_themselves(admin_client: TestClient) -> None:
    me = admin_client.get(ME).json()

    response = admin_client.patch(f"{USERS}/{me['id']}", json={"is_active": False})

    assert response.status_code == 403


def test_last_admin_cannot_be_demoted(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    """A second admin demoting the only *other* admin is fine; demoting the last one
    is not. Here: one admin (the client) tries to demote itself indirectly by
    removing admin from the only non-self admin, leaving zero."""

    other_admin = make_user(UserRole.ADMIN, username="second", email="second@example.com")
    other_headers = auth_headers(other_admin)

    # `other_admin` demotes the client's admin -> that would leave only one admin
    # (`other_admin`), which is allowed.
    client_admin_id = db_client.get(ME, headers=admin_client.headers).json()["id"]
    assert (
        db_client.patch(
            f"{USERS}/{client_admin_id}", json={"role": "viewer"}, headers=other_headers
        ).status_code
        == 200
    )

    # Now `other_admin` is the last admin; demoting it must fail.
    response = db_client.patch(f"{USERS}/{other_admin.id}", json={"role": "viewer"}, headers=other_headers)
    assert response.status_code == 403
    assert response.json()["error"]["code"] in {"self_lockout", "last_admin"}


def test_updating_a_missing_user_returns_404(admin_client: TestClient) -> None:
    response = admin_client.patch(f"{USERS}/999999", json={"role": "engineer"})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_invalid_role_returns_422(admin_client: TestClient, make_user: Callable[..., User]) -> None:
    user = make_user(UserRole.VIEWER)

    response = admin_client.patch(f"{USERS}/{user.id}", json={"role": "superuser"})

    assert response.status_code == 422


def test_unknown_field_is_rejected(admin_client: TestClient, make_user: Callable[..., User]) -> None:
    user = make_user(UserRole.VIEWER)

    response = admin_client.patch(f"{USERS}/{user.id}", json={"password_hash": "x"})

    assert response.status_code == 422, "the hash must not be writable through the API"
