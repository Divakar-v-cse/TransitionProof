"""Audit log and generated report rows (Phase 12).

Both tables are append-only by policy: the API exposes no update or delete path for
either. An audit trail you can edit is not an audit trail, and a report that can be
silently regenerated under the same id cannot be used as evidence afterwards.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, Integer, JSON, LargeBinary, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.time import utcnow
from app.db.base import Base
from app.db.types import UTCDateTime


class AuditLog(Base):
    """One recorded action. Never contains secrets or file contents."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # SET NULL on user delete: the action still happened, but the actor row may be gone.
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    username: Mapped[str | None] = mapped_column(String(80), nullable=True)
    project_id: Mapped[int | None] = mapped_column(
        ForeignKey("migration_projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    action: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    entity_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Named `payload` rather than `metadata`: `metadata` is reserved on declarative models.
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)

    project = relationship("MigrationProject", viewonly=True)

    __table_args__ = (
        Index("ix_audit_logs_project_id_timestamp", "project_id", "timestamp"),
        Index("ix_audit_logs_action_timestamp", "action", "timestamp"),
    )


class Report(Base):
    """A rendered snapshot, stored as bytes so a download cannot drift from its row."""

    __tablename__ = "reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("migration_projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    report_format: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    generated_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    generated_by_username: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)

    project = relationship("MigrationProject", viewonly=True)

    __table_args__ = (Index("ix_reports_project_id_created_at", "project_id", "created_at"),)
