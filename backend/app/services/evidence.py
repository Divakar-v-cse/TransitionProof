"""Evidence service: permissions, validation order, and the two-store consistency dance.

THE HARD PART OF FILE UPLOAD IS NOT THE UPLOAD
----------------------------------------------
It is the fact that **two stores must agree**: a database row and a file on disk. There
is no transaction spanning them. Every failure mode is a chance to leave them
disagreeing:

| failure | result without care |
|---------|--------------------|
| file written, DB insert fails | orphan file nobody can see - disk fills silently |
| DB row committed, file write fails | row that 404s on download - a broken promise |
| duplicate detected after writing | two files, one row - wasted space, confusing state |
| upload rejected mid-stream | half a file left behind |

This module handles each one explicitly. The order below is the order the tests assume:

1. permission (cheapest, and refuses before any bytes are copied)
2. filename + declared MIME type
3. actual signature bytes
4. type-specific content checks (ZIP contents, JSON parse)
5. stream to storage, hashing and enforcing the size limit on the way
6. duplicate check using the checksum (delete the new file if it is a duplicate)
7. database insert (delete the new file if the insert fails)

KANNADA: ಇಲ್ಲಿ ಎರಡು ಜಾಗಗಳನ್ನು ಹೊಂದಿಸಬೇಕು - database ಸಾಲು ಮತ್ತು disk ನಲ್ಲಿನ ಫೈಲ್.
ಎರಡೂ ಒಂದೇ ಆಗಿರಬೇಕು. ಯಾವುದೇ ಹಂತ ತಪ್ಪಾದರೂ ಉಳಿದದ್ದನ್ನು ಅಳಿಸುತ್ತೇವೆ - ಅನಾಥ ಫೈಲ್ ಆಗಲಿ,
ಅನಾಥ ಸಾಲು ಆಗಲಿ ಉಳಿಯಬಾರದು.
"""

from __future__ import annotations

from typing import BinaryIO

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.enums import EvidenceCategory, UserRole
from app.core.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    PayloadTooLargeError,
    StorageUnavailableError,
)
from app.core.logging import get_logger
from app.models.evidence import Evidence
from app.models.project import MigrationProject
from app.models.user import User
from app.schemas.evidence import EvidenceUpdate
from app.services import audit as audit_service
from app.services import projects as project_service
from app.services.file_validation import (
    HEAD_BYTES,
    normalise_filename,
    resolve_declared_type,
    validate_archive,
    validate_json_document,
    validate_signature,
)
from app.services.storage import StorageError, StorageTooLargeError, get_storage

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Permissions - composed from Phase 5, never re-implemented
# ---------------------------------------------------------------------------
def _project_for_upload(db: Session, project_id: int, actor: User) -> MigrationProject:
    """Uploading needs edit rights on the project (owner or assigned engineer).

    `get_project_for_view` gives 404 for an invisible project (no existence oracle),
    and `can_edit` then gives 403 for a visible one the caller may only read.
    """
    project = project_service.get_project_for_view(db, project_id, actor)
    if not project_service.can_edit(db, project, actor):
        raise ForbiddenError(
            "You can view this project but not add evidence to it.",
            code="read_only_project",
        )
    return project


def _evidence_or_404(db: Session, evidence_id: int) -> Evidence:
    evidence = db.get(Evidence, evidence_id)
    if evidence is None:
        raise NotFoundError(f"Evidence {evidence_id} does not exist.")
    return evidence


def get_evidence_for_view(db: Session, evidence_id: int, actor: User) -> Evidence:
    """Load evidence, then authorise against its PROJECT - the IDOR guard.

    This is the whole defence against `/api/v1/evidence/17` being read by anyone who
    can count. Knowing an id is not permission; being able to see the project is.
    An inaccessible record answers 404, exactly like a non-existent one.
    """
    evidence = _evidence_or_404(db, evidence_id)
    if not project_service.can_view(db, evidence.project, actor):
        logger.info(
            "evidence_access_denied evidence_id=%s user_id=%s reason=not_visible",
            evidence_id,
            actor.id,
        )
        raise NotFoundError(f"Evidence {evidence_id} does not exist.")
    return evidence


