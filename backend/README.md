# Backend (FastAPI)

## Folder responsibilities

| Path | Responsibility | Built in |
|------|----------------|----------|
| `app/main.py` | Create the FastAPI app, mount routers, register error handlers | **Phase 2** |
| `app/api/probes.py` | Unversioned `GET /` and `GET /health` for infrastructure | **Phase 2** |
| `app/api/v1/system.py` | First versioned router (`/api/v1/info`, `/api/v1/health`) | **Phase 2** |
| `app/api/v1/router.py` | v1 aggregator - the only API object `main.py` includes | **Phase 2** |
| `app/api/responses.py` | Error responses declared on routers, so docs cannot lie | **Phase 2** |
| `app/schemas/common.py` | Response contracts shared by every module | **Phase 2** |
| `app/services/health.py` | Collects health facts and derives the verdict | **Phase 2** |
| `app/core/errors.py` | `AppError` hierarchy + 4 exception handlers, one envelope | **Phase 2** |
| `app/core/middleware.py` | Request id, duration, one structured log line per request | **Phase 2** |
| `app/core/config.py` | All settings from environment variables | **Phase 1** |
| `app/core/logging.py` | Console + rotating file logging | **Phase 1** |
| `app/core/security.py` | Password hashing, JWT creation/validation | Phase 4 |
| `app/core/deps.py` | Shared dependencies: current user, role guard, DB session | Phase 4 |
| `app/db/session.py` | Engine, session factory, `get_db` dependency | **Phase 3** |
| `app/db/base.py` | Declarative base + constraint naming convention | **Phase 3** |
| `app/db/types.py` | `UTCDateTime` - timezone-correct datetimes on SQLite | **Phase 3** |
| `app/db/init_db.py` | Startup table creation (`AUTO_CREATE_TABLES`) | **Phase 3** |
| `app/models/` | SQLAlchemy tables (`MigrationProject`, `User`) | **Phase 3**-9 |
| `app/schemas/` | Pydantic request/response contracts | Phase 3+ |
| `app/api/v1/projects.py` | Project CRUD endpoints | **Phase 3** |
| `app/services/projects.py` | Project rules, transactions, conflict handling | **Phase 3** |
| `migrations/` | Alembic environment + revisions | **Phase 3** |
| `alembic.ini` | Alembic config (URL intentionally empty) | **Phase 3** |
| `pyproject.toml` | Ruff config (ignores FastAPI's B008 idiom) | **Phase 3** |
| `app/verification/` | Checks, drift, risks, readiness | Phase 7-10 |
| `app/reports/` | CSV and PDF builders | Phase 12 |
| `app/storage/` | Evidence file storage and validation | Phase 6 |
| `tests/` | Pytest + HTTPX suite | Phase 13 |
| `check_setup.py` | Environment self-check | **Phase 1** |

## Commands

```powershell
# from backend/
.\.venv\Scripts\Activate.ps1      # activate
python check_setup.py             # verify environment
python -m pytest -q               # run tests (Phase 13)
ruff check .                      # lint
```

## Configuration

All settings are declared in `app/core/config.py` and read from the project-root
`.env`. Never read `os.environ` directly elsewhere in the codebase; import
`settings` instead, so every setting has one declared type and one default.
