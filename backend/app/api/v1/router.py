"""API v1 aggregator.

`main.py` includes exactly one object from the API layer: this router. Everything
version 1 exposes is assembled here, so the API surface is obvious at a glance and
`main.py` never changes when a resource is added.

Route order below is the order they appear in Swagger: system, auth, users, projects,
evidence.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import (
    advanced,
    auth,
    configurations,
    demo,
    evidence,
    migration,
    projects,
    readiness,
    reports,
    risks,
    system,
    users,
    verifications,
)

api_router = APIRouter()

api_router.include_router(system.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(projects.router)
api_router.include_router(evidence.router)
api_router.include_router(verifications.router)
api_router.include_router(configurations.router)
api_router.include_router(risks.router)
api_router.include_router(readiness.router)
api_router.include_router(reports.router)
api_router.include_router(migration.router)
api_router.include_router(advanced.router)
api_router.include_router(demo.router)
