"""Evidence table: one row per uploaded proof file.

WHY METADATA LIVES IN THE DATABASE AND BYTES DO NOT
---------------------------------------------------
A database is very good at rows, indexes, joins and transactions, and very bad at
holding multi-megabyte binary blobs: they bloat backups, slow every `SELECT *`, and
stream poorly. File storage (a disk today, S3 tomorrow) is the opposite. So each row
holds *facts about* a file - name, size, type, checksum - and `storage_key` is the
only pointer to the bytes.

`storage_key` is deliberately opaque (`evidence/12/9f3c...pdf`). It never contains the
user's filename, so a malicious name cannot influence the path, and it is never
returned by the API, so a client cannot learn the disk layout.

KANNADA: ಫೈಲ್‌ನ ವಿವರಣೆ (ಹೆಸರು, ಗಾತ್ರ, ಪ್ರಕಾರ, checksum) database ನಲ್ಲಿ; ಫೈಲ್‌ನ
ಬೈಟ್‌ಗಳು disk ನಲ್ಲಿ. ಯಾಕೆ? Database ದೊಡ್ಡ binary ಫೈಲ್‌ಗಳಿಗೆ ಸರಿಯಾದ ಜಾಗವಲ್ಲ.
`storage_key` ಒಂದೇ ಸೂಚನೆ - ಮತ್ತು ಅದು random, ಬಳಕೆದಾರರ ಹೆಸರಲ್ಲ.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums import EvidenceCategory
from app.core.time import utcnow
from app.db.base import Base
from app.db.types import UTCDateTime

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.models.project import MigrationProject
    from app.models.user import User

EVIDENCE_CATEGORY_TYPE = SAEnum(
    EvidenceCategory,
    name="evidence_category",
    native_enum=False,
    length=40,
    validate_strings=True,
    values_callable=lambda enum_class: [member.value for member in enum_class],
)


class Evidence(Base):
    """A single uploaded evidence file belonging to one migration project."""

    __tablename__ = "evidence"

    __table_args__ = (
        # DUPLICATE PROTECTION AT THE DATABASE LEVEL.
        # Two identical files in one project are almost always an accidental
        # double-submit, and both would be fed to the verification engine, so a
        # readiness report would count the same proof twice.
        # A service pre-check gives the friendly 409; this constraint is what makes
        # it true under concurrent uploads, where both pre-checks can pass.
        UniqueConstraint("project_id", "checksum", name="uq_evidence_project_id_checksum"),
        # The list endpoint's default query: newest evidence for one project.
        Index("ix_evidence_project_id_created_at", "project_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    # CASCADE: deleting a project deletes its evidence rows. The files are removed by
    # the service in the same operation - see `services/projects.delete_project`.
    project_id: Mapped[int] = mapped_column(
        ForeignKey("migration_projects.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # RESTRICT: an uploader who still has evidence on record cannot be deleted, so the
    # audit trail always names a real person.
    uploaded_by: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    # The ORIGINAL filename, shown to humans and never used to build a path.
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)

    # The opaque pointer to the bytes. Unique across the whole installation, so a key
    # collision can never silently overwrite somebody else's evidence.
    storage_key: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)

    # The MIME type we DETERMINED, not the one the browser claimed. Stored so downloads
    # can return the right Content-Type and so reports can describe the file.
    file_type: Mapped[str] = mapped_column(String(100), nullable=False)

    # BigInteger, not Integer: 10 MB fits in both, but the column should not need a
    # migration the day a customer negotiates a 4 GB limit.
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False)

    category: Mapped[EvidenceCategory] = mapped_column(
        EVIDENCE_CATEGORY_TYPE,
        nullable=False,
        default=EvidenceCategory.OTHER,
        server_default=EvidenceCategory.OTHER.value,
        index=True,
    )

    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # SHA-256 hex digest (64 chars). Used for duplicate detection and, later, so a
    # report can prove which exact file it was based on.
    checksum: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=utcnow, onupdate=utcnow
    )

    project: Mapped[MigrationProject] = relationship(back_populates="evidence")
    uploader: Mapped[User] = relationship(
        "User", foreign_keys=[uploaded_by], lazy="joined"
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (
            f"<Evidence id={self.id} project_id={self.project_id} "
            f"name={self.file_name!r} category={self.category.value if self.category else None}>"
        )
