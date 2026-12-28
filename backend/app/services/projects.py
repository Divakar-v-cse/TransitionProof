"""Project service: business rules for migration projects, ownership and status.

WHY A SERVICE LAYER (and not queries inside the router)
-----------------------------------------------------
Four reasons, all of which show up in the tests:

1. The router stays a translator: validate -> call -> return a schema.
2. Business rules live in one place: "a project that does not exist is a 404" is
   written once, not in three endpoints.
3. It is testable without HTTP: the tests can call `create_project(db, payload, actor)`
   directly.
4. Phase 6-10 will need the same functions from a background job (verification
   runs). A router cannot be imported by a worker; a service can.

THE FOUR PERMISSION QUESTIONS, ANSWERED IN ONE PLACE
----------------------------------------------------
  can_view  - admin, or owner, or assigned member
  can_edit  - can_view AND global role is admin/engineer
  can_delete- admin only (no "unless explicitly permitted" exception yet)
  can_change_owner / can_complete - admin only

Every endpoint asks these functions; none of them re-implements the rules inline.

WHY AN INVISIBLE PROJECT IS A 404 AND NOT A 403
-----------------------------------------------
403 would confirm "this project exists, you just may not see it", which leaks the
existence and rough numbering of other teams' migrations. 404 is a lie the client
cannot distinguish from the truth, which is the point. A project you *can* see but
may not edit still returns 403 - there the existence is already known.

TRANSACTION DISCIPLINE
----------------------
Each function that writes does exactly one commit and commits nothing else. On
failure we `rollback()` before raising - leaving a session in a failed state poisons
every later query in the same request.

KANNADA: Business ನಿಯಮಗಳು ಇಲ್ಲಿ. Router ಕೇವಲ "ಕೇಳಿ, ಕೊಡು". ಒಂದು ಕೆಲಸಕ್ಕೆ ಒಂದೇ
commit; ತಪ್ಪಾದರೆ rollback ಮಾಡಿ ನಂತರ error ಎಸೆಯುತ್ತೇವೆ. ಮತ್ತು ನೋಡಲು ಅನುಮತಿ ಇಲ್ಲದ
project ಗೆ 404 ಕೊಡುತ್ತೇವೆ (403 ಅಲ್ಲ) - ಏಕೆಂದರೆ 403 ಎಂದರೆ "ಅದು ಇದೆ, ಆದರೆ ನಿನಗೆ
ತೋರಿಸುವುದಿಲ್ಲ" ಎಂದು ಹೇಳಿದಂತೆ.
"""

from __future__ import annotations

from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.enums import ProjectStatus, UserRole, allowed_transitions, is_transition_allowed
from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.core.logging import bind_log_context, get_logger
from app.models.evidence import Evidence
from app.models.project import MigrationProject
from app.models.project_member import ProjectMember
from app.models.user import User
from app.schemas.project import ProjectCreate, ProjectUpdate
from app.services import audit as audit_service
from app.services.storage import StorageError, get_storage

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Permission helpers
# ---------------------------------------------------------------------------
def is_member(db: Session, project_id: int, user_id: int) -> bool:
    """True when this user has an explicit access grant on this project."""
    stmt = (
        select(ProjectMember.id)
        .where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == user_id,
        )
        .limit(1)
    )
    return db.scalar(stmt) is not None


def can_view(db: Session, project: MigrationProject, actor: User) -> bool:
    if actor.role is UserRole.ADMIN:
        return True
    if project.owner_id == actor.id:
        return True
    return is_member(db, project.id, actor.id)


def can_edit(db: Session, project: MigrationProject, actor: User) -> bool:
    """Editing needs a write-capable global role AND access to this project.

    A VIEWER who is assigned to a project can read it and still cannot edit it -
    the global role is a ceiling, membership is what opens the door.
    """
    if actor.role is UserRole.VIEWER:
        return False
    return can_view(db, project, actor)


