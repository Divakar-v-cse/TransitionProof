"""User management - ADMIN only.

WHY THESE EXIST IN PHASE 4
--------------------------
The RBAC brief gives ADMIN "manage users". Without these two endpoints an admin
could not promote an engineer or disable a departed contractor, and the roles would
be a one-way door (everyone stays VIEWER forever).

WHY THERE IS NO DELETE
----------------------
Deleting a user breaks audit history: evidence uploads, verification runs and reports
must keep pointing at a real person. Deactivation (`is_active=false`) removes access
while preserving history - the same reason financial systems never hard-delete.

KANNADA: ಬಳಕೆದಾರರನ್ನು ಅಳಿಸುವುದಿಲ್ಲ - ನಿಷ್ಕ್ರಿಯ (inactive) ಮಾಡುತ್ತೇವೆ. ಏಕೆಂದರೆ
audit ಇತಿಹಾಸದಲ್ಲಿ ಅವರ ಹೆಸರು ಉಳಿಯಬೇಕು.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.api.responses import PROTECTED_RESPONSES
from app.core.deps import AdminUser
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import UserList, UserRead, UserUpdate
from app.services import users as user_service

router = APIRouter(prefix="/users", tags=["users"], responses=PROTECTED_RESPONSES)


@router.get(
    "",
    response_model=UserList,
    summary="List users (admin only)",
    description="Newest first. Search matches username or email, case-insensitively.",
)
def list_users(
    admin: AdminUser,
    db: Annotated[Session, Depends(get_db)],
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    search: str | None = Query(default=None, max_length=120),
) -> UserList:
    items, total = user_service.list_users(
        db, limit=limit, offset=offset, search=search
    )
    return UserList(
        items=[UserRead.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.patch(
    "/{user_id}",
    response_model=UserRead,
    summary="Change a user's role or active state (admin only)",
    description=(
        "Partial update. Guards: an admin cannot demote or deactivate themselves, and "
        "the last remaining admin cannot be demoted - both would lock everyone out."
    ),
    responses={404: {"description": "No user with that id."}},
)
def update_user(
    payload: UserUpdate,
    admin: AdminUser,
    db: Annotated[Session, Depends(get_db)],
    user_id: int = Path(ge=1),
) -> User:
    return user_service.update_user(db, user_id, payload, admin)
