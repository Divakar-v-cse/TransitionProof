"""Password hashing and JWT issuing/validation.

TWO SEPARATE PROBLEMS, TWO SEPARATE TOOLS
-----------------------------------------
* **Passwords** are hashed with Argon2id and never leave the server. A hash cannot
  be reversed - the only way to check a password is to hash the attempt and compare.
* **Sessions** use a signed JWT: the server does not store it, it only verifies the
  signature and the claims on each request.

HASHING IS NOT ENCRYPTION
-------------------------
Encryption is reversible with a key. Hashing is one-way. If an attacker steals the
users table, they get Argon2 hashes, each with its own random salt - they cannot
decrypt them, and they cannot reuse a precomputed table (rainbow table) because two
identical passwords produce two different hashes.

WHY ARGON2ID
------------
Argon2 is memory-hard: verifying one password deliberately consumes ~64 MB and three
passes. That is invisible for a login (tens of milliseconds) and ruinous for an
attacker trying billions of guesses on a GPU. The cost parameters travel *inside*
the hash string, so raising them later does not invalidate existing hashes -
`needs_rehash` reports which ones should be upgraded on next login.

KANNADA: ಪಾಸ್ವರ್ಡ್ ಅನ್ನು encrypt ಮಾಡುವುದಿಲ್ಲ - hash ಮಾಡುತ್ತೇವೆ. Hash ಅನ್ನು ವಾಪಸ್
ಪರಿವರ್ತಿಸಲು ಸಾಧ್ಯವಿಲ್ಲ; ಬಳಕೆದಾರ ಕೊಟ್ಟ ಪಾಸ್ವರ್ಡ್ ಅನ್ನೇ ಮತ್ತೆ hash ಮಾಡಿ ಹೋಲಿಸುತ್ತೇವೆ.
Argon2 ಉದ್ದೇಶಪೂರ್ವಕವಾಗಿ ನಿಧಾನ ಮತ್ತು memory-ಭಾರೀ - ಹಾಗಾಗಿ ಒಬ್ಬರಿಗೆ login ನಿಧಾನ
ಅನಿಸುವುದಿಲ್ಲ, ಆದರೆ ಲಕ್ಷಾಂತರ ಪ್ರಯತ್ನ ಮಾಡುವವರಿಗೆ ದುಸ್ಸಾಧ್ಯ.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import settings

# One hasher for the process. Defaults: Argon2id, time_cost=3, memory_cost=64 MiB,
# parallelism=4, 16-byte salt, 32-byte output.
_hasher = PasswordHasher()


# ---------------------------------------------------------------------------
# Passwords
# ---------------------------------------------------------------------------
def hash_password(plain_password: str) -> str:
    """Return an Argon2id hash including salt and cost parameters.

    The result looks like `$argon2id$v=19$m=65536,t=3,p=4$<salt>$<hash>` - all the
    information needed to verify it later is inside the string, which is why no
    separate salt column is required.
    """
    return _hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Constant-time comparison, via the library. Never compare hashes with `==`."""
    try:
        return _hasher.verify(password_hash, plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        # Wrong password, corrupted hash, or an unreadable algorithm: all false.
        return False


def needs_rehash(password_hash: str) -> bool:
    """True when the stored hash uses weaker parameters than the current policy."""
    try:
        return _hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    """A real Argon2 hash used to equalise timing for unknown accounts.

    Computed once, on first use, so importing this module stays cheap.
    """
    return _hasher.hash("timing-equalisation-placeholder")


def simulate_verification(plain_password: str) -> None:
    """Burn the same CPU time as a real verification, then do nothing.

    Without this, "unknown email" returns in ~1 ms while "wrong password" takes
    ~50 ms. An attacker can measure that difference and enumerate which emails have
    accounts. Verifying against a dummy hash removes the signal.
    """
    try:
        _hasher.verify(_dummy_hash(), plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        pass


# ---------------------------------------------------------------------------
# Tokens
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class IssuedToken:
    """What the login endpoint needs to return, and what logout needs to revoke."""

    token: str
    jti: str
    issued_at: datetime
    expires_at: datetime

    @property
    def expires_in_seconds(self) -> int:
        return max(0, int((self.expires_at - datetime.now(UTC)).total_seconds()))


@dataclass(frozen=True)
class TokenClaims:
    """The verified contents of a token. Never trust a token without this step."""

    subject: str
    role: str
    jti: str
    issued_at: datetime
    expires_at: datetime


class TokenError(Exception):
    """Base class for rejected tokens. Mapped to HTTP 401 by the dependency."""

    code = "invalid_token"
    message = "The access token is invalid."


class TokenExpiredError(TokenError):
    code = "token_expired"
    message = "The access token has expired. Please sign in again."


def create_access_token(
    *,
    subject: str | int,
    role: str,
    expires_minutes: int | None = None,
) -> IssuedToken:
    """Mint a signed access token for one user.

    Claims:
      sub  - user id (as string, per RFC 7519)
      role - so authorisation does not need a database round trip for the role
      jti  - unique token id, the handle used for revocation
      iat  - issued at
      exp  - expiry, enforced by the decoder
      iss  - issuer, verified on decode
      aud  - audience, verified on decode
      type - "access", so a future refresh token cannot be used as an access token
    """
    now = datetime.now(UTC)
    lifetime = settings.access_token_expire_minutes if expires_minutes is None else expires_minutes
    expires_at = now + timedelta(minutes=lifetime)

    payload = {
        "sub": str(subject),
        "role": role,
        "jti": uuid.uuid4().hex,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "type": "access",
    }
    token = jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)

    return IssuedToken(
        token=token, jti=payload["jti"], issued_at=now, expires_at=expires_at
    )


def decode_access_token(token: str) -> TokenClaims:
    """Verify signature, algorithm, expiry, issuer, audience - in that order of risk.

    `algorithms=[...]` is an allow-list. Passing `algorithms=None` or trusting the
    token's own `alg` header is the classic JWT vulnerability ("alg: none"), where
    an attacker rewrites the header and skips the signature entirely.
    """
    try:
        payload = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.jwt_algorithm],
            audience=settings.jwt_audience,
            issuer=settings.jwt_issuer,
            options={"require": ["exp", "iat", "sub", "jti", "aud", "iss"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise TokenExpiredError from exc
    except jwt.InvalidTokenError as exc:
        # Bad signature, wrong algorithm, wrong audience/issuer, malformed string.
        raise TokenError from exc

    if payload.get("type") != "access":
        raise TokenError("Unexpected token type.")

    try:
        return TokenClaims(
            subject=str(payload["sub"]),
            role=str(payload["role"]),
            jti=str(payload["jti"]),
            issued_at=datetime.fromtimestamp(int(payload["iat"]), tz=UTC),
            expires_at=datetime.fromtimestamp(int(payload["exp"]), tz=UTC),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise TokenError("Token claims are incomplete.") from exc