def _visible_filter(actor: User):
    """SQL predicate limiting a list query to what this actor may see.

    Admin gets `None` (no clause at all). Everyone else sees their own projects plus
    the ones they were assigned. This runs in SQL, not in Python, so pagination and
    `total` stay correct - filtering a page after the fact would report "showing 3
    of 3" on a database that holds 300.
    """
    if actor.role is UserRole.ADMIN:
        return None
    assigned = select(ProjectMember.project_id).where(ProjectMember.user_id == actor.id)
    return or_(MigrationProject.owner_id == actor.id, MigrationProject.id.in_(assigned))


# ---------------------------------------------------------------------------
# Create / read
# ---------------------------------------------------------------------------
def create_project(db: Session, payload: ProjectCreate, actor: User) -> MigrationProject:
    """Insert one project owned by the authenticated caller.

    `actor.id` is the only source of ownership. The request body cannot set it, so
    "the audit trail names the wrong person" is not a possible bug.
    """
    project = MigrationProject(**payload.model_dump(), owner_id=actor.id)
    db.add(project)

    try:
        db.commit()
    except IntegrityError as exc:
        # The unique index on project_name fired. The database message contains
        # SQL and table names, so it is logged and replaced with a clean message.
        db.rollback()
        logger.info("project_create_conflict name=%s", payload.project_name)
        raise ConflictError(
            f"A project named '{payload.project_name}' already exists."
        ) from exc

    db.refresh(project)  # load server-side values (ids, timestamps) back into memory
    bind_log_context(project_id=project.id)
    audit_service.record(
        db,
        action="project.created",
        actor=actor,
        project_id=project.id,
        entity_type="project", entity_id=project.id,
        description=f"Project '{project.project_name}' created.",
        commit=True,
    )
    logger.info(
        "project_created id=%s name=%s owner_id=%s", project.id, project.project_name, actor.id
    )
    return project


def get_project(db: Session, project_id: int) -> MigrationProject:
    """Fetch one project or raise 404. Permission checks are separate on purpose."""
    project = db.get(MigrationProject, project_id)
    if project is None:
        raise NotFoundError(f"Project {project_id} does not exist.")
    return project


def get_project_for_view(db: Session, project_id: int, actor: User) -> MigrationProject:
    """Fetch a project the actor is allowed to see, or pretend it does not exist."""
    # Every endpoint that works inside a project - evidence, verifications, drift,
    # risks, readiness, reports - reaches the project through this function, so this
    # one line puts the project id on all of their log lines.
    bind_log_context(project_id=project_id)
    project = get_project(db, project_id)
    if not can_view(db, project, actor):
        logger.info(
            "project_access_denied id=%s user_id=%s reason=not_visible", project_id, actor.id
        )
        raise NotFoundError(f"Project {project_id} does not exist.")
    return project


def get_project_for_edit(db: Session, project_id: int, actor: User) -> MigrationProject:
    """Fetch a project the actor may modify, or raise 404/403."""
    project = get_project_for_view(db, project_id, actor)
    if not can_edit(db, project, actor):
        logger.info(
            "project_access_denied id=%s user_id=%s reason=read_only", project_id, actor.id
        )
        raise ForbiddenError(
            "You can view this project but not modify it.", code="read_only_project"
        )
    return project


def list_projects(
    db: Session,
    *,
    actor: User,
    limit: int = 50,
    offset: int = 0,
    status: ProjectStatus | None = None,
    search: str | None = None,
    owner_id: int | None = None,
    mine: bool = False,
) -> tuple[list[MigrationProject], int]:
    """Return one page of visible projects plus the total count for that filter.

    Two queries, not one: the page is LIMITed, the count must not be. Deriving the
    count from the page length would report 50 for any project set larger than 50.
    """
    filters = []
    visibility = _visible_filter(actor)
    if visibility is not None:
        filters.append(visibility)
    if status is not None:
        filters.append(MigrationProject.status == status)
    if search:
        # ilike is case-insensitive on SQLite and on PostgreSQL.
        filters.append(MigrationProject.project_name.ilike(f"%{search.strip()}%"))
    if mine:
        filters.append(MigrationProject.owner_id == actor.id)
    elif owner_id is not None:
        filters.append(MigrationProject.owner_id == owner_id)

    page_stmt = (
        select(MigrationProject)
        .where(*filters)
        .order_by(MigrationProject.created_at.desc(), MigrationProject.id.desc())
        .limit(limit)
        .offset(offset)
    )
    count_stmt = select(func.count()).select_from(MigrationProject).where(*filters)

    items = list(db.scalars(page_stmt).unique().all())
    total = db.scalar(count_stmt) or 0
    return items, total


