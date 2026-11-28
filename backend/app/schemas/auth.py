"""Authentication request/response schemas.

THE MOST IMPORTANT RULE IN THIS FILE
------------------------------------
`password_hash` appears in **no** schema. Response models are whitelists: if a field
is not declared, it cannot be serialised to JSON, no matter what the ORM object
holds. That is why `/auth/me` can return the ORM `User` directly and still be safe -
and there is a test asserting the hash never appears in any auth response.

KANNADA: Response schema ಎಂದರೆ "ಹೊರಗೆ ಹೋಗಬಹುದಾದ fields ನ ಪಟ್ಟಿ". `password_hash`
ಆ ಪಟ್ಟಿಯಲ್ಲಿ ಇಲ್ಲವೇ ಇಲ್ಲ - ಹಾಗಾಗಿ ಅದು ಎಂದಿಗೂ JSON ನಲ್ಲಿ ಕಾಣಿಸುವುದಿಲ್ಲ.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.core.enums import UserRole

# 3-64 chars, letters/digits/dot/dash/underscore. Prevents invisible characters,
# leading spaces and emoji that would look identical in a user list.
Username = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$"),
]

# Length is the requirement; composition rules ("one symbol") are deliberately not
# enforced beyond the obvious - NIST SP 800-63B recommends length and blocks against
# known-breached passwords, because forced symbol rules produce `Password1!` everywhere.
Password = Annotated[str, StringConstraints(min_length=10, max_length=128)]


class RegisterRequest(BaseModel):
    """Body of POST /api/v1/auth/register."""

    model_config = ConfigDict(extra="forbid")

    username: Username = Field(examples=["priya.engineer"])
    email: EmailStr = Field(examples=["priya@example.com"])
    password: Password = Field(examples=["correct-horse-battery"])
    password_confirm: str = Field(
        examples=["correct-horse-battery"],
        description="Must match `password`. Re-typing catches typos before the account exists.",
    )

    @field_validator("email")
    @classmethod
    def _normalise_email(cls, value: str) -> str:
        """Lowercase once, at the boundary.

        Storing `Priya@Example.com` and `priya@example.com` as different rows would
        let one person create two accounts - and the unique index would not help,
        because SQLite and PostgreSQL compare case-sensitively by default.
        """
        return value.strip().lower()

    @field_validator("password")
    @classmethod
    def _sane_password(cls, value: str) -> str:
        if value != value.strip():
            raise ValueError("Password must not start or end with whitespace")
        if value.isdigit():
            raise ValueError("Password must not be only digits")
        return value

    @model_validator(mode="after")
    def _passwords_match(self) -> RegisterRequest:
        if self.password != self.password_confirm:
            raise ValueError("Passwords do not match")
        return self


class LoginRequest(BaseModel):
    """Body of POST /api/v1/auth/login.

    No strength rules here: a login attempt must never tell an attacker what the
    password policy is, and legacy accounts may not satisfy today's policy.
    """

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def _normalise_email(cls, value: str) -> str:
        return value.strip().lower()


class UserRead(BaseModel):
    """A user as the API exposes it - no hash, ever."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    email: EmailStr
    role: UserRole
    is_active: bool
    created_at: datetime


class TokenResponse(BaseModel):
    """Body of a successful login."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="Seconds until expiry.", ge=0)
    expires_at: datetime


class UserList(BaseModel):
    items: list[UserRead]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


class UserUpdate(BaseModel):
    """Body of PATCH /api/v1/users/{id} - admin only, partial update."""

    model_config = ConfigDict(extra="forbid")

    role: UserRole | None = None
    is_active: bool | None = None
