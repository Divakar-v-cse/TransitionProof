"""Project endpoints: CRUD, status lifecycle, and access management.

WHAT THIS LAYER MAY AND MAY NOT DO
----------------------------------
It parses input (FastAPI does that from the schemas), asks the service, and returns a
schema. It contains no queries and no business rules. That is why the same functions
can be reused by a background worker in Phase 7 without an HTTP request existing.

ROLE GATES vs PROJECT GATES
---------------------------
Two different checks, both required:

  * `EngineerUser` / `AdminUser` - a *global role* gate. Decided by the dependency
    before the handler runs, so a viewer never reaches the body.
  * `get_project_for_view` / `get_project_for_edit` - a *per-project* gate. Only the
    service knows who owns what.

Global role alone would let any engineer edit any project; the per-project gate alone
would let a viewer edit a project they own. The pair is the actual permission.

KANNADA: ಎರಡು ಬಗೆಯ ಪರಿಶೀಲನೆ ಬೇಕು - "ನಿನ್ನ role ಏನು?" (global) ಮತ್ತು "ಈ project
ನಿನ್ನದೇ ಅಥವಾ ನಿನಗೆ ಕೊಟ್ಟದ್ದೇ?" (per-project). ಒಂದೇ ಸಾಕಾಗುವುದಿಲ್ಲ.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Path, Query, Response, status
from sqlalchemy.orm import Session

from app.api.responses import PROTECTED_RESPONSES
from app.core.deps import AdminUser, CurrentUser, EngineerUser
from app.core.enums import ProjectStatus
from app.db.session import get_db
from app.schemas.project import (
    ProjectCreate,
    ProjectList,
    ProjectMemberCreate,
    ProjectMemberList,
    ProjectMemberRead,
    ProjectRead,
    ProjectUpdate,
    project_to_read,
)
from app.services import projects as project_service

router = APIRouter(prefix="/projects", tags=["projects"], responses=PROTECTED_RESPONSES)


@router.post(
    "",
    response_model=ProjectRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a migration project",
    description=(
        "The authenticated caller becomes the project owner. `owner_id` is not an "
        "input: ownership is recorded from the token, never from the request body. "
        "A new project may only start as `draft` or `in_progress`."
    ),
    responses={409: {"model": ProjectRead, "description": "A project with that name already exists."}},
)
def create_project(
    payload: ProjectCreate,
    actor: EngineerUser,
    db: Session = Depends(get_db),
) -> ProjectRead:
    """Create one project.

    FastAPI parses and validates the body into `ProjectCreate` *before* this
    function runs, so inside we can trust the data. Invalid input never reaches
    the database.
    """
    project = project_service.create_project(db, payload, actor)
    return project_to_read(project)


@router.get(
    "",
    response_model=ProjectList,
    summary="List migration projects",
    description=(
        "Newest first. Non-admin callers only see projects they own or were assigned. "
        "`total` is the count for the current filter and ignores paging, so a UI can "
        "render 'showing 20 of 137'."
    ),
)
def list_projects(
    actor: CurrentUser,
    limit: int = Query(default=50, ge=1, le=200, description="Page size."),
    offset: int = Query(default=0, ge=0, description="Rows to skip."),
    project_status: ProjectStatus | None = Query(
        default=None, alias="status", description="Filter by lifecycle status."
    ),
    search: str | None = Query(
        default=None, max_length=120, description="Case-insensitive name search."
    ),
    owner_id: int | None = Query(default=None, ge=1, description="Filter by project owner."),
    mine: bool = Query(
        default=False, description="Only projects this caller owns. Wins over `owner_id`."
    ),
    db: Session = Depends(get_db),
) -> ProjectList:
    """Return one page of visible projects plus the filtered total."""
    items, total = project_service.list_projects(
        db,
        actor=actor,
        limit=limit,
        offset=offset,
        status=project_status,
        search=search,
        owner_id=owner_id,
        mine=mine,
    )
    return ProjectList(
        items=[project_to_read(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{project_id}",
    response_model=ProjectRead,
    summary="Get one migration project",
    description=(
        "404 when the project does not exist **or** when the caller has no access to "
        "it - the two cases are deliberately indistinguishable."
    ),
    responses={404: {"description": "No such project, or no access to it."}},
)
def get_project(
    actor: CurrentUser,
    project_id: int = Path(ge=1, description="Project primary key."),
    db: Session = Depends(get_db),
) -> ProjectRead:
    """Return one project the caller may see."""
    project = project_service.get_project_for_view(db, project_id, actor)
    return project_to_read(project)


@router.put(
    "/{project_id}",
    response_model=ProjectRead,
    summary="Update a migration project",
    description=(
        "Partial update: send only the fields you want to change. Fields you omit "
        "keep their current value; sending `\"description\": null` clears it. "
        "Status changes must follow the lifecycle (409 otherwise), and only an "
        "administrator may set `completed` or transfer `owner_id`."
    ),
    responses={
        404: {"description": "No such project, or no access to it."},
        409: {"description": "Name conflict or an illegal status transition."},
    },
)
def update_project(
    payload: ProjectUpdate,
    actor: EngineerUser,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> ProjectRead:
    """Apply the supplied fields and return the stored result."""
    project = project_service.update_project(db, project_id, payload, actor)
    return project_to_read(project)


@router.delete(
    "/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Delete a migration project",
    description=(
        "Admin only. Access grants on the project are deleted with it; there is no "
        "soft-delete yet, so a deleted project cannot be restored from the API."
    ),
    responses={404: {"description": "No project with that id."}},
)
def delete_project(
    admin: AdminUser,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> Response:
    """Delete one project. 204 means "done, and there is nothing to return"."""
    project_service.delete_project(db, project_id, admin)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Access management
# ---------------------------------------------------------------------------
@router.get(
    "/{project_id}/members",
    response_model=ProjectMemberList,
    summary="List who has access to a project",
    description="Visible to anyone who can see the project.",
)
def list_members(
    actor: CurrentUser,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> ProjectMemberList:
    members = project_service.list_members(db, project_id, actor)
    items = [
        ProjectMemberRead(
            user_id=member.user_id,
            username=member.user.username,
            email=member.user.email,
            role=member.user.role,
            added_at=member.created_at,
        )
        for member in members
    ]
    return ProjectMemberList(items=items, total=len(items))


@router.post(
    "/{project_id}/members",
    response_model=ProjectMemberRead,
    status_code=status.HTTP_201_CREATED,
    summary="Grant a user access to a project",
    description=(
        "Admin only. Membership grants read access, and edit access too when the "
        "user's global role allows writing. The owner is implicit and cannot be "
        "added again (409)."
    ),
    responses={
        404: {"description": "No such project, or no such user."},
        409: {"description": "The user already has access, or already owns it."},
    },
)
def add_member(
    payload: ProjectMemberCreate,
    admin: AdminUser,
    project_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> ProjectMemberRead:
    member = project_service.add_member(db, project_id, payload.user_id, admin)
    return ProjectMemberRead(
        user_id=member.user_id,
        username=member.user.username,
        email=member.user.email,
        role=member.user.role,
        added_at=member.created_at,
    )


@router.delete(
    "/{project_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Revoke a user's access to a project",
    description=(
        "Admin only. The owner cannot be removed here - ownership is transferred "
        "with `PUT /projects/{id}` instead, so a project can never be left ownerless."
    ),
    responses={404: {"description": "No such project, or the user has no grant."}},
)
def remove_member(
    admin: AdminUser,
    project_id: int = Path(ge=1),
    user_id: int = Path(ge=1),
    db: Session = Depends(get_db),
) -> Response:
    project_service.remove_member(db, project_id, user_id, admin)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
