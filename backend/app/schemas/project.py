"""Request and response schemas for migration projects and project access.

WHY SEPARATE SCHEMAS PER OPERATION
---------------------------------
One model cannot serve every case honestly:

  * `ProjectCreate`  - every field the client must send. `status` may only be an
                       initial state, and `owner_id` is absent on purpose.
  * `ProjectUpdate`  - every field optional, so a PUT can change one field. Using
                       `exclude_unset=True` later means "not sent" and "sent as null"
                       stay distinguishable.
  * `ProjectRead`    - what the API returns: adds `id`, `owner_id`, timestamps and
                       `allowed_transitions`.

If we returned the ORM object directly, we would leak whatever columns exist today -
including, in Phase 4, `password_hash` on a user endpoint. A response schema is a
whitelist, not a formality.

`extra="forbid"` on the input schemas turns a typo (`"projectname"`) into a 422
instead of a silently ignored field that leaves the real column empty.

KANNADA: ಒಳಬರುವ ಡೇಟಾ ಮತ್ತು ಹೊರಹೋಗುವ ಡೇಟಾಗೆ ಬೇರೆ ಬೇರೆ schema. ಹೀಗೆ ಮಾಡಿದರೆ
client ಕಳುಹಿಸಬಾರದ fields (ಉದಾ: id) ತಪ್ಪಾಗಿ ಸೇರುವುದಿಲ್ಲ, ಮತ್ತು ಒಳಗಿನ ಕಾಲಮ್‌ಗಳು
ಹೊರಗೆ ಸೋರುವುದಿಲ್ಲ.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.core.enums import (
    INITIAL_PROJECT_STATUSES,
    ProjectStatus,
    UserRole,
    allowed_transitions,
)

# Reusable constrained string types. `strip_whitespace` matters more than it looks:
# without it, "  Payments cutover" and "Payments cutover" both pass validation and
# then collide - or fail to collide - on the unique index.
ProjectName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
EnvironmentName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
ShortLabel = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
ApplicationName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)
]


class ProjectBase(BaseModel):
    """Fields shared by create and read."""

    project_name: ProjectName = Field(examples=["E-Commerce Infrastructure Migration"])
    description: str | None = Field(
        default=None,
        max_length=2000,
        examples=["Move the checkout stack from the Chennai data centre to AWS ap-south-1."],
    )
    source_environment: EnvironmentName = Field(examples=["On-Premises Linux Server"])
    target_environment: EnvironmentName = Field(examples=["AWS EC2"])
    cloud_provider: ShortLabel = Field(default="aws", examples=["aws"])
    application_name: ApplicationName | None = Field(
        default=None, examples=["shop.example.com"]
    )
    database_type: ShortLabel = Field(examples=["MySQL"])
    migration_date: date | None = Field(default=None, examples=["2026-03-14"])


class ProjectCreate(ProjectBase):
    """Body of POST /api/v1/projects.

    `owner_id` is deliberately NOT a field. Ownership comes from the authenticated
    caller (`current_user.id`), never from the request body - otherwise an engineer
    could create a project owned by somebody else, and the audit trail would name
    the wrong person. `extra="forbid"` turns an attempt to send it into a 422.
    """

    model_config = ConfigDict(extra="forbid")

    status: ProjectStatus = ProjectStatus.DRAFT

    @field_validator("status")
    @classmethod
    def _only_initial_status(cls, value: ProjectStatus) -> ProjectStatus:
        """A new project cannot be born 'completed'.

        Starting further along the lifecycle would be a claim about work nobody has
        done yet. The first real status change is a PUT through the transition
        rules, which is what the audit log records.
        """
        if value not in INITIAL_PROJECT_STATUSES:
            allowed = ", ".join(sorted(s.value for s in INITIAL_PROJECT_STATUSES))
            raise ValueError(
                f"A new project may only start as: {allowed}. "
                "Advance the status with PUT /api/v1/projects/{id}."
            )
        return value


class ProjectUpdate(BaseModel):
    """Body of PUT /api/v1/projects/{id} - every field optional (partial update).

    `exclude_unset=True` in the service is what makes "leave it alone" different
    from "set it to null".
    """

    model_config = ConfigDict(extra="forbid")

    project_name: ProjectName | None = None
    description: str | None = Field(default=None, max_length=2000)
    source_environment: EnvironmentName | None = None
    target_environment: EnvironmentName | None = None
    cloud_provider: ShortLabel | None = None
    application_name: ApplicationName | None = None
    database_type: ShortLabel | None = None
    migration_date: date | None = None
    status: ProjectStatus | None = None

    # Admin-only field. Declared here (not in ProjectCreate) because ownership is
    # *transferred*, never set at creation. The service enforces who may send it.
    owner_id: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _owner_cannot_be_cleared(self) -> Self:
        """`owner_id: null` would violate NOT NULL and orphan the project.

        Pydantic cannot express "optional to send, forbidden to null" in a type, so
        it is checked against `model_fields_set` - which is exactly what the
        `exclude_unset` machinery uses.
        """
        if "owner_id" in self.model_fields_set and self.owner_id is None:
            raise ValueError("owner_id cannot be cleared; transfer ownership to another user")
        return self


class ProjectRead(ProjectBase):
    """Response body for a single project."""

    # from_attributes lets Pydantic read a SQLAlchemy object by attribute name.
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: ProjectStatus
    owner_id: int
    owner_username: str | None = Field(
        default=None, description="Convenience for the UI; always equals owner_id's username."
    )
    allowed_transitions: list[ProjectStatus] = Field(
        default_factory=list,
        description="Statuses this project may move to next. Empty when terminal.",
    )
    created_at: datetime
    updated_at: datetime


class ProjectList(BaseModel):
    """Response body for GET /api/v1/projects.

    An object, not a bare array: it has room for `total` and paging metadata, and
    it can gain fields later without breaking every client.
    """

    items: list[ProjectRead]
    total: int = Field(ge=0, description="Projects matching the filter, ignoring paging.")
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


# ---------------------------------------------------------------------------
# Project access (membership)
# ---------------------------------------------------------------------------
class ProjectMemberCreate(BaseModel):
    """Body of POST /api/v1/projects/{id}/members."""

    model_config = ConfigDict(extra="forbid")

    user_id: int = Field(ge=1, examples=[3])


class ProjectMemberRead(BaseModel):
    """One access grant, with enough user detail for a UI list.

    No `password_hash`, no `password` - same whitelist rule as everywhere else.
    """

    user_id: int
    username: str
    email: EmailStr
    role: UserRole
    added_at: datetime


class ProjectMemberList(BaseModel):
    items: list[ProjectMemberRead]
    total: int = Field(ge=0)


def project_to_read(project, *, owner_username: str | None = None) -> ProjectRead:
    """Build the response model from an ORM row.

    `allowed_transitions` is derived, not stored: it is a function of the current
    status and the state machine, so storing it would create a second copy of the
    rules that could drift. Computing it on read means the UI can grey out impossible
    buttons without re-implementing the graph in TypeScript.
    """
    read = ProjectRead.model_validate(project)
    read.owner_username = owner_username or getattr(project.owner, "username", None)
    read.allowed_transitions = allowed_transitions(project.status)
    return read
