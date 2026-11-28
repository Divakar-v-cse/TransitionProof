"""User service: registration, authentication, and admin user management.

WHY AUTH LOGIC LIVES HERE AND NOT IN THE ROUTER
-----------------------------------------------
The router decides *what status code* a failure becomes. The service decides *what
counts as a failure*. Keeping that split means:

  * "duplicate email" is detected in exactly one place;
  * authentication is testable without HTTP;
  * Phase 11's frontend cannot accidentally get different rules from Phase 12's
    admin tooling.

THE TWO SECURITY DECISIONS WORTH READING
----------------------------------------
1. **Login never reveals whether the email exists.** Unknown email and wrong
   password return the identical 401 and the same message, and the unknown-email
   path burns the same Argon2 time (`simulate_verification`) so response timing
   cannot be used to enumerate accounts.
2. **Registration deliberately DOES reveal duplicates.** It must: a user needs to
   know their email is already registered in order to log in or reset a password.
   That is a conscious trade-off, documented in the Phase 4 guide.

KANNADA: Login ನಲ್ಲಿ "ಈ email ಇದೆಯೇ?" ಎಂದು ಹೇಳಬಾರದು - ಎರಡೂ ಸಂದರ್ಭಗಳಲ್ಲಿ ಒಂದೇ
401 ಮತ್ತು ಒಂದೇ ಸಂದೇಶ. ಆದರೆ registration ನಲ್ಲಿ duplicate ಎಂದು ಹೇಳಬೇಕು, ಇಲ್ಲದಿದ್ದರೆ
ಬಳಕೆದಾರ ಗೊಂದಲಕ್ಕೀಡಾಗುತ್ತಾನೆ.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.enums import UserRole
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UnauthorizedError
from app.core.logging import get_logger
from app.core.security import (
    hash_password,
    needs_rehash,
    simulate_verification,
    verify_password,
)
from app.models.user import User
from app.schemas.auth import RegisterRequest, UserUpdate

logger = get_logger(__name__)

# The single message used for every failed login. Never add detail here.
_INVALID_CREDENTIALS = "Email or password is incorrect."


def normalise_email(email: str) -> str:
    """One canonical form, used for storage and every lookup."""
    return email.strip().lower()


def get_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == normalise_email(email)))


def get_user_or_404(db: Session, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise NotFoundError(f"User {user_id} does not exist.")
    return user


def count_users(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(User)) or 0


def count_admins(db: Session) -> int:
    return (
        db.scalar(
            select(func.count()).select_from(User).where(User.role == UserRole.ADMIN)
        )
        or 0
    )


def register_user(db: Session, payload: RegisterRequest) -> User:
    """Create an account with an Argon2id hash and return it.

    Bootstrap rule: if the users table is empty, the first registrant becomes ADMIN.
    Without it nobody could ever create a project, because registration always
    produces VIEWER. The rule is safe enough for a single-organisation deployment
    and is logged loudly; on a public deployment, seed the first admin out of band
    instead (see the Phase 4 guide).
    """
    email = normalise_email(str(payload.email))

    # Pre-checks give a specific message. They are NOT the guarantee - two requests
    # can pass both checks at the same time, which is why the unique indexes below
    # are the real enforcement and the IntegrityError branch exists.
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise ConflictError(
            "An account with this email already exists.", code="email_taken"
        )
    if db.scalar(select(User.id).where(User.username == payload.username)) is not None:
        raise ConflictError("That username is already taken.", code="username_taken")

    is_first_user = count_users(db) == 0
    user = User(
        username=payload.username,
        email=email,
        password_hash=hash_password(payload.password),
        role=UserRole.ADMIN if is_first_user else UserRole.VIEWER,
        is_active=True,
    )
    db.add(user)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        # Lost the race: another request inserted the same email or username.
        raise ConflictError(
            "An account with this email or username already exists.",
            code="duplicate_account",
        ) from exc

    db.refresh(user)
    if is_first_user:
        logger.warning(
            "bootstrap_admin_created id=%s username=%s (first registered account)",
            user.id,
            user.username,
        )
    logger.info("user_registered id=%s username=%s role=%s", user.id, user.username, user.role.value)
    return user


def authenticate_user(db: Session, email: str, password: str) -> User:
    """Verify credentials, or raise 401 with a deliberately vague message."""
    user = get_by_email(db, email)

    if user is None:
        # Burn comparable CPU time so "unknown email" and "wrong password" look
        # identical from the outside (see simulate_verification).
        simulate_verification(password)
        logger.info("login_failed reason=unknown_email")
        raise UnauthorizedError(_INVALID_CREDENTIALS, code="invalid_credentials")

    if not verify_password(password, user.password_hash):
        logger.info("login_failed reason=bad_password user_id=%s", user.id)
        raise UnauthorizedError(_INVALID_CREDENTIALS, code="invalid_credentials")

    # Checked *after* the password, so a disabled account is not revealed to
    # someone who does not already know the password.
    if not user.is_active:
        logger.warning("login_blocked reason=inactive user_id=%s", user.id)
        raise ForbiddenError("This account has been disabled.", code="account_disabled")

    # Transparent upgrade: if hashing parameters moved on, re-hash now while the
    # plaintext is available for the only moment it ever is.
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
        db.commit()
        logger.info("password_rehashed user_id=%s", user.id)

    logger.info("login_succeeded user_id=%s role=%s", user.id, user.role.value)
    return user


def list_users(
    db: Session, *, limit: int = 50, offset: int = 0, search: str | None = None
) -> tuple[list[User], int]:
    filters = []
    if search:
        pattern = f"%{search.strip()}%"
        filters.append(User.username.ilike(pattern) | User.email.ilike(pattern))

    page = (
        select(User)
        .where(*filters)
        .order_by(User.created_at.desc(), User.id.desc())
        .limit(limit)
        .offset(offset)
    )
    total = db.scalar(select(func.count()).select_from(User).where(*filters)) or 0
    return list(db.scalars(page).all()), total


def update_user(db: Session, user_id: int, payload: UserUpdate, actor: User) -> User:
    """Admin-only changes, with guards against self-inflicted lockout."""
    user = get_user_or_404(db, user_id)
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        return user

    new_role = changes.get("role")
    new_active = changes.get("is_active")

    if user.id == actor.id:
        if new_role is not None and new_role != UserRole.ADMIN:
            raise ForbiddenError("You cannot remove your own admin role.", code="self_lockout")
        if new_active is False:
            raise ForbiddenError("You cannot deactivate your own account.", code="self_lockout")

    demoting_an_admin = (
        new_role is not None
        and new_role != UserRole.ADMIN
        and user.role == UserRole.ADMIN
    )
    if demoting_an_admin and count_admins(db) <= 1:
        raise ForbiddenError(
            "At least one administrator must remain.", code="last_admin"
        )

    for field, value in changes.items():
        setattr(user, field, value)

    try:
        db.commit()
    except IntegrityError as exc:  # pragma: no cover - no unique fields are editable
        db.rollback()
        raise ConflictError("That change conflicts with an existing user.") from exc

    db.refresh(user)
    logger.info("user_updated id=%s fields=%s by_admin=%s", user.id, sorted(changes), actor.id)
    return user


def enforce_token_lifetime_limit() -> None:
    """Guard against a misconfigured token lifetime.

    A token that lives for a week turns a stolen laptop into a week-long incident.
    Called at startup so the misconfiguration is loud, not silent.
    """
    if settings.access_token_expire_minutes > 24 * 60:
        logger.warning(
            "access_token_expire_minutes=%s is longer than 24h - "
            "consider shortening it",
            settings.access_token_expire_minutes,
        )
