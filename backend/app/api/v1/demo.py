"""Demonstration data endpoint (admin only).

    POST /demo/seed - (re)create the five SIMULATED migration scenarios

The scenarios are the same fictional datasets that `scripts/seed_migration_demo.py`
produces. Only projects named "[SIMULATED] ..." are replaced; real projects are never
touched. Restricted to the admin role because it writes many rows on behalf of the
whole instance.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.responses import PROTECTED_RESPONSES
from app.core.deps import AdminUser
from app.db.session import get_db
from app.services import demo_seed

router = APIRouter(tags=["demo"], responses=PROTECTED_RESPONSES)


@router.post(
    "/demo/seed",
    status_code=status.HTTP_201_CREATED,
    summary="Load the SIMULATED demonstration scenarios",
    description=(
        "Creates (or refreshes) five clearly labelled SIMULATED migration projects owned by the "
        "calling administrator. All data is fictional. Existing projects whose names do not "
        "start with '[SIMULATED]' are never modified."
    ),
    responses={403: {"description": "Admin role required."}},
)
def seed_demo_data(actor: AdminUser, db: Session = Depends(get_db)) -> dict:
    return demo_seed.seed_demo_scenarios(db, actor)