def _require_metadata_editor(evidence: Evidence, actor: User) -> None:
    """Admin may correct any record; an engineer only their own uploads."""
    if actor.role is UserRole.ADMIN:
        return
    if actor.role is UserRole.ENGINEER and evidence.uploaded_by == actor.id:
        return
    raise ForbiddenError(
        "You can only edit evidence you uploaded yourself.",
        code="not_your_evidence",
    )


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------
def create_evidence(
    db: Session,
    *,
    project_id: int,
    actor: User,
    stream: BinaryIO,
    filename: str | None,
    content_type: str | None,
    category: EvidenceCategory,
    description: str | None,
    declared_size: int | None = None,
) -> Evidence:
    """Validate, store, then record. Nothing is written until every check has passed."""
    project = _project_for_upload(db, project_id, actor)

    # Fast refusal when the client told us the length up front. It is advisory only
    # (the client could lie) - the storage layer enforces the same limit while copying,
    # which is the guarantee.
    if declared_size is not None and declared_size > settings.upload_limit_bytes:
        raise PayloadTooLargeError(
            f"Files must be {settings.max_upload_size_mb} MB or smaller.",
            details={"limit_bytes": settings.upload_limit_bytes, "received_bytes": declared_size},
        )

    safe_name = normalise_filename(filename)
    spec = resolve_declared_type(safe_name, content_type)

    # Peek at the first bytes, then rewind: the signature check needs a sample, and the
    # storage layer needs the whole stream from the beginning.
    head = stream.read(HEAD_BYTES)
    stream.seek(0)
    validate_signature(head, spec)

    if spec.is_archive:
        validate_archive(stream)
    if spec.extension == ".json":
        validate_json_document(stream)

    storage = get_storage()
    try:
        stored = storage.save(
            stream,
            project_id=project.id,
            extension=spec.extension,
            max_bytes=settings.upload_limit_bytes,
            # The MIME type we validated from the magic bytes, not the one the client
            # declared - so an S3 object's ContentType is as trustworthy as the file.
            content_type=spec.canonical_mime,
        )
    except StorageTooLargeError as exc:
        # The partial file was already removed by the storage layer.
        logger.info("evidence_upload_rejected reason=too_large project_id=%s", project.id)
        raise PayloadTooLargeError(
            f"Files must be {settings.max_upload_size_mb} MB or smaller.",
            details={"limit_bytes": settings.upload_limit_bytes},
        ) from exc
    except StorageError as exc:
        logger.error("evidence_storage_failed project_id=%s error=%s", project.id, exc)
        raise StorageUnavailableError() from exc

    # Duplicate detection uses the checksum we just computed - the same bytes in the
    # same project are the same evidence, whatever the filename says.
    existing_id = db.scalar(
        select(Evidence.id).where(
            Evidence.project_id == project.id,
            Evidence.checksum == stored.checksum,
        )
    )
    if existing_id is not None:
        storage.delete(stored.key)  # do not keep the second copy
        logger.info(
            "evidence_duplicate project_id=%s existing_id=%s", project.id, existing_id
        )
        raise ConflictError(
            "This exact file has already been uploaded to this project.",
            code="duplicate_evidence",
            details={"evidence_id": existing_id},
        )

    evidence = Evidence(
        project_id=project.id,
        uploaded_by=actor.id,
        file_name=safe_name,
        storage_key=stored.key,
        file_type=spec.canonical_mime,
        file_size=stored.size,
        category=category,
        description=description,
        checksum=stored.checksum,
    )
    db.add(evidence)

    try:
        db.commit()
    except IntegrityError as exc:
        # Two identical uploads raced: the UNIQUE(project_id, checksum) constraint is
        # the real guarantee, the pre-check above is only the friendly message.
        db.rollback()
        storage.delete(stored.key)
        logger.info("evidence_duplicate_race project_id=%s", project.id)
        raise ConflictError(
            "This exact file has already been uploaded to this project.",
            code="duplicate_evidence",
        ) from exc
    except SQLAlchemyError as exc:
        # Database problem: remove the file we just wrote, or it becomes an orphan
        # that no API call can ever reach.
        db.rollback()
        storage.delete(stored.key)
        logger.error("evidence_commit_failed project_id=%s", project.id)
        raise StorageUnavailableError(
            "The evidence could not be recorded. Please try again."
        ) from exc

    db.refresh(evidence)
    audit_service.record(
        db,
        action="evidence.uploaded",
        actor=actor,
        project_id=project.id,
        entity_type="evidence", entity_id=evidence.id,
        description=f"Evidence '{evidence.file_name}' uploaded.",
        payload={"file_name": evidence.file_name, "size_bytes": evidence.file_size},
        commit=True,
    )
    logger.info(
        "evidence_uploaded id=%s project_id=%s bytes=%s category=%s by=%s",
        evidence.id,
        project.id,
        evidence.file_size,
        evidence.category.value,
        actor.id,
    )
    return evidence


