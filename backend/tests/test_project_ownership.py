"""Ownership and project-level access: who owns what, who may see it, who may change it.

The rule under test (Phase 5 brief):

| actor     | see                  | create | update                     | delete |
|-----------|----------------------|--------|----------------------------|--------|
| admin     | every project        | yes    | any project                | yes    |
| engineer  | owned + assigned     | yes    | owned + assigned           | no     |
| viewer    | assigned only        | no     | no                         | no     |

Two properties are asserted over and over, because they are the ones that break in
real systems: a global role alone is never enough (project access matters), and a
project-level grant alone is never enough (the global role is a ceiling).
"""

from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.enums import UserRole
from app.models.project_member import ProjectMember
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


def _grant(admin_client: TestClient, project_id: int, user: User):
    return admin_client.post(f"{PROJECTS}/{project_id}/members", json={"user_id": user.id})


# ---------------------------------------------------------------------------
# Creation records ownership
# ---------------------------------------------------------------------------
def test_creator_is_recorded_as_the_owner(
    db_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    engineer = make_user(UserRole.ENGINEER)

    body = db_client.post(PROJECTS, json=_body(), headers=auth_headers(engineer)).json()

    assert body["owner_id"] == engineer.id
    assert body["owner_username"] == engineer.username


def test_owner_id_cannot_be_supplied_at_creation(
    db_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    """Ownership comes from the token. If the body could set it, the audit trail
    would name whoever the client chose."""
    engineer = make_user(UserRole.ENGINEER)

    response = db_client.post(
        PROJECTS, json=_body(owner_id=engineer.id + 1), headers=auth_headers(engineer)
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


# ---------------------------------------------------------------------------
# Visibility
# ---------------------------------------------------------------------------
def test_engineer_cannot_see_another_engineers_project(
    db_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    author = make_user(UserRole.ENGINEER)
    stranger = make_user(UserRole.ENGINEER)
    created = db_client.post(PROJECTS, json=_body(), headers=auth_headers(author)).json()

    stranger_headers = auth_headers(stranger)
    listing = db_client.get(PROJECTS, headers=stranger_headers)
    single = db_client.get(f"{PROJECTS}/{created['id']}", headers=stranger_headers)

    assert listing.json()["total"] == 0
    assert single.status_code == 404, "404, not 403: do not confirm that it exists"


def test_admin_sees_every_project(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    engineer = make_user(UserRole.ENGINEER)
    db_client.post(PROJECTS, json=_body("Engineer project"), headers=auth_headers(engineer))
    admin_client.post(PROJECTS, json=_body("Admin project"))

    listing = admin_client.get(PROJECTS)

    assert listing.json()["total"] == 2


def test_assigned_engineer_can_view_and_update(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    collaborator = make_user(UserRole.ENGINEER)
    created = admin_client.post(PROJECTS, json=_body()).json()

    assert _grant(admin_client, created["id"], collaborator).status_code == 201

    headers = auth_headers(collaborator)
    assert db_client.get(PROJECTS, headers=headers).json()["total"] == 1
    updated = db_client.put(
        f"{PROJECTS}/{created['id']}", json={"description": "Reviewed by the assignee"}, headers=headers
    )
    assert updated.status_code == 200
    assert updated.json()["description"] == "Reviewed by the assignee"


def test_assigned_viewer_can_read_but_not_write(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    """Membership is not a promotion: the global role stays a ceiling."""
    viewer = make_user(UserRole.VIEWER)
    created = admin_client.post(PROJECTS, json=_body()).json()
    _grant(admin_client, created["id"], viewer)

    headers = auth_headers(viewer)
    assert db_client.get(f"{PROJECTS}/{created['id']}", headers=headers).status_code == 200

    response = db_client.put(
        f"{PROJECTS}/{created['id']}", json={"description": "nope"}, headers=headers
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "insufficient_role"


def test_unassigned_project_is_invisible_but_revocable_grant_restores_it(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    """Access is a row, so it can be taken away as easily as it was given."""
    viewer = make_user(UserRole.VIEWER)
    created = admin_client.post(PROJECTS, json=_body()).json()
    headers = auth_headers(viewer)
    _grant(admin_client, created["id"], viewer)

    assert db_client.get(f"{PROJECTS}/{created['id']}", headers=headers).status_code == 200

    revoked = admin_client.delete(f"{PROJECTS}/{created['id']}/members/{viewer.id}")
    assert revoked.status_code == 204

    assert db_client.get(f"{PROJECTS}/{created['id']}", headers=headers).status_code == 404


# ---------------------------------------------------------------------------
# Access management rules
# ---------------------------------------------------------------------------
def test_member_cannot_be_added_twice(
    admin_client: TestClient, make_user: Callable[..., User]
) -> None:
    collaborator = make_user(UserRole.ENGINEER)
    created = admin_client.post(PROJECTS, json=_body()).json()
    _grant(admin_client, created["id"], collaborator)

    duplicate = _grant(admin_client, created["id"], collaborator)

    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "already_member"


def test_owner_cannot_be_added_as_a_member(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    """Two answers to "why can this person edit?" is how permission bugs start."""
    owner = make_user(UserRole.ENGINEER)
    created = db_client.post(PROJECTS, json=_body(), headers=auth_headers(owner)).json()

    response = _grant(admin_client, created["id"], owner)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "already_owner"


def test_adding_an_unknown_user_returns_404(
    admin_client: TestClient,
) -> None:
    created = admin_client.post(PROJECTS, json=_body()).json()

    response = admin_client.post(f"{PROJECTS}/{created['id']}/members", json={"user_id": 987654})

    assert response.status_code == 404


def test_only_an_admin_manages_access(
    db_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    owner = make_user(UserRole.ENGINEER)
    other = make_user(UserRole.ENGINEER)
    headers = auth_headers(owner)
    created = db_client.post(PROJECTS, json=_body(), headers=headers).json()

    response = db_client.post(
        f"{PROJECTS}/{created['id']}/members", json={"user_id": other.id}, headers=headers
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "insufficient_role"


def test_member_list_shows_who_has_access(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    collaborator = make_user(UserRole.ENGINEER)
    created = admin_client.post(PROJECTS, json=_body()).json()
    _grant(admin_client, created["id"], collaborator)

    body = db_client.get(
        f"{PROJECTS}/{created['id']}/members", headers=auth_headers(collaborator)
    ).json()

    assert body["total"] == 1
    assert body["items"][0]["username"] == collaborator.username
    assert body["items"][0]["role"] == "engineer"
    assert "password_hash" not in body["items"][0]


# ---------------------------------------------------------------------------
# Ownership transfer
# ---------------------------------------------------------------------------
def test_engineer_cannot_transfer_ownership(
    db_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    owner = make_user(UserRole.ENGINEER)
    other = make_user(UserRole.ENGINEER)
    headers = auth_headers(owner)
    created = db_client.post(PROJECTS, json=_body(), headers=headers).json()

    response = db_client.put(
        f"{PROJECTS}/{created['id']}", json={"owner_id": other.id}, headers=headers
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "owner_change_forbidden"


def test_admin_transfer_moves_access_with_it(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    old_owner = make_user(UserRole.ENGINEER)
    new_owner = make_user(UserRole.ENGINEER)
    old_headers = auth_headers(old_owner)
    created = db_client.post(PROJECTS, json=_body(), headers=old_headers).json()

    transferred = admin_client.put(
        f"{PROJECTS}/{created['id']}", json={"owner_id": new_owner.id}
    )

    assert transferred.status_code == 200
    assert transferred.json()["owner_id"] == new_owner.id
    assert db_client.get(f"{PROJECTS}/{created['id']}", headers=old_headers).status_code == 404
    assert (
        db_client.get(f"{PROJECTS}/{created['id']}", headers=auth_headers(new_owner)).status_code
        == 200
    )


def test_transfer_to_an_assigned_member_removes_the_redundant_grant(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    """Found by the live API walk-through, not by the first version of these tests.

    Promoting a member to owner left their `project_members` row behind, so the
    owner appeared in the member list - exactly the duplicate answer to "why can
    this person edit?" that `add_member` refuses to create.
    """
    member = make_user(UserRole.ENGINEER)
    created = admin_client.post(PROJECTS, json=_body()).json()
    _grant(admin_client, created["id"], member)

    admin_client.put(f"{PROJECTS}/{created['id']}", json={"owner_id": member.id})

    members = admin_client.get(f"{PROJECTS}/{created['id']}/members").json()
    assert members["total"] == 0, "the grant is redundant once they own the project"
    assert (
        db_client.get(f"{PROJECTS}/{created['id']}", headers=auth_headers(member)).status_code
        == 200
    ), "access now comes from ownership, not from the removed grant"


def test_owner_cannot_be_cleared(
    admin_client: TestClient,
) -> None:
    created = admin_client.post(PROJECTS, json=_body()).json()

    response = admin_client.put(f"{PROJECTS}/{created['id']}", json={"owner_id": None})

    assert response.status_code == 422
    # A cross-field rule reports at body level, so the message is what names the field.
    assert any("owner_id" in item["message"] for item in response.json()["error"]["details"])


def test_ownership_cannot_move_to_a_disabled_account(
    admin_client: TestClient, make_user: Callable[..., User]
) -> None:
    created = admin_client.post(PROJECTS, json=_body()).json()
    disabled = make_user(UserRole.ENGINEER, is_active=False)

    response = admin_client.put(
        f"{PROJECTS}/{created['id']}", json={"owner_id": disabled.id}
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "owner_inactive"


# ---------------------------------------------------------------------------
# Filters and cleanup
# ---------------------------------------------------------------------------
def test_mine_filter_returns_only_owned_projects(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    engineer = make_user(UserRole.ENGINEER)
    headers = auth_headers(engineer)
    db_client.post(PROJECTS, json=_body("Mine"), headers=headers)
    assigned = admin_client.post(PROJECTS, json=_body("Assigned to me")).json()
    _grant(admin_client, assigned["id"], engineer)

    all_visible = db_client.get(PROJECTS, headers=headers).json()
    only_mine = db_client.get(PROJECTS, params={"mine": "true"}, headers=headers).json()

    assert all_visible["total"] == 2
    assert only_mine["total"] == 1
    assert only_mine["items"][0]["project_name"] == "Mine"


def test_deleting_a_project_deletes_its_access_grants(
    db_session: Session,
    admin_client: TestClient,
    make_user: Callable[..., User],
) -> None:
    """No orphan rows: the join table cannot outlive the project it describes."""
    collaborator = make_user(UserRole.ENGINEER)
    created = admin_client.post(PROJECTS, json=_body()).json()
    _grant(admin_client, created["id"], collaborator)

    assert admin_client.delete(f"{PROJECTS}/{created['id']}").status_code == 204

    remaining = db_session.scalar(
        select(func.count()).select_from(ProjectMember).where(
            ProjectMember.project_id == created["id"]
        )
    )
    assert remaining == 0


def test_list_total_respects_visibility_not_page_size(
    db_client: TestClient,
    admin_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict],
) -> None:
    """`total` must count what this user may see, not what the table holds."""
    engineer = make_user(UserRole.ENGINEER)
    headers = auth_headers(engineer)
    for i in range(3):
        db_client.post(PROJECTS, json=_body(f"Owned {i}"), headers=headers)
    for i in range(4):
        admin_client.post(PROJECTS, json=_body(f"Other {i}"))

    body = db_client.get(PROJECTS, params={"limit": 2}, headers=headers).json()

    assert len(body["items"]) == 2
    assert body["total"] == 3, "3 visible, 4 invisible, page size 2"
