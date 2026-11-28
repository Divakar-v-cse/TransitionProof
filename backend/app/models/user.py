"""User table: structure only in Phase 3.

WHY THE TABLE EXISTS NOW, BEFORE LOGIN EXISTS
---------------------------------------------
Evidence, verification runs and audit entries all need an author. Creating those
tables without a user reference means every one of them needs a migration later.
Modelling `users` first costs one small file and saves three table rebuilds.

WHY THERE IS NO `password` COLUMN
---------------------------------
Only `password_hash` exists, and it is NOT NULL. There is no code path - not even a
placeholder - that stores a plain-text password, so a later login feature cannot
accidentally persist one. In Phase 4 the hash is produced by Argon2id; the algorithm
and cost live in the hashing function, never in this table.

KANNADA: ಇಲ್ಲಿ `password` ಎಂಬ ಕಾಲಮ್ ಇಲ್ಲವೇ ಇಲ್ಲ - `password_hash` ಮಾತ್ರ.
ಹೀಗೆ ಇಟ್ಟರೆ ಯಾವುದೇ ಕೋಡ್ ಪ್ಲೇನ್ ಪಾಸ್ವರ್ಡ್ ಉಳಿಸಲು ಸಾಧ್ಯವಿಲ್ಲ. Phase 4 ನಲ್ಲಿ
Argon2 ಬಳಸಿ hash ಮಾಡುತ್ತೇವೆ.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, String, true
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import UserRole
from app.core.time import utcnow
from app.db.base import Base
from app.db.types import UTCDateTime

USER_ROLE_TYPE = SAEnum(
    UserRole,
    name="user_role",
    native_enum=False,
    length=32,
    validate_strings=True,
    values_callable=lambda enum_class: [member.value for member in enum_class],
)


class User(Base):
    """A person who can sign in and act on projects."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)

    # `unique=True` creates a unique index; index=True would be redundant, so it is
    # omitted here (a unique index is already searchable).
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)

    # 255 chars fits every modern hash ($2b$12$... is 60) and leaves room for a
    # future algorithm change without a migration.
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)

    role: Mapped[UserRole] = mapped_column(
        USER_ROLE_TYPE,
        nullable=False,
        default=UserRole.VIEWER,
        server_default=UserRole.VIEWER.value,
        index=True,
    )

    # Deactivation instead of deletion: audit logs, evidence ownership and
    # verification history must keep pointing at a real person. A deleted user
    # would leave orphan rows or force a cascade that destroys audit history.
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )

    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utcnow
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        # Never include password_hash in a repr: it ends up in logs.
        return f"<User id={self.id} username={self.username!r} role={self.role.value}>"