# ---------------------------------------------------------------------------
# Read
# ---------------------------------------------------------------------------
def list_evidence(
    db: Session,
    *,
    project_id: int,
    actor: User,
    limit: int = 50,
    offset: int = 0,
    category: EvidenceCategory | None = None,
) -> tuple[list[Evidence], int]:
    """One page of a project's evidence, newest first, plus the filtered total.

    Two queries for the familiar reason: the page is LIMITed, the count must not be.
    """
    project_service.get_project_for_view(db, project_id, actor)

    filters = [Evidence.project_id == project_id]
    if category is not None:
        filters.append(Evidence.category == category)

    page_stmt = (
        select(Evidence)
        .where(*filters)
        .order_by(Evidence.created_at.desc(), Evidence.id.desc())
        .limit(limit)
        .offset(offset)
    )
    count_stmt = select(func.count()).select_from(Evidence).where(*filters)

    items = list(db.scalars(page_stmt).unique().all())
    total = db.scalar(count_stmt) or 0
    return items, total


def get_evidence(db: Session, evidence_id: int, actor: User) -> Evidence:
    """Details for one record (metadata only - the bytes need /download)."""
    return get_evidence_for_view(db, evidence_id, actor)


# ---------------------------------------------------------------------------
# Update
# ---------------------------------------------------------------------------
def update_evidence(
    db: Session, evidence_id: int, payload: EvidenceUpdate, actor: User
) -> Evidence:
    """Change the description and/or category. Nothing else is writable."""
    evidence = get_evidence_for_view(db, evidence_id, actor)
    _require_metadata_editor(evidence, actor)

    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        return evidence

    for field, value in changes.items():
        setattr(evidence, field, value)

    db.commit()
    db.refresh(evidence)
    audit_service.record(
        db,
        action="evidence.updated",
        actor=actor,
        project_id=evidence.project_id,
        entity_type="evidence", entity_id=evidence.id,
        description=f"Evidence metadata updated: {', '.join(sorted(changes))}.",
        payload={"fields": sorted(changes)},
        commit=True,
    )
    logger.info(
        "evidence_updated id=%s fields=%s by=%s", evidence.id, sorted(changes), actor.id
    )
    return evidence


# ---------------------------------------------------------------------------
# Delete
# ---------------------------------------------------------------------------
def delete_evidence(db: Session, evidence_id: int, actor: User) -> None:
    """Delete the row first, then the bytes.

    That order is deliberate. If the row goes and the file deletion fails, the worst
    outcome is an unreachable file on disk (invisible, cleaned up by a later
    reconciliation job). If the file went first and the commit failed, the API would
    keep advertising evidence that can never be downloaded - a visible broken promise.
    Prefer the invisible failure.
    """
    if actor.role is not UserRole.ADMIN:
        # Matches Phase 5: engineers cannot delete records they do not own, and there
        # is no per-project "delete permission" flag yet, so admins delete evidence.
        raise ForbiddenError(
            "Deleting evidence requires the admin role.", code="delete_requires_admin"
        )

    evidence = _evidence_or_404(db, evidence_id)
    storage_key = evidence.storage_key
    project_id = evidence.project_id

    db.delete(evidence)
    db.commit()

    try:
        removed = get_storage().delete(storage_key)
        audit_service.record(
            db,
            action="evidence.deleted",
            actor=actor,
            project_id=project_id,
            entity_type="evidence",
            entity_id=evidence_id,
            description=f"Evidence {evidence_id} deleted; stored file removed={removed}.",
            commit=True,
        )
        logger.info(
            "evidence_deleted id=%s project_id=%s file_removed=%s by=%s",
            evidence_id,
            project_id,
            removed,
            actor.id,
        )
    except StorageError:
        # The record is gone; the leftover file is logged for reconciliation and does
        # not fail a request that has already succeeded in the database.
        logger.error(
            "evidence_file_orphaned id=%s storage_key=%s", evidence_id, storage_key
        )


# ---------------------------------------------------------------------------
# Download support
# ---------------------------------------------------------------------------
def resolve_download(db: Session, evidence_id: int, actor: User) -> tuple[Evidence, object]:
    """Authorise the download and hand back the evidence plus its storage backend.

    `exists()` is checked here, before the response starts, because a
    StreamingResponse sends its 200 headers before the first byte is read. Without
    this check, a missing file would produce a 200 with a truncated body instead of a
    clean 404.
    """
    evidence = get_evidence_for_view(db, evidence_id, actor)
    storage = get_storage()

    if not storage.exists(evidence.storage_key):
        logger.error(
            "evidence_file_missing id=%s storage_key=%s", evidence_id, evidence.storage_key
        )
        raise NotFoundError(
            "The stored file for this evidence is missing. Contact an administrator.",
            code="storage_missing",
        )

    logger.info("evidence_downloaded id=%s by=%s", evidence_id, actor.id)
    return evidence, storage
