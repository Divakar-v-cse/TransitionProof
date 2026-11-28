"""Tests for registration, login, the current-user endpoint and logout.

The security rules tested here are the ones that are easy to break in a refactor:
no hash in any response, identical failures for unknown email vs wrong password,
and a revoked token that stops working immediately.
"""

from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.enums import UserRole
from app.core.security import create_access_token, decode_access_token
from app.models.user import User
from tests.conftest import TEST_PASSWORD

REGISTER = "/api/v1/auth/register"
LOGIN = "/api/v1/auth/login"
ME = "/api/v1/auth/me"
LOGOUT = "/api/v1/auth/logout"


def _payload(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "username": "priya.engineer",
        "email": "priya@example.com",
        "password": TEST_PASSWORD,
        "password_confirm": TEST_PASSWORD,
    }
    body.update(overrides)
    return body


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------
def test_register_creates_account_without_leaking_the_hash(db_client: TestClient) -> None:
    response = db_client.post(REGISTER, json=_payload())

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["email"] == "priya@example.com"
    # First account in an empty installation -> bootstrap ADMIN (see Phase 4 guide).
    # The next test proves later registrations are VIEWER.
    assert body["role"] == "admin"
    assert body["is_active"] is True
    assert "password" not in body
    assert "password_hash" not in body
    assert "$argon2id$" not in response.text, "a hash must never appear in a response"


def test_first_registered_user_becomes_admin(db_client: TestClient) -> None:
    """Bootstrap rule: an empty installation must not be unusable."""
    body = db_client.post(REGISTER, json=_payload()).json()

    assert body["role"] == "admin"


def test_second_registered_user_is_viewer(db_client: TestClient) -> None:
    db_client.post(REGISTER, json=_payload())
    second = db_client.post(
        REGISTER,
        json=_payload(username="raj", email="raj@example.com"),
    )

    assert second.status_code == 201
    assert second.json()["role"] == "viewer"