# ---------------------------------------------------------------------------
# Update
# ---------------------------------------------------------------------------
def _validate_status_change(project: MigrationProject, target: ProjectStatus, actor: User) -> None:
    """Reject a move the state machine does not allow (409), and admin-only moves (403)."""
    if target is project.status:
        return  # idempotent no-op: sending the same status twice is not an error

    if not is_transition_allowed(project.status, target):
        allowed = allowed_transitions(project.status)
        allowed_text = ", ".join(s.value for s in allowed) if allowed else "none (terminal status)"
        raise ConflictError(
            f"Cannot move a project from '{project.status.value}' to '{target.value}'. "
            f"Allowed next statuses: {allowed_text}.",
            code="invalid_status_transition",
        )

    # Sign-off, not a status edit: only an admin may declare a migration complete.
    # The verification engine in Phase 7 will add evidence gates on top of this.
    if target is ProjectStatus.COMPLETED and actor.role is not UserRole.ADMIN:
        raise ForbiddenError(
            "Only an administrator can mark a project as completed.",
            code="completion_requires_admin",
        )


def _validate_new_owner(db: Session, new_owner_id: int, actor: User) -> None:
    """Only an admin transfers ownership, and only to a real, active user."""
    if actor.role is not UserRole.ADMIN:
        raise ForbiddenError(
            "Only an administrator can transfer project ownership.",
            code="owner_change_forbidden",
        )
    new_owner = db.get(User, new_owner_id)
    if new_owner is None:
        raise NotFoundError(f"User {new_owner_id} does not exist.")
    if not new_owner.is_active:
        raise ConflictError(
            "Ownership cannot be transferred to a disabled account.", code="owner_inactive"
        )


def update_project(
    db: Session, project_id: int, payload: ProjectUpdate, actor: User
) -> MigrationProject:
    """Apply only the fields the client actually sent, after checking each rule."""
    project = get_project_for_edit(db, project_id, actor)

    # exclude_unset=True: "field not in the request" is not the same as "field is
    # None". Without this, a PUT that changes only `status` would blank the
    # description.
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        return project

    if changes.get("status") is not None:
        _validate_status_change(project, changes["status"], actor)
        if changes["status"] is project.status:
            changes.pop("status")  # nothing to write, but the rest may still apply

    new_owner_id: int | None = None
    if "owner_id" in changes:
        if changes["owner_id"] == project.owner_id:
            changes.pop("owner_id")
        else:
            new_owner_id = changes["owner_id"]
            _validate_new_owner(db, new_owner_id, actor)
            logger.info(
                "project_owner_changed id=%s from=%s to=%s by=%s",
                project_id,
                project.owner_id,
                new_owner_id,
                actor.id,
            )

    if not changes:
        return project

    for field, value in changes.items():
        setattr(project, field, value)

    if new_owner_id is not None:
        # A promoted member would otherwise be BOTH owner and member: two answers to
        # "why can this person edit?", which is the exact duplication `add_member`
        # refuses to create. The grant is now redundant, so it is removed in the same
        # transaction - the transfer and the cleanup either both happen or neither.
        db.execute(
            delete(ProjectMember).where(
                ProjectMember.project_id == project_id,
                ProjectMember.user_id == new_owner_id,
            )
        )

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        logger.info("project_update_conflict id=%s", project_id)
        raise ConflictError("Another project already uses that name.") from exc

    db.refresh(project)
    audit_service.record(
        db,
        action="project.updated",
        actor=actor,
        project_id=project.id,
        entity_type="project", entity_id=project.id,
        description=f"Project '{project.project_name}' updated.",
        payload={"fields": sorted(changes)},
        commit=True,
    )
    logger.info("project_updated id=%s fields=%s by=%s", project.id, sorted(changes), actor.id)
    return project


