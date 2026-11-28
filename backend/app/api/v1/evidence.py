"""Evidence endpoints: upload, list, details, download, update, delete.

TWO NESTING STYLES, ON PURPOSE
------------------------------
    /projects/{project_id}/evidence     - "the evidence OF this project"
    /evidence/{evidence_id}             - "THIS file", whichever project it is in

Uploading and listing always happen in the context of a project, so the id belongs in
the path. A single file is addressed directly, because a client holding an evidence id
should not have to remember which project it came from (and a wrong guess must not be
the difference between a 404 and a 200).

VERSIONING NOTE
---------------
The brief wrote these as `/api/projects/...`. The project's convention since Phase 2 is
that every business endpoint lives under `/api/v1` (probes excepted, because a load
balancer must find them after an API version bump). These endpoints follow the existing
convention: `/api/v1/projects/{id}/evidence` and `/api/v1/evidence/{id}`. One contract,
one prefix - adding a second unversioned tree would mean two things to secure and two
things to document.

PERMISSION SHAPE
----------------
    upload    ENGINEER gate, then project edit rights (owner or assigned)
    list      any authenticated caller, then project visibility
    details   same as list
    download  same as list (a viewer may download - that is what read access means)
    update    ENGINEER gate, visibility, then "admin, or my own upload"
    delete    ADMIN gate
"""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Path, Query, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.responses import PROTECTED_RESPONSES
from app.core.deps import AdminUser, CurrentUser, EngineerUser
from app.core.enums import EvidenceCategory
from app.db.session import get_db
from app.schemas.evidence import EvidenceList, EvidenceRead, EvidenceUpdate, evidence_to_read
from app.services import evidence as evidence_service

router = APIRouter(tags=["evidence"], responses=PROTECTED_RESPONSES)

# 10 MB is the configured default; the text is documentation, the enforcement is real.
_UPLOAD_NOTES = (
    "Uploads are validated three ways - extension, declared MIME type, and the file's "
    "real signature bytes - then hashed with SHA-256. Files are stored under a random "
    "name; the original name is kept only as metadata. Executables are refused, and a "
    "file identical to one already in this project returns 409."
)


def _content_disposition(file_name: str) -> str:
    """Build a download header that is safe for both ASCII and non-ASCII names.

    `filename*` is the RFC 5987 form browsers prefer for names with non-ASCII
    characters; `filename` is the fallback for older clients. Both are quoted so a
    name containing a quote or a newline cannot break out of the header (header
    injection).
    """
    ascii_fallback = file_name.encode("ascii", "ignore").decode().replace('"', "") or "evidence"
    return f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{quote(file_name)}"


@router.post(
    "/projects/{project_id}/evidence",
    response_model=EvidenceRead,
    status_code=status.HTTP_201_CREATED,
    summary="Upload evidence to a project",
    description=(
        "multipart/form-data: `file` (required), `category` (required), `description` "
        "(optional). " + _UPLOAD_NOTES
    ),
    responses={
        404: {"description": "No such project, or no access to it."},
        409: {"description": "This exact file already exists in this project."},
        413: {"description": "The file is larger than the configured limit."},
        422: {"description": "Unsupported type, mismatched MIME type, or bad signature."},
    },
)
def upload_evidence(
    actor: EngineerUser,
    project_id: int = Path(ge=1, description="Project the evidence belongs to."),
    file: UploadFile = File(..., description="PDF, PNG, JPG/JPEG, TXT, CSV, JSON or ZIP."),
    category: EvidenceCategory = Form(..., description="What kind of proof this file is."),
    description: str | None = Form(
        default=None, max_length=2000, description="Optional free text about the file."
    ),
    db: Session = Depends(get_db),
) -> EvidenceRead:
    """Store one file and return its metadata (never its storage location)."""
    evidence = evidence_service.create_evidence(
        db,
        project_id=project_id,
        actor=actor,
        stream=file.file,
        filename=file.filename,
        content_type=file.content_type,
        category=category,
        description=description,
        declared_size=file.size,
    )
    return evidence_to_read(evidence)


@router.get(
    "/projects/{project_id}/evidence",
    response_model=EvidenceList,
    summary="List a project's evidence",
    description="Newest first. Metadata only; use the download endpoint for bytes.",
    responses={404: {"description": "No such project, or no access to it."}},
)
def list_evidence(
    actor: CurrentUser,
    project_id: int = Path(ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    category: EvidenceCategory | None = Query(
        default=None, description="Filter by evidence category."
    ),
    db: Session = Depends(get_db),
) -> EvidenceList:
    items, total = evidence_service.list_evidence(
        db, project_id=project_id, actor=actor, limit=limit, offset=offset, category=category
    )
    return EvidenceList(
        items=[evidence_to_read(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/evidence/{evidence_id}",
    response_model=EvidenceRead,
    summary="Get evidence metadata",
    description="404 when the record does not exist OR its project is not visible to you.",
    responses={404: {"description": "No such evidence, or no access to its project."}},
)
def get_evidence(
    actor: CurrentUser,
    evidence_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> EvidenceRead:
    return evidence_to_read(evidence_service.get_evidence(db, evidence_id, actor))


@router.get(
    "/evidence/{evidence_id}/download",
    summary="Download the stored file",
    description=(
        "Streams the bytes with `Content-Disposition: attachment` and "
        "`X-Content-Type-Options: nosniff`, so a browser downloads the file instead of "
        "rendering it. The storage path is never exposed."
    ),
    response_class=StreamingResponse,
    responses={
        200: {"content": {"application/octet-stream": {}}, "description": "The file bytes."},
        404: {"description": "No such evidence, no access, or the stored file is missing."},
    },
)
def download_evidence(
    actor: CurrentUser,
    evidence_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    evidence, storage = evidence_service.resolve_download(db, evidence_id, actor)
    return StreamingResponse(
        storage.iter_chunks(evidence.storage_key),
        media_type=evidence.file_type,
        headers={
            "Content-Disposition": _content_disposition(evidence.file_name),
            # Stops browsers and proxies from re-interpreting the bytes as something
            # else. With `attachment` above, the pair means "save, never render".
            "X-Content-Type-Options": "nosniff",
            "Content-Length": str(evidence.file_size),
        },
    )


@router.put(
    "/evidence/{evidence_id}",
    response_model=EvidenceRead,
    summary="Update evidence metadata",
    description=(
        "Only `category` and `description` are writable. The file, its hash, its "
        "uploader and its project are immutable - sending any of them is a 422."
    ),
    responses={
        403: {"description": "Not your upload (engineers may only edit their own)."},
        404: {"description": "No such evidence, or no access to its project."},
    },
)
def update_evidence(
    payload: EvidenceUpdate,
    actor: EngineerUser,
    evidence_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> EvidenceRead:
    evidence = evidence_service.update_evidence(db, evidence_id, payload, actor)
    return evidence_to_read(evidence)


@router.delete(
    "/evidence/{evidence_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Delete evidence",
    description=(
        "Admin only. The database record is removed first, then the stored bytes; a "
        "storage failure is logged rather than failing a delete that already succeeded."
    ),
    responses={404: {"description": "No such evidence."}},
)
def delete_evidence(
    admin: AdminUser,
    evidence_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> Response:
    evidence_service.delete_evidence(db, evidence_id, admin)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
