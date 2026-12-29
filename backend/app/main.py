r"""FastAPI application entry point.

HOW TO RUN
----------
    cd backend
    .\.venv\Scripts\Activate.ps1
    uvicorn app.main:app --reload

WHY A `create_app()` FACTORY
----------------------------
Tests must build a *fresh* application per test suite, with its own middleware and
handlers, instead of sharing whatever global state a previous import created. The
factory gives us that, while `app = create_app()` at module level keeps
`uvicorn app.main:app` working.

WHAT HAPPENS AT STARTUP
-----------------------
1. `configure_logging()` - logging exists before any request is served.
2. `settings.ensure_directories()` - the evidence folder exists before Phase 6
   needs it.

Both run inside `lifespan`, not at import time: importing a module should not have
side effects.

KANNADA: ಇದು backend ನ ಮುಖ್ಯ ಬಾಗಿಲು. `uvicorn` ಈ ಫೈಲ್‌ನ `app` ಎಂಬ
ಆಬ್ಜೆಕ್ಟ್ ಅನ್ನು ಹುಡುಕಿ ಸರ್ವರ್ ಶುರು ಮಾಡುತ್ತದೆ. `create_app()` ಎಂಬುದು
"ಹೊಸ app ಕಟ್ಟುವ ಫ್ಯಾಕ್ಟರಿ" - testing ಗೆ ಇದು ಉಪಯುಕ್ತ.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.probes import router as probes_router
from app.api.v1.router import api_router
from app.core.config import settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging, get_logger
from app.core.middleware import RequestContextMiddleware
from app.db.init_db import init_db
from app.db.session import dispose_engine
from app.services.storage import describe_storage
from app.services.users import enforce_token_lifetime_limit

logger = get_logger(__name__)

DESCRIPTION = """
Evidence-based infrastructure migration verification and readiness platform.

Answers one question with proof instead of opinion: **is this migration actually ready?**
Every verdict points back to a stored file, and every action leaves an audit row.

**Implemented** - accounts with JWT authentication and role-based access control, projects,
evidence upload with validation and hashing, the verification engine, configuration drift
detection, risk assessment, remediation plans, weighted readiness scoring, an append-only
audit trail, and image/CSV/JSON reports with checksums.

**Roles** - `admin` (everything, incl. user management), `engineer` (create and update
projects, upload evidence, run verifications), `viewer` (read-only). Enforced by the API,
not by the UI: the interface hides what it cannot do, the server refuses it regardless.

**Rules this API keeps**
- Missing evidence produces `BLOCKED`, never `PASSED`. Nothing compared means nothing proven.
- Unreadable evidence produces `NEEDS_REVIEW`, not a failure verdict.
- A readiness gate can only lower a verdict; a failed critical check cannot score its way
  back to `READY`, and the level is capped at `CONDITIONALLY_READY` while any gate is open.
- A project you cannot see returns `404`, not `403` - existence is not leaked.
- Reports are immutable: the stored bytes and their SHA-256 are what a download returns.
- Every error uses the same `{"error": {...}}` envelope.

The long-form explanation, with Kannada, is in `docs/` (`TRANSITIONPROOF-COMPLETE-GUIDE.md`).
"""

TAGS_METADATA = [
    {
        "name": "service",
        "description": "Unversioned probes used by load balancers and monitoring.",
    },
    {
        "name": "system",
        "description": "Versioned API metadata and health details.",
    },
    {
        "name": "auth",
        "description": "Registration, login, logout (token revocation) and the current user.",
    },
    {
        "name": "users",
        "description": "Admin-only user administration: roles and account state.",
    },
    {
        "name": "projects",
        "description": "Create and manage infrastructure migration projects.",
    },
    {
        "name": "evidence",
        "description": (
            "Upload, inspect, download and manage the proof files attached to a project. "
            "Files are validated, hashed and stored under generated names."
        ),
    },
    {
        "name": "verifications",
        "description": (
            "Verification cases: register a rule against a project, execute it against the "
            "stored evidence, read the append-only event history, and record a manual "
            "override (which requires written justification)."
        ),
    },
    {
        "name": "configurations",
        "description": (
            "Expected and actual configuration snapshots, versioned per name and side, and "
            "drift detection between a chosen pair."
        ),
    },
    {
        "name": "risks",
        "description": (
            "Risk assessment derived from open findings, remediation plans, and drift "
            "resolution - the places where a finding stops being a finding."
        ),
    },
    {
        "name": "readiness",
        "description": (
            "Weighted readiness scoring with the gates that can lower a verdict, plus the "
            "stored assessment history."
        ),
    },
    {
        "name": "audit and reports",
        "description": (
            "The append-only audit trail for a project, and immutable PDF/CSV/JSON reports "
            "whose SHA-256 is returned with every download."
        ),
    },
]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Startup and shutdown hooks. Runs once per process."""
    configure_logging()
    settings.ensure_directories()
    logger.info(
        "startup service=%s version=%s environment=%s debug=%s log_level=%s log_format=%s "
        "storage_backend=%s",
        settings.app_name,
        settings.app_version,
        settings.environment,
        settings.debug,
        settings.log_level,
        settings.log_format,
        settings.storage_backend,
    )
    # Which backend is live, in one line, without any credential in it. "Where does the
    # evidence actually go?" is the first question in every incident call.
    logger.info("storage_configured %s", describe_storage())
    try:
        # Development convenience: create missing tables so the app starts on a
        # clean machine. Production sets AUTO_CREATE_TABLES=false and runs
        # `alembic upgrade head` instead.
        init_db()
        enforce_token_lifetime_limit()
        if settings.uses_placeholder_secret:
            logger.warning(
                "SECRET_KEY is the development placeholder - acceptable locally, "
                "fatal in production (startup is rejected there)."
            )
        yield
    finally:
        # Closing the pool on shutdown releases connections cleanly, which matters
        # under Docker and in tests that start/stop the app repeatedly.
        dispose_engine()
        logger.info("shutdown service=%s", settings.app_name)


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=DESCRIPTION,
        openapi_tags=TAGS_METADATA,
        lifespan=lifespan,
        # Swagger UI at /docs, ReDoc at /redoc, raw schema at /openapi.json.
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )

    # 1. Error handling first, so anything raised later is already covered.
    register_exception_handlers(app)

    # 2. Request id + one log line per request.
    app.add_middleware(RequestContextMiddleware)

    # 2b. CORS for a separately hosted frontend (Vercel, preview builds, any origin in
    # CORS_ORIGINS). Without this the browser blocks cross-origin calls at the preflight
    # OPTIONS request even though curl works - the classic "works locally with the Vite
    # proxy, fails in production" deployment blocker. Credentials are not allowed: the
    # API authenticates with a Bearer header, never a cookie.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Accept"],
        expose_headers=["X-Request-ID"],
        max_age=600,
    )

    # 3. Unversioned infrastructure probes: GET / and GET /health
    app.include_router(probes_router)

    # 4. Versioned business API: /api/v1/...
    app.include_router(api_router, prefix=settings.api_v1_prefix)

    return app


app = create_app()