def test_duplicate_email_returns_409(db_client: TestClient) -> None:
    db_client.post(REGISTER, json=_payload())

    response = db_client.post(
        REGISTER, json=_payload(username="someone_else")
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "email_taken"


def test_duplicate_email_is_case_insensitive(db_client: TestClient) -> None:
    """`Priya@Example.com` and `priya@example.com` are the same account."""
    db_client.post(REGISTER, json=_payload())

    response = db_client.post(
        REGISTER, json=_payload(username="priya2", email="PRIYA@Example.com")
    )

    assert response.status_code == 409


def test_duplicate_username_returns_409(db_client: TestClient) -> None:
    db_client.post(REGISTER, json=_payload())

    response = db_client.post(REGISTER, json=_payload(email="other@example.com"))

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "username_taken"


def test_password_confirmation_mismatch_returns_422(db_client: TestClient) -> None:
    response = db_client.post(
        REGISTER, json=_payload(password_confirm="something-else-entirely")
    )

    assert response.status_code == 422
    assert "match" in response.json()["error"]["message"].lower() or any(
        "match" in item["message"].lower()
        for item in response.json()["error"]["details"]
    )


def test_short_password_returns_422(db_client: TestClient) -> None:
    response = db_client.post(
        REGISTER, json=_payload(password="short", password_confirm="short")
    )

    assert response.status_code == 422


def test_digits_only_password_returns_422(db_client: TestClient) -> None:
    response = db_client.post(
        REGISTER, json=_payload(password="1234567890123", password_confirm="1234567890123")
    )

    assert response.status_code == 422


def test_invalid_email_returns_422(db_client: TestClient) -> None:
    response = db_client.post(REGISTER, json=_payload(email="not-an-email"))

    assert response.status_code == 422


def test_registration_rejects_unknown_fields(db_client: TestClient) -> None:
    response = db_client.post(REGISTER, json=_payload(role="admin"))

    assert response.status_code == 422, "role must never be self-assigned at registration"


def test_password_is_stored_hashed(db_session, db_client: TestClient) -> None:
    """Read the row directly: the column must contain an Argon2id hash, not the password."""
    db_client.post(REGISTER, json=_payload())

    stored = db_session.query(User).filter(User.email == "priya@example.com").one()

    assert stored.password_hash != TEST_PASSWORD
    assert stored.password_hash.startswith("$argon2id$")
    assert TEST_PASSWORD not in stored.password_hash
    assert TEST_PASSWORD not in repr(stored)


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------
def test_login_returns_a_usable_token(
    db_client: TestClient, make_user: Callable[..., User]
) -> None:
    user = make_user(UserRole.ENGINEER, email="eng@example.com")

    response = db_client.post(LOGIN, json={"email": "eng@example.com", "password": TEST_PASSWORD})

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"]
    assert body["expires_in"] > 0

    # The token really authenticates.
    me = db_client.get(ME, headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200
    assert me.json()["id"] == user.id
    assert "password_hash" not in me.json()


def test_login_is_case_insensitive_on_email(
    db_client: TestClient, make_user: Callable[..., User]
) -> None:
    make_user(email="eng@example.com")

    response = db_client.post(LOGIN, json={"email": "ENG@Example.com", "password": TEST_PASSWORD})

    assert response.status_code == 200


def test_login_with_wrong_password_returns_401(
    db_client: TestClient, make_user: Callable[..., User]
) -> None:
    make_user(email="eng@example.com")

    response = db_client.post(LOGIN, json={"email": "eng@example.com", "password": "wrong-password-1"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


def test_unknown_email_and_wrong_password_are_indistinguishable(
    db_client: TestClient, make_user: Callable[..., User]
) -> None:
    """The endpoint must not reveal which emails have accounts."""
    make_user(email="eng@example.com")

    unknown = db_client.post(LOGIN, json={"email": "nobody@example.com", "password": "wrong-password-1"})
    wrong = db_client.post(LOGIN, json={"email": "eng@example.com", "password": "wrong-password-1"})

    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json()["error"]["code"] == wrong.json()["error"]["code"]
    assert unknown.json()["error"]["message"] == wrong.json()["error"]["message"]


def test_login_on_disabled_account_returns_403(
    db_client: TestClient, make_user: Callable[..., User]
) -> None:
    make_user(email="gone@example.com", is_active=False)

    response = db_client.post(LOGIN, json={"email": "gone@example.com", "password": TEST_PASSWORD})

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "account_disabled"


def test_login_rejects_invalid_email_syntax(db_client: TestClient) -> None:
    response = db_client.post(LOGIN, json={"email": "nope", "password": "whatever-123"})

    assert response.status_code == 422


# ---------------------------------------------------------------------------
# /me and token validation
# ---------------------------------------------------------------------------
def test_me_without_token_returns_401_envelope(db_client: TestClient) -> None:
    response = db_client.get(ME)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_me_with_malformed_token_returns_401(db_client: TestClient) -> None:
    response = db_client.get(ME, headers={"Authorization": "Bearer not.a.jwt"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_token"


def test_me_with_expired_token_returns_401(
    db_client: TestClient, make_user: Callable[..., User]
) -> None:
    user = make_user()
    issued = create_access_token(subject=user.id, role=user.role.value, expires_minutes=-1)

    response = db_client.get(ME, headers={"Authorization": f"Bearer {issued.token}"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "token_expired"


def test_token_signed_with_another_key_is_rejected(
    db_client: TestClient, make_user: Callable[..., User], monkeypatch
) -> None:
    """Signature verification is the whole point of a JWT."""
    user = make_user()
    issued = create_access_token(subject=user.id, role=user.role.value)

    monkeypatch.setattr(settings, "secret_key", "a-completely-different-secret-key-value")

    response = db_client.get(ME, headers={"Authorization": f"Bearer {issued.token}"})

    assert response.status_code == 401


def test_token_for_deleted_user_is_rejected(db_session, db_client: TestClient) -> None:
    from app.models.user import User as UserModel

    user = UserModel(
        username="ghost", email="ghost@example.com", password_hash="x" * 20, role=UserRole.VIEWER
    )
    db_session.add(user)
    db_session.commit()
    issued = create_access_token(subject=user.id, role=user.role.value)

    db_session.delete(user)
    db_session.commit()

    response = db_client.get(ME, headers={"Authorization": f"Bearer {issued.token}"})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "user_not_found"


def test_token_claims_are_verifiable(make_user: Callable[..., User]) -> None:
    """A round trip through mint -> verify, independent of HTTP."""
    user = make_user(UserRole.ADMIN)
    issued = create_access_token(subject=user.id, role=user.role.value)

    claims = decode_access_token(issued.token)

    assert claims.subject == str(user.id)
    assert claims.role == "admin"
    assert claims.jti == issued.jti
    assert claims.expires_at > claims.issued_at


# ---------------------------------------------------------------------------
# Logout / revocation
# ---------------------------------------------------------------------------
def test_logout_revokes_the_token_immediately(
    db_client: TestClient, make_user: Callable[..., User], auth_headers: Callable[[User], dict]
) -> None:
    user = make_user()
    headers = auth_headers(user)

    assert db_client.get(ME, headers=headers).status_code == 200
    assert db_client.post(LOGOUT, headers=headers).status_code == 204

    after = db_client.get(ME, headers=headers)
    assert after.status_code == 401
    assert after.json()["error"]["code"] == "token_revoked"


def test_logout_is_idempotent(
    db_client: TestClient, make_user: Callable[..., User], auth_headers: Callable[[User], dict]
) -> None:
    user = make_user()
    headers = auth_headers(user)

    assert db_client.post(LOGOUT, headers=headers).status_code == 204
    # Second call carries a now-revoked token, so it is rejected before it can
    # revoke anything - 401, not 204. The deny-list is what makes that correct.
    assert db_client.post(LOGOUT, headers=headers).status_code == 401


def test_logout_does_not_affect_another_session(
    db_client: TestClient, make_user: Callable[..., User]
) -> None:
    """Two devices, two tokens: logging out of one must not sign the other out."""
    user = make_user()
    phone = create_access_token(subject=user.id, role=user.role.value)
    laptop = create_access_token(subject=user.id, role=user.role.value)

    phone_headers = {"Authorization": f"Bearer {phone.token}"}
    laptop_headers = {"Authorization": f"Bearer {laptop.token}"}

    db_client.post(LOGOUT, headers=phone_headers)

    assert db_client.get(ME, headers=phone_headers).status_code == 401
    assert db_client.get(ME, headers=laptop_headers).status_code == 200


def test_logout_requires_a_token(db_client: TestClient) -> None:
    assert db_client.post(LOGOUT).status_code == 401