# ---------------------------------------------------------------------------
# Delete
# ---------------------------------------------------------------------------
def delete_project(db: Session, project_id: int, actor: User) -> None:
    """Delete one project and its access grants.

    Missing project is a 404, not a silent success. Only an admin may delete: an
    engineer deleting a project would destroy the evidence history of a migration
    somebody else is accountable for.
    """
    if actor.role is not UserRole.ADMIN:
        raise ForbiddenError("Deleting a project requires the admin role.", code="delete_requires_admin")

    project = get_project(db, project_id)
    name = project.project_name

    # Phase 6: a project owns files on disk that no database cascade can reach. Collect
    # the keys BEFORE the delete, remove them AFTER the commit succeeds - the same
    # ordering rationale as deleting a single evidence record: an unreachable file is
    # invisible, a row pointing at a deleted file is a broken promise.
    storage_keys = list(
        db.scalars(select(Evidence.storage_key).where(Evidence.project_id == project_id))
    )

    # `cascade="all, delete-orphan"` on the relationships issues the DELETEs for
    # project_members and evidence before the parent row, which the foreign keys require.
    db.delete(project)
    db.commit()

    if storage_keys:
        storage = get_storage()
        for key in storage_keys:
            try:
                storage.delete(key)
            except StorageError:
                logger.error("project_evidence_orphaned project_id=%s key=%s", project_id, key)

    logger.info(
        "project_deleted id=%s name=%s evidence_files=%s by=%s",
        project_id,
        name,
        len(storage_keys),
        actor.id,
    )


# ---------------------------------------------------------------------------
# Access management (project_members)
# ---------------------------------------------------------------------------
def list_members(db: Session, project_id: int, actor: User) -> list[ProjectMember]:
    """Anyone who can see the project can see who else is on it."""
    get_project_for_view(db, project_id, actor)
    stmt = (
        select(ProjectMember)
        .where(ProjectMember.project_id == project_id)
        .order_by(ProjectMember.created_at, ProjectMember.id)
    )
    return list(db.scalars(stmt).unique().all())


def add_member(db: Session, project_id: int, user_id: int, actor: User) -> ProjectMember:
    """Grant one user access to one project (admin only)."""
    if actor.role is not UserRole.ADMIN:
        raise ForbiddenError(
            "Managing project access requires the admin role.", code="manage_access_forbidden"
        )

    project = get_project(db, project_id)
    user = db.get(User, user_id)
    if user is None:
        raise NotFoundError(f"User {user_id} does not exist.")

    # The owner already has full access; a second grant would be a duplicate answer
    # to "why can this person edit?", which is how permission bugs start.
    if user.id == project.owner_id:
        raise ConflictError(
            "That user already owns this project.", code="already_owner"
        )
    if is_member(db, project_id, user.id):
        raise ConflictError("That user already has access.", code="already_member")

    member = ProjectMember(project_id=project_id, user_id=user.id, added_by_id=actor.id)
    db.add(member)
    try:
        db.commit()
    except IntegrityError as exc:
        # Two concurrent grants: the unique pair is the real guarantee.
        db.rollback()
        raise ConflictError("That user already has access.", code="already_member") from exc

    db.refresh(member)
    logger.info(
        "project_member_added project_id=%s user_id=%s by=%s", project_id, user.id, actor.id
    )
    return member


def remove_member(db: Session, project_id: int, user_id: int, actor: User) -> None:
    """Revoke one grant. Missing grant is a 404, not a silent success."""
    if actor.role is not UserRole.ADMIN:
        raise ForbiddenError(
            "Managing project access requires the admin role.", code="manage_access_forbidden"
        )

    get_project(db, project_id)
    member = db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id, ProjectMember.user_id == user_id
        )
    )
    if member is None:
        raise NotFoundError(f"User {user_id} does not have access to project {project_id}.")

    db.delete(member)
    db.commit()
    logger.info(
        "project_member_removed project_id=%s user_id=%s by=%s", project_id, user_id, actor.id
    )
