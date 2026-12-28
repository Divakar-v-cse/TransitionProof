"""FastAPI dependencies for authentication and role checks.

WHY DEPENDENCIES INSTEAD OF A DECORATOR OR MIDDLEWARE
----------------------------------------------------
A dependency runs *before* the endpoint and its result is injected as an argument.
That gives three things:

  * **Type safety** - the handler receives a real `User` instance, not a dict;
  * **Automatic documentation** - FastAPI shows the security scheme in `/docs`;
  * **Reusability** - `require_roles(...)` composes into one-line guards.

Middleware cannot do this cleanly: it runs before routing, so it cannot know which
roles a specific endpoint requires.

THE ORDER OF CHECKS MATTERS
---------------------------
401 before 403, always. First "do I know who you are?" (token valid, user exists,
account active, token not revoked), then "may this role do this?". Returning 403 to
an anonymous request leaks that the endpoint exists and is protected.

KANNADA: ಮೊದಲು "ನೀನು ಯಾರು?" (401), ನಂತರ "ಇದನ್ನು ಮಾಡಲು ಅನುಮತಿ ಇದೆಯೇ?" (403).
ವ್ಯವಸ್ಥೆ ಬದಲಾಯಿಸಬೇಡಿ - ಬದಲಾಯಿಸಿದರೆ ಯಾವ endpoint ಇದೆ ಎಂದು ಹೊರಗಿನವರಿಗೆ ತಿಳಿಯುತ್ತದೆ.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.enums import UserRole
from app.core.errors import ForbiddenError, UnauthorizedError
from app.core.logging import bind_log_context
from app.core.security import TokenClaims, TokenError, decode_access_token
from app.db.session import get_db
from app.models.user import User
from app.services.tokens import is_revoked

# `auto_error=False` lets us return OUR error envelope instead of FastAPI's default
# 403 for a missing header. A missing token is a 401, not a 403.
bearer_scheme = HTTPBearer(
    scheme_name="BearerToken",
    auto_error=False,
    description="Paste the access_token returned by POST /api/v1/auth/login.",
)


def get_token_claims(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> TokenClaims:
    """Decode and verify the bearer token. Raises 401 on any problem."""
    if credentials is None or not credentials.credentials:
        raise UnauthorizedError("Authentication required: provide a bearer token.")

    try:
        return decode_access_token(credentials.credentials)
    except TokenError as exc:
        # `code` distinguishes expired / invalid for the client, but never leaks
        # *why* the signature failed.
        raise UnauthorizedError(exc.message, code=exc.code) from exc


def get_current_user(
    claims: Annotated[TokenClaims, Depends(get_token_claims)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    """Resolve the token's subject to a live, active, non-revoked user."""
    if is_revoked(db, claims.jti):
        raise UnauthorizedError(
            "This session has been logged out. Please sign in again.",
            code="token_revoked",
        )

    try:
        user_id = int(claims.subject)
    except (TypeError, ValueError) as exc:
        raise UnauthorizedError("The token subject is invalid.", code="invalid_token") from exc

    user = db.get(User, user_id)
    if user is None:
        raise UnauthorizedError(
            "The account for this token no longer exists.", code="user_not_found"
        )
    if not user.is_active:
        raise ForbiddenError("This account has been disabled.", code="account_disabled")

    # Every log line written after this point in the request carries the user id.
    # This dependency runs in a worker thread; `bind_log_context` mutates the
    # request's context dict in place, which is what makes the value visible to the
    # middleware's access line (see app/core/logging.py for why `set()` is not used).
    bind_log_context(user_id=user.id)
    return user


def require_roles(*allowed: UserRole):
    """Build a dependency that allows only the listed roles (403 otherwise).

    Used as `Depends(require_roles(UserRole.ADMIN, UserRole.ENGINEER))`, so the
    permission lives next to the endpoint it protects and is visible in review.
    """
    allowed_set = set(allowed)

    def guard(current_user: Annotated[User, Depends(get_current_user)]) -> User:
        if current_user.role not in allowed_set:
            raise ForbiddenError(
                f"This action requires one of: {', '.join(sorted(r.value for r in allowed_set))}.",
                code="insufficient_role",
            )
        return current_user

    return guard


# Convenience aliases: routers read like English instead of nested Depends().
CurrentUser = Annotated[User, Depends(get_current_user)]
AdminUser = Annotated[User, Depends(require_roles(UserRole.ADMIN))]
EngineerUser = Annotated[User, Depends(require_roles(UserRole.ADMIN, UserRole.ENGINEER))]
