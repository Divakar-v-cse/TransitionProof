"""Authentication endpoints: register, login, logout, me.

WHY LOGOUT IS A REAL ENDPOINT AND NOT JUST "DELETE THE TOKEN IN THE BROWSER"
----------------------------------------------------------------------------
Deleting a token client-side is a *courtesy*, not a control: anyone who copied it
still has a valid token. `POST /auth/logout` records the token id in the deny-list,
so the token stops working everywhere, immediately.

WHAT LOGOUT DOES NOT DO
-----------------------
It cannot revoke *other* sessions you started on other devices (each token has its
own jti). If you need "log out everywhere", it is a different feature: bump a per-user
`token_version` and reject tokens whose version is stale. That is documented in the
Phase 4 guide rather than pretended to exist here.

KANNADA: Browser ನಲ್ಲಿ ಟೋಕನ್ ಅಳಿಸುವುದು ಕೇವಲ ಸೌಜನ್ಯ - ನಕಲಿಸಿದವರ ಬಳಿ ಅದು ಇನ್ನೂ
ಕೆಲಸ ಮಾಡುತ್ತದೆ. ಆದ್ದರಿಂದ logout endpoint ನಿಜವಾಗಿ ಆ ಟೋಕನ್ ಅನ್ನು ಸರ್ವರ್‌ನಲ್ಲಿ
"ರದ್ದು" ಎಂದು ದಾಖಲಿಸುತ್ತದೆ.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.api.responses import ERROR_RESPONSES
from app.core.deps import CurrentUser, get_token_claims
from app.core.security import TokenClaims, create_access_token
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse, UserRead
from app.services import users as user_service
from app.services.tokens import revoke_token

router = APIRouter(prefix="/auth", tags=["auth"], responses=ERROR_RESPONSES)


@router.post(
    "/register",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new account",
    description=(
        "Creates an account with an Argon2id password hash. The first account in an "
        "empty installation becomes ADMIN so the system is usable; every later "
        "registration produces a VIEWER that an admin can promote."
    ),
    responses={
        409: {"model": UserRead, "description": "Email or username already registered."}
    },
)
def register(
    payload: RegisterRequest,
    db: Annotated[Session, Depends(get_db)],
) -> User:
    """Hash the password and store the user. The plaintext never leaves this call."""
    return user_service.register_user(db, payload)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Log in and receive an access token",
    description=(
        "Returns a signed JWT valid for `ACCESS_TOKEN_EXPIRE_MINUTES`. Every failure "
        "- unknown email, wrong password - returns the same 401 and the same message, "
        "in comparable time, so the endpoint cannot be used to discover accounts."
    ),
    responses={
        401: {
            "model": TokenResponse,
            "description": "Invalid credentials (deliberately indistinguishable).",
        },
        403: {"description": "The account exists but has been disabled."},
    },
)
def login(
    payload: LoginRequest,
    db: Annotated[Session, Depends(get_db)],
) -> TokenResponse:
    user = user_service.authenticate_user(db, str(payload.email), payload.password)
    issued = create_access_token(subject=user.id, role=user.role.value)

    # The token itself is never logged - only its jti, and only on revoke.
    return TokenResponse(
        access_token=issued.token,
        expires_in=issued.expires_in_seconds,
        expires_at=issued.expires_at,
    )


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Revoke the current access token",
    description=(
        "Adds this token's id to the deny-list. Idempotent: calling it twice is not "
        "an error. Works only for the token presented - other devices stay signed in."
    ),
    responses={401: {"description": "No valid token supplied."}},
)
def logout(
    claims: Annotated[TokenClaims, Depends(get_token_claims)],
    current_user: CurrentUser,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    revoke_token(
        db, jti=claims.jti, user_id=current_user.id, expires_at=claims.expires_at
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/me",
    response_model=UserRead,
    summary="Current authenticated user",
    description="Useful for the frontend to restore a session after a page reload.",
    responses={401: {"description": "No valid token supplied."}},
)
def read_current_user(current_user: CurrentUser) -> User:
    return current_user
