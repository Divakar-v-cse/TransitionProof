"""project_members: which extra people may see and edit one project.

WHY A JOIN TABLE AND NOT A COLUMN
---------------------------------
An engineer needs to be "assigned to" several projects, and a project has several
engineers. A single `assigned_user_id` column would force one person per project.
A comma-separated list of ids in a text column would make every query a string
search and break referential integrity. A join table is the only shape that
models many-to-many honestly.

WHY THE OWNER IS NOT A MEMBER ROW
---------------------------------
The owner is already stored on `migration_projects.owner_id`. Copying them into
this table would create two answers to "who owns this?", and two answers always
drift apart. Membership means "additional access", ownership means "accountable".

KANNADA: ಒಂದು project ಗೆ ಹಲವು engineers, ಒಬ್ಬ engineer ಗೆ ಹಲವು projects -
ಹಾಗಾಗಿ ಇದು many-to-many. Owner ಇಲ್ಲಿ ಬರುವುದಿಲ್ಲ, ಏಕೆಂದರೆ owner ಈಗಾಗಲೇ
migration_projects.owner_id ನಲ್ಲಿ ಇದ್ದಾರೆ. ಎರಡು ಕಡೆ ಇಟ್ಟರೆ ಎರಡು ಉತ್ತರ ಬರುತ್ತದೆ.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.time import utcnow
from app.db.base import Base
from app.db.types import UTCDateTime

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.models.project import MigrationProject
    from app.models.user import User


class ProjectMember(Base):
    """One person's access grant on one project."""

    __tablename__ = "project_members"

    # The unique pair is the real guarantee: adding the same person twice must fail
    # at the database, not only in a service-layer pre-check that two concurrent
    # requests can both pass.
    __table_args__ = (
        UniqueConstraint("project_id", "user_id", name="uq_project_members_project_id_user_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    # CASCADE: deleting a project deletes its access grants. They are meaningless
    # without the project.
    project_id: Mapped[int] = mapped_column(
        ForeignKey("migration_projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # Who granted access. Nullable + SET NULL so the grant survives the removal of
    # the admin who made it - the history stays, the person does not have to.
    added_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utcnow
    )

    project: Mapped[MigrationProject] = relationship(back_populates="members")
    # Two foreign keys point at `users`, so the join condition must be explicit or
    # SQLAlchemy cannot tell which one to follow.
    user: Mapped[User] = relationship("User", foreign_keys=[user_id], lazy="joined")

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<ProjectMember project_id={self.project_id} user_id={self.user_id}>"
