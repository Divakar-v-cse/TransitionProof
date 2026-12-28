# TransitionProof — Complete Project Guide

**Phases 1–6 · audit, code walkthrough, English + Kannada lessons, Windows commands, interview bank**

Repository: <https://github.com/Divakar-v-cse/TransitionProof>
Audit date: 2026-11-28 · Commit audited: `2677c0d`

> **Current state (28 December 2026).** §12 records the release state through Phase H: 444 backend
> tests, 81 frontend unit tests, 12 Playwright tests, Terraform and CI validation, the security
> audit and the remaining blockers. §13 adds the first GitHub Actions run (six jobs, all green),
> Docker verification status, deployment prerequisites, the rollback procedure and known
> limitations. §14 (Phase I) adds the optional GHCR publish job, `staging.tfvars.example`,
> the staging configuration review with cost estimates, and the manual publish/deploy
> runbook. Sections 1–9 are the historical Phase 1–6 audit and §10–§11 the December updates;
> where sections disagree, the later section is the measured record.

> Every fact in this guide was read from the repository or produced by a command that was
> actually executed. Where something does not exist, it says so. There is no invented code,
> no invented test result, and no invented percentage.

---

## 0. How to read this guide

| Part | What it answers |
|------|-----------------|
| 1 | What is this project, and what is its architecture? |
| 2 | Phase-by-phase audit: objective, features, backend, database, API, security, files, code, commands, errors, exercises |
| 3 | What is actually in the folder, today |
| 4 | Line-by-line explanation of the important files |
| 5 | 18 concepts, each in English → Kannada → real code → real-world example |
| 6 | One continuous Windows PowerShell runbook (clone → push) |
| 7 | 100 interview questions with answers |
| 8 | Testing evidence |
| 9 | What is not built (and is not pretended) |

### Status vocabulary used in the audit

| Status | Meaning |
|--------|---------|
| **COMPLETED AND VERIFIED** | Code exists **and** at least one executed test or command proves it works |
| **IMPLEMENTED BUT NOT TESTED** | Code exists, nothing proves it works |
| **PARTIALLY IMPLEMENTED** | Some of the promised behaviour exists, some does not |
| **NOT IMPLEMENTED** | No code |
| **BLOCKED** | Cannot proceed without something outside the code (credentials, approval, external service) |

A file existing is never enough for "completed".

### Verified environment

```
python 3.12.2 · fastapi 0.165.0 · sqlalchemy 2.1.9 · pydantic 2.14.4 · alembic 1.20.1
database: SQLite (dev) · PostgreSQL-ready via one setting
```

### Verified state at audit time

```
209 tests collected · 209 passed in 57.83s · 0 failed · 0 skipped
ruff check .          -> All checks passed!
alembic check         -> No new upgrade operations detected.
alembic current       -> dc4239208469 (head)
python check_setup.py -> No blocking problems. 0 warning(s). Environment is ready for Phase 2.
```

---

## 1. The project

**TransitionProof** answers one question: *"Is this migrated infrastructure ready for
production, and what evidence proves it?"*

A team creates a migration project (e.g. on-prem Linux → AWS EC2), uploads the artefacts the
migration produced, and later phases will run verification checks against those artefacts and
produce an audit-ready readiness assessment. The product's governing rule is evidence-first:
**missing evidence is `NOT_VERIFIED`, never `PASS`**, and a high score can never override a
failed critical check.

### Architecture

```
Browser (React + Vite + TS — NOT BUILT YET, Phase 11)
   |  HTTPS, JSON + multipart, /api/v1
   v
FastAPI  app/main.py
   |-- api/probes.py            GET / , GET /health
   |-- api/v1/router.py         /api/v1/*  (auth, users, projects, evidence, system)
   |      routers: thin controllers, role dependencies, no business logic
   |-- core/  config, logging, errors, middleware, security, deps, enums, time
   |-- services/  users, tokens, projects, evidence, file_validation, storage, health
   |      owns permissions, transactions, the upload pipeline
   |-- models/  user, migration_project, project_member, evidence, revoked_token
   v
SQLAlchemy 2.0  ->  SQLite file (dev)   |  PostgreSQL (one setting away)
   ^
   |  Alembic: 4 migrations, current head dc4239208469
   |
StorageBackend (protocol)  ->  LocalFileStorage  ->  backend/storage/evidence/<project_id>/<uuid><ext>
                               (S3 implementable without touching services)
```

Dependency direction is strictly inward: `router → service → model`. A router may import
schemas and services; it never reaches into ORM details for logic.

---

## 2. Phase-by-phase audit

Each phase uses the same 14 subsections, so you can jump to the one you need.

---

## Phase 1 — Architecture and environment setup

### 1. Objective
A repository that can be cloned and verified on a new machine: strict frontend/backend
separation, every setting from the environment, logging, a single database URL, and one command
that proves the environment is ready.

### 2. Architecture
```
transitionproof/
  backend/   FastAPI application + tests + migrations
  frontend/  reserved for Phase 11 (currently README only)
  infra/     reserved for Phase 15 (currently README only)
  scripts/   PowerShell helpers: check-env, setup-backend, run-backend
  docs/      architecture, decisions, phase guides
  .env.example   committed template
  .env           local, git-ignored
```

### 3. Features implemented — all **COMPLETED AND VERIFIED**

| # | Feature | Evidence |
|---|---------|----------|
| 1 | Folder structure with documented responsibilities | tree in §3, `README.md` |
| 2 | Settings from environment, validated at startup (Pydantic Settings) | `app/core/config.py`, `check_setup.py` output |
| 3 | `.env` ignored, `.env.example` committed, placeholder secret refused in production | `.gitignore`, `check_setup.py` (`SECRET_KEY is a real random value`), `config._reject_unsafe_production_secret` |
| 4 | Logging to console + rotating file | `app/core/logging.py`, `backend/logs/transitionproof.log` exists |
| 5 | Single database URL for dev/prod | `settings.database_url`, `db/session.py` |
| 6 | Documentation set | `README.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md` |
| 7 | One-command environment self-check | `python check_setup.py` → all `[PASS]`, 0 warnings |
| 8 | `.gitignore` that actually blocks secrets | `git check-ignore -v .env` → `.gitignore:6` |

### 4. Backend explanation
There is no endpoint yet in Phase 1 — the deliverable is **configuration discipline**.
`Settings(BaseSettings)` declares every value once with a safe development default, reads
`.env` from two locations (project root, then `backend/`), and fails loudly on a bad type.
`check_setup.py` is a standalone script that imports the same settings object the app uses, so it
cannot drift from reality.

### 5. Frontend explanation
`frontend/` contains only `README.md`. **NOT IMPLEMENTED** — no `package.json`, no Vite config,
no components. Nothing in this guide should be read as implying a UI exists.

### 6. Database explanation
Phase 1 only centralises the URL (`sqlite:///./transitionproof.db`). No table is created yet;
`AUTO_CREATE_TABLES=true` is a Phase 3 mechanism.

### 7. API explanation
None yet.

### 8. Authentication and security
- No secret is committed: `.env` is ignored and `.env.example` holds placeholders.
- Startup refuses a placeholder `SECRET_KEY` when `ENVIRONMENT=production` — the one
  configuration mistake that would silently destroy the whole security model.

### 9. Important files

| File | Purpose |
|------|---------|
| `backend/app/core/config.py` | every setting, typed, from the environment |
| `backend/app/core/logging.py` | console + rotating file handler |
| `backend/check_setup.py` | environment self-check |
| `.env.example` | the committed template |
| `.gitignore` | blocks secrets, databases, uploaded evidence, caches |

### 10. Code explanations
See §4.1 (`config.py`) and §4.13 (`logging.py`). Key idea: settings are read **once** and
injected, never re-read ad hoc, so a test can override one value with `monkeypatch`.

### 11. PowerShell commands

```powershell
cd transitionproof
powershell -ExecutionPolicy Bypass -File .\scripts\check-env.ps1
powershell -ExecutionPolicy Bypass -File .\scripts\setup-backend.ps1
cd backend
.\.venv\Scripts\python.exe check_setup.py
```

### 12. Expected output

```
[PASS] Python   3.12.2
[PASS] Node     ...
[PASS] .env file found
[PASS] APP_NAME=TransitionProof
[PASS] SECRET_KEY is a real random value
[PASS] Storage directory writable: ...\backend\storage
--------------------------------------------------------------------
No blocking problems. 0 warning(s). Environment is ready for Phase 2.
```

### 13. Common errors

| Symptom | Cause | Fix |
|---------|-------|-----|
| `[FAIL] .env file not found` | template never copied | `Copy-Item .env.example .env`, then edit |
| `SECRET_KEY is still the placeholder` | edited nothing | `python -c "import secrets; print(secrets.token_urlsafe(48))"` and paste it |
| `[FAIL] Database driver` | wrong `DATABASE_URL` scheme | keep `sqlite:///./transitionproof.db` until PostgreSQL |
| `Execution of scripts is disabled` | PowerShell policy | prefix `powershell -ExecutionPolicy Bypass -File ...`, never change the machine policy |

### 14. Exercises
1. Change `MAX_UPLOAD_SIZE_MB` to 1, re-run `check_setup.py`, and confirm the byte limit it
   prints changes. Change it back.
2. Run `git check-ignore -v .env .env.example` and explain why one line is printed and not two.
3. Break the config on purpose (`DEBUG=maybe`), start the app, and read the validation error.

---

## Phase 2 — FastAPI backend

### 1. Objective
A running API with health probes, a versioned router, and **one** error envelope that every
failure passes through.

### 2. Architecture
```
app/main.py            app factory, middleware, exception handlers, lifespan
app/api/probes.py      /            /health          (used by load balancers)
app/api/v1/router.py   /api/v1       includes auth, users, projects, evidence, system
app/core/errors.py     AppError family + handlers
app/core/middleware.py request id, timing, access log
app/schemas/common.py  ErrorBody, ErrorResponse
```

### 3. Features implemented — all **COMPLETED AND VERIFIED**

| # | Feature | Endpoint / file | Tests |
|---|---------|-----------------|-------|
| 1 | App factory + lifespan (engine dispose, directory creation) | `main.py` | `test_api_v1.py` |
| 2 | Service card | `GET /` | `test_probes.py` |
| 3 | Infrastructure probe, 503 when degraded | `GET /health` | `test_probes.py` |
| 4 | API metadata | `GET /api/v1/info` | `test_api_v1.py` |
| 5 | Health with details | `GET /api/v1/health` | `test_api_v1.py` |
| 6 | Unified error envelope `{error:{code,message,details,request_id,timestamp}}` | `core/errors.py` | `test_errors.py` (8) |
| 7 | Request-id middleware + access log | `core/middleware.py` | `test_errors.py` |
| 8 | OpenAPI metadata, tags, `/docs` | `main.py` | `test_docs.py` (4) |
| 9 | 404/405/422 mapped to the same envelope | handlers | `test_errors.py` |

### 4. Backend explanation
`main.py` builds the app, adds CORS and the request-id middleware, registers exception handlers,
and exposes two probe endpoints **outside** `/api/v1` — a load balancer must still find them
after an API version bump. `AppError` is the base of every deliberate failure: a service raises
`NotFoundError(...)` and the handler turns it into the envelope with the right status code.
Unhandled exceptions become a generic 500 with a `request_id`; the detail stays in the log.

### 5. Frontend explanation
**NOT IMPLEMENTED.** No client consumes these endpoints yet.

### 6. Database explanation
The probe touches the database (`SELECT 1`) so "healthy" means "can serve a request", not
"the process is alive".

### 7. API explanation

| Method | Path | Auth | Returns |
|--------|------|------|---------|
| GET | `/` | - | service card |
| GET | `/health` | - | 200 ok / 503 degraded, per-check detail |
| GET | `/api/v1/info` | - | name, version, environment, prefix |
| GET | `/api/v1/health` | - | health with `include_details` |

### 8. Authentication and security
Nothing is protected yet. What matters: the error envelope never leaks a stack trace, and the
`request_id` is echoed to the client so a support ticket maps to one log line.

### 9. Important files
`app/main.py`, `app/api/probes.py`, `app/core/errors.py`, `app/core/middleware.py`,
`app/schemas/common.py`, `app/services/health.py`.

### 10. Code explanations
See §4.2 (`main.py`), §4.3 (`errors.py`). The pattern to remember: **services raise typed
errors, one handler maps them to HTTP** — no `HTTPException` sprinkled through business code.

### 11. PowerShell commands

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\run-backend.ps1
# another terminal
Invoke-RestMethod http://127.0.0.1:8000/health | ConvertTo-Json -Depth 4
Invoke-RestMethod http://127.0.0.1:8000/api/v1/info | ConvertTo-Json
Invoke-RestMethod http://127.0.0.1:8000/api/v1/projects/999
```

### 12. Expected output

```
{"status":"ok","service":"TransitionProof","version":"0.1.0","environment":"development",
 "uptime_seconds":12.047,"checks":[{"name":"application","status":"ok",...},
 {"name":"storage","status":"ok","detail":"evidence directory is writable"}, ...]}
```

```json
{"error":{"code":"not_found","message":"Project 999 does not exist.",
 "details":null,"request_id":"...","timestamp":"..."}}
```

### 13. Common errors

| Symptom | Cause | Fix |
|---------|-------|-----|
| `[Errno 10048] address already in use` | old server still running | `Get-NetTCPConnection -LocalPort 8000` then stop that PID, or use `-Port 8001` |
| `503` on `/health` with `storage` degraded | storage directory missing | `mkdir backend\storage` (the app also creates it at startup) |
| Response not JSON, but HTML | you hit `/docs` or a redirect | use the exact path with `/api/v1` |
| `404 {"code":"not_found"}` vs plain 404 | an unhandled route | routes outside the app return Starlette's default; app routes always use the envelope |

### 14. Exercises
1. Call `/api/v1/health?include_details=false` and compare the body with `true`.
2. Force a 422 by posting `{}` to `/api/v1/auth/login` and identify `details[0].field`.
3. Explain why `/health` is outside `/api/v1`. (Answer: infrastructure, not product surface.)

---

## Phase 3 — Database and SQLAlchemy

### 1. Objective
Real tables, a connection discipline, and migrations from the first schema change onwards.

### 2. Architecture
```
app/db/base.py        DeclarativeBase + naming convention (pk_, fk_, uq_, ix_, ck_)
app/db/session.py     engine (one per process), SessionLocal, get_db dependency, PRAGMA
app/db/types.py       UTCDateTime - timezone-aware timestamps on SQLite and PostgreSQL
app/db/init_db.py     optional create_all for development only
app/models/user.py    users
app/models/project.py migration_projects
migrations/versions/  4 revisions, head dc4239208469
```

### 3. Features implemented — all **COMPLETED AND VERIFIED**

| # | Feature | Evidence |
|---|---------|----------|
| 1 | `users` table (id, username, email, password_hash, role, is_active, created_at) | `test_db.py` |
| 2 | `migration_projects` table (13 columns) | `test_db.py::test_project_table_has_the_documented_columns` |
| 3 | Engine/session/get_db, one session per request, always closed | `test_db.py::test_session_dependency_returns_its_connection` |
| 4 | Naming convention for constraints | `db/base.py`, migration file names |
| 5 | Timezone-aware datetime type | `test_db.py::test_defaults_are_applied` |
| 6 | Alembic configured, 4 migrations, real downgrades | `alembic history` |
| 7 | Project CRUD (create/list/get/update/delete) | `test_projects_api.py` (21) |
| 8 | Pagination + filters | `test_projects_api.py` |
| 9 | Unique project name enforced by the database | `test_db.py::test_project_name_is_unique` |
| 10 | `PRAGMA foreign_keys=ON` so SQLite behaves like PostgreSQL | `test_db.py::test_foreign_keys_are_enforced_on_sqlite` |
| 11 | No plaintext password column (structural test) | `test_db.py::test_users_table_never_has_a_plaintext_password_column` |
| 12 | Dev auto-create tables, production migration path documented | `settings.auto_create_tables` |

### 4. Backend explanation
The single most important file is `db/session.py`. It encodes three distinctions beginners
usually conflate: **engine** (connection pool, one per process), **session** (unit of work, one
per request), **connection** (a socket borrowed from the pool). `get_db` is a generator
dependency, so the `finally` block returns the session even when the endpoint raises.

### 5. Frontend explanation
**NOT IMPLEMENTED.** No project list page exists yet to consume `GET /api/v1/projects`.

### 6. Database explanation

```
users
  id, username (unique), email (unique), password_hash, role, is_active, created_at

migration_projects
  id, project_name (unique), description, source_environment, target_environment,
  cloud_provider (default 'aws'), application_name, database_type, migration_date,
  status (default 'draft'), owner_id -> users.id, created_at, updated_at
```

### 7. API explanation
`POST /api/v1/projects`, `GET /api/v1/projects`, `GET/PUT/DELETE /api/v1/projects/{id}` — the
pre-Phase-5 shape of these endpoints was extended, never replaced.

### 8. Authentication and security
Tables are created by migrations, not by hand; the unique index on project name is the real
guarantee (the service check is only a nicer message). Foreign keys are enforced in dev.

### 9. Important files
`db/session.py`, `db/base.py`, `db/types.py`, `models/user.py`, `models/project.py`,
`migrations/env.py`, `migrations/versions/754cf27ad3bb_*.py`.

### 10. Code explanations
See §4.4 (`db/session.py`), §4.5 (`models/project.py`), §4.6 (a migration).

### 11. PowerShell commands

```powershell
cd backend
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\alembic.exe current
.\.venv\Scripts\alembic.exe history
.\.venv\Scripts\alembic.exe check
.\.venv\Scripts\python.exe inspect_db.py
```

### 12. Expected output

```
dc4239208469 (head)
b7c41d9f2ae3 -> dc4239208469 (head), evidence table
094be2909f41 -> b7c41d9f2ae3, project ownership, application details and the new status vocabulary
754cf27ad3bb -> 094be2909f41, add users.is_active and revoked_tokens
<base> -> 754cf27ad3bb, initial schema: users and migration_projects
No new upgrade operations detected.
```

### 13. Common errors

| Symptom | Cause | Fix |
|---------|-------|-----|
| `no such table: users` | migrations never applied, `AUTO_CREATE_TABLES=false` | `alembic upgrade head` |
| `Target database is not up to date` | new migration not applied | same |
| `table already exists` | `create_all` ran before Alembic | never mix them in one database; use Alembic |
| `FOREIGN KEY constraint failed` on a valid insert | SQLite pragma missing on a custom engine | set it on the `Engine` class, as `session.py` does |
| `alembic check` reports a diff | model changed without a migration | `alembic revision --autogenerate -m "..."` then review |

### 14. Exercises
1. Run `alembic downgrade -1` then `alembic upgrade head` **on a copy** of the database and
   confirm the evidence table disappears and returns.
2. Insert two projects with the same name through SQLite directly and read the error — the
   database, not the API, is the guarantee.
3. Add an index in a new migration, run `alembic check`, then revert.

---

## Phase 4 — Authentication and user management

### 1. Objective
Passwords stored safely, stateless sessions, three roles, and permission checks that cannot be
bypassed from the client.

### 2. Architecture
```
app/core/security.py   Argon2id hash/verify/rehash, JWT create/decode
app/services/users.py  register, authenticate, list, update
app/services/tokens.py jti deny-list (revoked_tokens)
app/core/deps.py       CurrentUser, EngineerUser, AdminUser dependencies
app/api/v1/auth.py     /register /login /logout /me
app/api/v1/users.py    GET /users, PATCH /users/{id}   (admin)
```

### 3. Features implemented — all **COMPLETED AND VERIFIED**

| # | Feature | Endpoint / file | Tests |
|---|---------|-----------------|-------|
| 1 | Argon2id hashing + transparent rehash | `security.py` | `test_auth.py` (28) |
| 2 | Register (first user becomes ADMIN) | `POST /api/v1/auth/register` | `test_auth.py` |
| 3 | Login → JWT, identical failure for unknown email and wrong password | `POST /api/v1/auth/login` | `test_auth.py` |
| 4 | JWT with `sub role jti iat exp iss aud type`, algorithm allow-list | `security.py` | `test_auth.py` |
| 5 | Logout = `jti` deny-list, effective on the next request | `POST /api/v1/auth/logout` | `test_auth.py` |
| 6 | Current user | `GET /api/v1/auth/me` | `test_auth.py` |
| 7 | Admin user list with search/pagination | `GET /api/v1/users` | `test_users_admin.py` (12) |
| 8 | Admin role/active update with self-demote and last-admin guards | `PATCH /api/v1/users/{id}` | `test_users_admin.py` |
| 9 | Role dependencies, role re-read from the database | `core/deps.py` | `test_rbac.py` (14) |
| 10 | 401 vs 403 semantics, `WWW-Authenticate` on 401 | `errors.py` | `test_rbac.py`, `test_errors.py` |
| 11 | Disabled account refused with 403 | `authenticate_user` | `test_auth.py` |
| 12 | Password never logged, never in `repr`, never in a schema | `models/user.py::__repr__` | `test_db.py` |

### 4. Backend explanation
Registration hashes with Argon2id (memory-hard, salted); login verifies the hash and returns a
signed JWT. The token proves **identity only** — the role is re-read from the database on every
request, so a demotion takes effect immediately instead of when the token expires. Logout writes
the token's `jti` to `revoked_tokens`; every authenticated request checks that list.

### 5. Frontend explanation
**NOT IMPLEMENTED.** No login form, no token storage, no refresh flow.

### 6. Database explanation
`users` gains `is_active`; `revoked_tokens(id, jti unique, user_id, expires_at, revoked_at)` is a
deny-list, purgeable once `expires_at` passes.

### 7. API explanation

| Method | Path | Auth | Notes |
|--------|------|------|-------|
| POST | `/api/v1/auth/register` | - | 201; first account → ADMIN, later ones → VIEWER |
| POST | `/api/v1/auth/login` | - | 401 indistinguishable for unknown email / wrong password |
| POST | `/api/v1/auth/logout` | bearer | 204, revokes this token only |
| GET | `/api/v1/auth/me` | bearer | current user |
| GET | `/api/v1/users` | ADMIN | list/search/paginate |
| PATCH | `/api/v1/users/{id}` | ADMIN | role / `is_active` |

### 8. Authentication and security
- Plaintext never stored, never logged, never returned.
- Login failures are indistinguishable **and** comparable in time (a dummy hash is verified when
  the email does not exist).
- Token revocation is server-side, so "logout" means something.
- The last admin cannot be demoted, and nobody can demote themselves — both would lock the
  installation out.

### 9. Important files
`core/security.py`, `core/deps.py`, `services/users.py`, `services/tokens.py`,
`models/revoked_token.py`, `api/v1/auth.py`, `api/v1/users.py`, `schemas/auth.py`.

### 10. Code explanations
See §4.7 (`security.py`) and §4.8 (`deps.py`).

### 11. PowerShell commands

```powershell
$body = @{ username="priya.engineer"; email="priya@example.com"
           password="correct-horse-battery"; password_confirm="correct-horse-battery" } | ConvertTo-Json
Invoke-RestMethod http://127.0.0.1:8000/api/v1/auth/register -Method Post -Body $body -ContentType "application/json"

$token = (Invoke-RestMethod http://127.0.0.1:8000/api/v1/auth/login -Method Post `
  -Body (@{email="priya@example.com"; password="correct-horse-battery"} | ConvertTo-Json) `
  -ContentType "application/json").access_token

Invoke-RestMethod http://127.0.0.1:8000/api/v1/auth/me -Headers @{ Authorization = "Bearer $token" }
```

### 12. Expected output

```
{"id":2,"username":"priya.engineer","email":"priya@example.com","role":"viewer","is_active":true,...}
{"id":2,"username":"priya.engineer","email":"priya@example.com","role":"viewer","is_active":true,...}
```

A second registration is a `409`, not a duplicate row.

### 13. Common errors

| Symptom | Cause | Fix |
|---------|-------|-----|
| `401 invalid_credentials` on the right password | email must be lowercase; the login body field is `email`, not `username` | send `email` |
| `403 insufficient_role` | the account is genuinely VIEWER | an admin promotes it via PATCH |
| `401` right after logout | correct behaviour — the `jti` is revoked | log in again |
| `422` on register | password under 10 chars, or `password_confirm` mismatch, or extra field (schema forbids extras) | read `details[0].message` |
| `SECRET_KEY` changed and every token fails | tokens are signed with it | that is the point; re-login |

### 14. Exercises
1. Register, decode the JWT payload at jwt.io (never paste a real token), and find `jti`, `iss`, `aud`.
2. Log out, then call `/auth/me` with the same token; confirm 401 and locate the log line.
3. Promote a viewer to engineer and confirm the **same token** gains the role (proves the role is
   read from the database, not the token).

---

## Phase 5 — Migration project management and ownership

### 1. Objective
Projects that belong to someone, access that an admin grants, and a status lifecycle that cannot
be skipped.

### 2. Architecture
```
core/enums.py              ProjectStatus, PROJECT_STATUS_TRANSITIONS, allowed_transitions()
models/project.py          owner_id, application_name, migration_date
models/project_member.py   the access-grant join table
services/projects.py       can_view / can_edit / visibility filter / lifecycle validation
api/v1/projects.py         5 CRUD + 3 membership endpoints
migrations/.../b7c41d9f2ae3  data migration (statuses + owner backfill)
```

### 3. Features implemented — all **COMPLETED AND VERIFIED**

| # | Feature | Evidence |
|---|---------|----------|
| 1 | Owner FK (`RESTRICT`) + `owner_username` in responses | `test_project_ownership.py` (20) |
| 2 | `project_members` join table with unique pair | `test_db.py` |
| 3 | Five-state lifecycle with validated transitions | `test_project_status.py` (15) |
| 4 | `allowed_transitions` computed on read, never stored | `test_project_status.py` |
| 5 | `completed` is terminal and admin-only | `test_project_status.py` |
| 6 | Admin-only delete, admin-only ownership transfer | `test_project_ownership.py` |
| 7 | Visibility as a SQL predicate (pagination stays truthful) | `test_project_ownership.py` (`total` respects visibility) |
| 8 | Invisible → 404, visible-but-read-only → 403 | `test_project_ownership.py` |
| 9 | Member grant/revoke/list, duplicate and owner grants refused | `test_project_ownership.py` |
| 10 | Ownership transfer removes the redundant membership grant | `test_transfer_to_an_assigned_member_removes_the_redundant_grant` |
| 11 | Data migration: old statuses mapped, owner backfilled | `migrations/versions/b7c41d9f2ae3_*.py` |
| 12 | Existing rows preserved | live verification record; dev DB still holds 2 projects |

### 4. Backend explanation
Two independent questions decide every action: **what is your role** (a ceiling) and **is this
project yours** (the door). `can_view` and `can_edit` are the only implementation, and every
write endpoint applies the role dependency first, then the project gate.

### 5. Frontend explanation
**NOT IMPLEMENTED.** No project list, create form, details page, edit form, delete confirmation,
status indicator or role-based action visibility.

### 6. Database explanation

```
migration_projects.owner_id -> users.id  ON DELETE RESTRICT
project_members(id, project_id -> CASCADE, user_id -> CASCADE, added_by_id -> SET NULL,
                created_at, UNIQUE(project_id, user_id))
Indexes: (owner_id, status), status, project_name unique, member FKs
```

### 7. API explanation

| Method | Path | Auth |
|--------|------|------|
| POST | `/api/v1/projects` | ENGINEER (creator becomes owner) |
| GET | `/api/v1/projects` | any role (visible only; `status`, `search`, `owner_id`, `mine`) |
| GET | `/api/v1/projects/{id}` | visible |
| PUT | `/api/v1/projects/{id}` | ENGINEER owner/member; admin for owner change |
| DELETE | `/api/v1/projects/{id}` | ADMIN |
| GET/POST | `/api/v1/projects/{id}/members` | visible / ADMIN |
| DELETE | `/api/v1/projects/{id}/members/{user_id}` | ADMIN |

### 8. Authentication and security
Illegal transition → `409 invalid_status_transition` naming the allowed set; non-admin completion
→ `403 completion_requires_admin`; invisible project → `404`. A `403` is only used when the
caller can already see the thing.

### 9. Important files
`core/enums.py`, `models/project.py`, `models/project_member.py`, `services/projects.py`,
`api/v1/projects.py`, `schemas/project.py`, `migrations/versions/b7c41d9f2ae3_*.py`.

### 10. Code explanations
See §4.5 and §4.9 (`services/projects.py`).

### 11. PowerShell commands

```powershell
$h = @{ Authorization = "Bearer $token" }
$p = Invoke-RestMethod http://127.0.0.1:8000/api/v1/projects -Method Post -Headers $h `
  -ContentType "application/json" -Body (@{ project_name="Checkout cutover"
     source_environment="on-prem"; target_environment="aws"; database_type="postgresql" } | ConvertTo-Json)
$p.allowed_transitions
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/projects/$($p.id)" -Method Put -Headers $h `
  -ContentType "application/json" -Body (@{ status="completed" } | ConvertTo-Json)
```

### 12. Expected output

```
in_progress, blocked
{"error":{"code":"invalid_status_transition","message":"Cannot move a project from 'draft' to
 'completed'. Allowed next statuses: in_progress, blocked.",...}}
```

### 13. Common errors

| Symptom | Cause | Fix |
|---------|-------|-----|
| `409 invalid_status_transition` | skipped a step | move to `in_progress` first |
| `409 conflict` on create | `project_name` already exists (unique) | choose another name |
| `404` on your own project | you are not the owner and have no grant | an admin grants access |
| `403 owner_change_forbidden` | an engineer tried to transfer ownership | admin only |
| `403 completion_requires_admin` | engineer tried to sign off | admin completes |

### 14. Exercises
1. Walk a project through every legal path and print `allowed_transitions` at each step.
2. Create a project as an engineer, then log in as another engineer and prove the first one is
   invisible (404, and `total` is 0 for them).
3. Transfer ownership to an assigned member and confirm the member row disappears.

---

## Phase 6 — Evidence upload and storage

### 1. Objective
Store the proof files the migration produced, safely, with provenance, under the same permissions.

### 2. Architecture
```
services/file_validation.py  what may be stored (extension, MIME, signature, ZIP, JSON)
services/storage.py          where bytes live (StorageBackend protocol + LocalFileStorage)
services/evidence.py         permissions + the 7-step pipeline + two-store consistency
models/evidence.py           metadata row
api/v1/evidence.py           6 endpoints
```

### 3. Features implemented — all **COMPLETED AND VERIFIED**

| # | Feature | Evidence |
|---|---------|----------|
| 1 | `evidence` table, 12 fields, FKs CASCADE/RESTRICT | `test_db.py`, migration |
| 2 | `UNIQUE(project_id, checksum)` + `UNIQUE(storage_key)` | migration |
| 3 | 10 categories, closed enum | `core/enums.py` |
| 4 | Extension allow-list + blocked executables | `test_evidence.py` |
| 5 | Declared-MIME consistency, `octet-stream` treated as unspecified | 2 regression tests |
| 6 | Real signature bytes check | `test_content_signature_must_match_the_extension` |
| 7 | ZIP member/expansion validation | `test_zip_containing_an_executable_is_refused`, `test_valid_zip_is_accepted` |
| 8 | JSON must parse | `test_invalid_json_is_refused` |
| 9 | Storage abstraction, no `Path` in the contract | `services/storage.py` |
| 10 | SHA-256 during the write, size enforced during the copy, partial cleanup | `test_checksum_is_the_sha256_of_the_stored_bytes`, `test_storage_removes_a_partial_file_when_the_limit_is_hit` |
| 11 | Duplicate → 409 with `evidence_id`, second copy deleted | `test_duplicate_upload_returns_409_and_keeps_one_copy` |
| 12 | 6 endpoints with uploaded_by from the token | `test_evidence.py` (61) |
| 13 | `storage_key` never in a response | `test_response_never_exposes_the_storage_location` |
| 14 | Only `category`/`description` writable | `test_update_rejects_immutable_fields` |

### 4. Backend explanation
The hard part is that **two stores must agree**. The pipeline is ordered so nothing is written
until every cheap check passes, and every failure path deletes the file it just wrote. Delete
does the opposite order (row, then bytes) so the worst case is an invisible orphan rather than a
row pointing at nothing.

### 5. Frontend explanation
**NOT IMPLEMENTED.** No evidence dashboard, upload widget, details panel or delete confirmation.
`frontend/` holds only `README.md`; each planned screen's exact API call is listed in
`docs/PHASE-6-GUIDE.md` §10.

### 6. Database explanation

```
evidence
  id, project_id -> migration_projects.id ON DELETE CASCADE
  uploaded_by    -> users.id             ON DELETE RESTRICT
  file_name, storage_key UNIQUE, file_type, file_size (BigInteger),
  category (VARCHAR(40), server_default 'other'), description, checksum (64),
  created_at, updated_at
  UNIQUE (project_id, checksum), INDEX (project_id, created_at), + 4 single-column indexes
```

### 7. API explanation

| Method | Path | Auth |
|--------|------|------|
| POST | `/api/v1/projects/{id}/evidence` | ENGINEER with project edit rights, multipart |
| GET | `/api/v1/projects/{id}/evidence` | visible, `limit/offset/category` |
| GET | `/api/v1/evidence/{id}` | visible via project |
| GET | `/api/v1/evidence/{id}/download` | visible via project, streams bytes |
| PUT | `/api/v1/evidence/{id}` | admin, or the uploader |
| DELETE | `/api/v1/evidence/{id}` | ADMIN |

### 8. Authentication and security
Never trust the client's filename or MIME type; bytes decide. Files are never executed. Storage
paths never leave the server. Downloads are `attachment` + `nosniff`, with an RFC 5987 filename.
Guessing an id yields 404, not 403.

### 9. Important files
`services/file_validation.py`, `services/storage.py`, `services/evidence.py`,
`models/evidence.py`, `schemas/evidence.py`, `api/v1/evidence.py`,
`migrations/versions/dc4239208469_evidence_table.py`.

### 10. Code explanations
Full walkthrough exists in `docs/PHASE-6-GUIDE.md` §4; condensed in §4.10–§4.12 of this guide.

### 11. PowerShell commands

```powershell
Invoke-WebRequest "http://127.0.0.1:8000/api/v1/projects/$pid/evidence" -Method Post -Headers $h `
  -Form @{ file = Get-Item .\inventory.pdf; category = "source_infrastructure" } -SkipHttpErrorCheck |
  Select-Object StatusCode, Content
```

### 12. Expected output

```
201 {"id":1,...,"file_name":"inventory.pdf","file_type":"application/pdf","file_size":45,
     "checksum":"fe9a7d44...","uploaded_by":1,"uploaded_by_username":"admin.demo",...}
```

Refusals: `422 blocked_extension`, `422 signature_mismatch`, `422 mime_mismatch`,
`413 file_too_large`, `409 duplicate_evidence`.

### 13. Common errors

| Symptom | Cause | Fix |
|---------|-------|-----|
| every upload `422 mime_mismatch` | a client claiming a specific wrong type (`octet-stream` is accepted) | send the real type, or fix the validator |
| `413` though the file is small | the limit is bytes, not "lines" | check `MAX_UPLOAD_SIZE_MB` |
| `409 duplicate_evidence` for "different" files | identical bytes (e.g. two fixtures) | hash both files; the checksum is the identity |
| download is `404 storage_missing` | the file was removed outside the API | restore or delete the row |
| `-SkipHttpErrorCheck` missing | PowerShell throws and hides the body | always pass it when testing failures |

### 14. Exercises
1. Upload four files: `.txt`, `.txt` renamed to `.pdf`, a real PDF, the same PDF again. Record the
   `rule` for each.
2. Break two-store consistency deliberately (delete the stored file), then confirm `404
   storage_missing` and that `DELETE` still returns 204.
3. Read `storage.py::save` and explain why the limit is enforced inside the copy loop.

---
## 3. The actual folder structure

Produced from the repository (`git ls-files`, 97 tracked files). Caches, the virtual
environment, the database and uploaded evidence are intentionally absent — they are ignored.

```
transitionproof/
|-- .env.example                  template, committed
|-- .gitignore                     secrets, *.db, storage, caches, node_modules
|-- README.md
|-- backend/
|   |-- alembic.ini
|   |-- pyproject.toml             ruff config
|   |-- pytest.ini
|   |-- requirements.txt
|   |-- requirements-dev.txt
|   |-- check_setup.py             Phase 1 self-check
|   |-- inspect_db.py              read-only schema/printer (debugging aid)
|   |-- app/
|   |   |-- main.py                app factory, lifespan, middleware, handlers
|   |   |-- api/
|   |   |   |-- probes.py          GET / , GET /health
|   |   |   |-- responses.py       shared OpenAPI response maps
|   |   |   |-- v1/
|   |   |   |   |-- router.py      includes auth, users, projects, evidence, system
|   |   |   |   |-- auth.py        4 endpoints
|   |   |   |   |-- users.py       2 endpoints
|   |   |   |   |-- projects.py    8 endpoints
|   |   |   |   |-- evidence.py    6 endpoints
|   |   |   |   `-- system.py      info, health
|   |   |-- core/
|   |   |   |-- config.py          Settings (Pydantic Settings)
|   |   |   |-- deps.py            CurrentUser / EngineerUser / AdminUser
|   |   |   |-- enums.py           UserRole, ProjectStatus, transitions, EvidenceCategory
|   |   |   |-- errors.py          AppError family + handlers
|   |   |   |-- logging.py         console + rotating file
|   |   |   |-- middleware.py      request id, timing, access log
|   |   |   |-- security.py        Argon2id, JWT create/decode
|   |   |   `-- time.py            utcnow()
|   |   |-- db/
|   |   |   |-- base.py            DeclarativeBase + naming convention
|   |   |   |-- session.py         engine, SessionLocal, get_db, PRAGMA foreign_keys
|   |   |   |-- types.py           UTCDateTime
|   |   |   `-- init_db.py         dev-only create_all
|   |   |-- models/                user, project, project_member, evidence, revoked_token
|   |   |-- schemas/               auth, common, project, evidence
|   |   |-- services/              users, tokens, projects, evidence, file_validation,
|   |   |                          storage, health
|   |   |-- reports/               empty package (Phase 12)
|   |   |-- storage/               empty package marker (the bytes live in backend/storage/)
|   |   `-- verification/          empty package (Phase 7)
|   |-- migrations/
|   |   |-- env.py
|   |   |-- script.py.mako
|   |   `-- versions/
|   |       |-- 754cf27ad3bb_initial_schema_users_and_migration_.py
|   |       |-- 094be2909f41_add_users_is_active_and_revoked_tokens.py
|   |       |-- b7c41d9f2ae3_project_ownership_status_lifecycle.py
|   |       `-- dc4239208469_evidence_table.py        <- head
|   |-- storage/                   evidence bytes (git-ignored, never served)
|   `-- tests/                     12 modules, 209 tests
|-- docs/
|   |-- ARCHITECTURE.md  DECISIONS.md  ROADMAP.md
|   |-- PHASE-1-GUIDE.md ... PHASE-6-GUIDE.md
|   |-- PHASE-5-VERIFICATION.md  PHASE-6-VERIFICATION.md
|   |-- EXERCISES-1-3-WORKBOOK.md
|   `-- TRANSITIONPROOF-COMPLETE-GUIDE.md   <- this file
|-- frontend/README.md             placeholder only — NO React code exists
|-- infra/terraform/README.md      placeholder only — NO Terraform code exists
`-- scripts/                       check-env.ps1, setup-backend.ps1, run-backend.ps1
```

Two honest notes: `app/verification/`, `app/reports/` and `app/storage/` contain only
`__init__.py` (the first two are reserved for later phases; `app/storage/` documents the
storage rules and holds no code — the implementation is `app/services/storage.py`).

---

## 4. Line-by-line code explanations

Each file below was read from the repository at commit `2677c0d`. Quoted lines are verbatim.
"Connects to" explains the import graph, so you can see which layer depends on which.

### 4.1 `backend/app/core/config.py` — every setting, one place

**Purpose.** One typed object that owns every configuration value, loaded from the environment
and `.env`, validated at import time.

**Important imports.** `BaseSettings` / `SettingsConfigDict` (pydantic-settings) provide the
env-file loading and type coercion; `Path` resolves the backend directory so relative settings
never depend on the current working directory.

```python
BACKEND_DIR: Path = Path(__file__).resolve().parents[2]
PROJECT_ROOT: Path = BACKEND_DIR.parent
```
`__file__` is `.../backend/app/core/config.py`; `parents[0]` is `core`, `[1]` is `app`,
`[2]` is `backend`. Two stable roots, computed once, so `storage_dir` can be resolved even when
the process is started from the repository root instead of `backend/`.

```python
env_file=(PROJECT_ROOT / ".env", BACKEND_DIR / ".env")
```
Python reads the **first file that exists** for each key. The project-root `.env` is the normal
location; the backend-local one is an override for people who prefer it there. Neither is
committed.

```python
database_url: str = "sqlite:///./transitionproof.db"
auto_create_tables: bool = True
sql_echo: bool = False
```
The database is one string. Switching to PostgreSQL is this value plus a driver, not a code
change. `auto_create_tables` is a *development convenience*; production sets it false and relies
on Alembic, which is the only owner of schema in a real deployment.

```python
storage_dir: Path = Path("./storage")
max_upload_size_mb: int = 10
```
Phase 6 settings. They live here rather than in the storage module, so the same values are read
by the health probe, the validator and the uploader.

```python
@property
def absolute_storage_dir(self) -> Path:
    path = self.storage_dir
    return path if path.is_absolute() else (BACKEND_DIR / path).resolve()

@property
def upload_limit_bytes(self) -> int:
    return self.max_upload_size_mb * 1024 * 1024
```
Derived values as properties, not stored fields: one source of truth, no chance of the two
disagreeing, and tests can override `storage_dir` alone.

```python
@model_validator(mode="after")
def _reject_unsafe_production_secret(self) -> Settings:
    ...
```
Refuses to start in production with the placeholder key. This is the highest-value validation in
the file: with a known key, anyone who read the repository can forge a token for any role.

**Connects to.** Imported by `db/session.py`, `core/security.py`, `services/storage.py`,
`services/health.py`, `main.py`, and the test fixtures. Nothing imports *from* it except leaf
consumers — it is a dependency, never a dependent.

### 4.2 `backend/app/main.py` — the app factory

```python
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    settings.ensure_directories()
    ...
    init_db()
    enforce_token_lifetime_limit()
    if settings.uses_placeholder_secret:
        logger.warning(...)
    yield
    dispose_engine()
```
Startup runs once per process, not per request: logging, directories, optional table creation, a
sanity check on the configured token lifetime, and a warning (not a crash) about the dev key.
`yield` is the boundary between startup and shutdown; `dispose_engine()` releases pooled
connections so Docker restarts and repeated test app starts do not leak them.

```python
app = FastAPI(title=settings.app_name, version=settings.app_version,
              description=DESCRIPTION, openapi_tags=TAGS_METADATA, lifespan=lifespan,
              docs_url="/docs", redoc_url="/redoc", openapi_url="/openapi.json")
```
Metadata is configuration, so `/docs` is generated from the real schemas rather than maintained
by hand.

```python
register_exception_handlers(app)
app.add_middleware(RequestContextMiddleware)
app.include_router(probes_router)
app.include_router(api_router, prefix=settings.api_v1_prefix)
```
Order matters in two ways: handlers are registered **before** anything can raise, and probes are
mounted **without** the version prefix. A load balancer must find `/health` even after `/api/v1`
becomes `/api/v2`.

**Connects to.** Imports the routers, the error handlers, the middleware, `init_db`, and
`enforce_token_lifetime_limit` from `services/users.py`. It contains no business logic.

### 4.3 `backend/app/core/errors.py` — one envelope for every failure

```python
class AppError(Exception):
    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    code: str = "internal_error"
    message: str = "An unexpected error occurred."
```
A deliberate failure carries its own status code, machine code and message. Subclasses
(`NotFoundError` 404, `ConflictError` 409, `UnauthorizedError` 401, `ForbiddenError` 403,
`FileValidationError` 422, `PayloadTooLargeError` 413, `StorageUnavailableError` 503) are the
vocabulary a service is allowed to speak.

```python
raise UnauthorizedError("...", code="token_revoked")
```
`code` is overridable per call site, so the client can distinguish `token_expired` from
`token_revoked` without a second exception class per nuance.

```python
headers={"WWW-Authenticate": "Bearer"}
```
Only on 401. The header is part of the HTTP spec for 401 and tells a client which scheme to use;
omitting it makes some proxies treat the response as a generic error.

`register_exception_handlers(app)` maps four things onto the same body shape:
`AppError`, `RequestValidationError` (422 `validation_error` with a per-field `details` list),
`StarletteHTTPException` (404/405 etc.), and `SQLAlchemyError` (503), plus a final
unhandled-exception handler that returns a generic 500 **and logs the traceback**.

**Why it matters.** A client writes one error parser. And an internal detail — SQL, a path, a
stack — never reaches the response.

### 4.4 `backend/app/db/session.py` — engine, session, dependency

```python
@event.listens_for(Engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:
    if dbapi_connection.__class__.__module__.startswith("sqlite3"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
```
SQLite parses `FOREIGN KEY` but **ignores it per connection** unless this pragma runs. Registering
it on the `Engine` class (not one instance) means every engine in the process — including the
per-test engines — behaves like PostgreSQL. Without it, `owner_id = 99999` would be stored
happily in development and fail only in production.

```python
engine: Engine = create_engine(settings.database_url, echo=settings.sql_echo,
                               pool_pre_ping=True, connect_args=_connect_args())
```
`pool_pre_ping` costs one cheap round trip per checkout and rescues the app after a database
restart. `_connect_args()` returns `{"check_same_thread": False}` only for SQLite, because FastAPI
runs sync endpoints in a thread pool.

```python
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
```
`expire_on_commit=False` keeps loaded attributes usable after commit, so a response model can read
`project.id` and `created_at` without triggering another `SELECT` (or failing after close).

```python
def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
```
The generator dependency. FastAPI runs everything before `yield`, injects the session, then
resumes here after the response. The `finally` is the guarantee — proven by
`test_session_dependency_returns_its_connection`, which asserts the pool's checkout counter goes
1 → 0.

### 4.5 `backend/app/models/project.py` and `models/evidence.py` — the tables

`migration_projects` (13 columns, from `inspect_db.py`):

```
id, project_name (unique), description, source_environment, target_environment,
cloud_provider, database_type, status, created_at, updated_at,
application_name, migration_date, owner_id -> users.id (ON DELETE RESTRICT)
```

```python
owner_id: Mapped[int] = mapped_column(
    ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
)
owner: Mapped[User] = relationship(lazy="joined", foreign_keys=[owner_id])
```
`RESTRICT` because a project must always have an owner who can be named. `lazy="joined"` because
the list endpoint returns `owner_username`: without it, 50 projects would fire 50 extra
`SELECT`s (the N+1 problem).

```python
Index("ix_migration_projects_owner_id_status", "owner_id", "status")
```
One composite index for the query the UI actually makes: "my projects in this status".

`evidence` in full (verbatim from §4.10, summarised here):

```python
__table_args__ = (
    UniqueConstraint("project_id", "checksum", name="uq_evidence_project_id_checksum"),
    Index("ix_evidence_project_id_created_at", "project_id", "created_at"),
)
```
Two constraints, two jobs: the unique pair is the duplicate guarantee; the index serves "this
project's evidence, newest first".

```python
category: Mapped[EvidenceCategory] = mapped_column(
    EVIDENCE_CATEGORY_TYPE, nullable=False,
    default=EvidenceCategory.OTHER, server_default=EvidenceCategory.OTHER.value, index=True)
```
Three defaults because three layers can insert: the ORM (`default`), raw SQL
(`server_default`), and the validator (the enum itself). Without the server default, a manual
`INSERT` would violate NOT NULL.

### 4.6 A migration, read as a document

`backend/migrations/versions/dc4239208469_evidence_table.py` opens with its own risk assessment:

```
RISK ASSESSMENT (read this before applying)
This migration only CREATES a new table. It does not alter or drop an existing one, so
there is no row that can be lost and no backfill to get wrong.
```

```python
def upgrade() -> None:
    op.create_table('evidence', ... sa.ForeignKeyConstraint(..., ondelete='CASCADE'), ...)
    with op.batch_alter_table('evidence', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_evidence_category'), ['category'], unique=False)
```
`batch_alter_table` on a brand-new table looks redundant — it is there so every later `ALTER`
follows the one pattern SQLite requires (table rebuild), instead of a different style per
migration.

```python
def downgrade() -> None:
    ...drop indexes...
    op.drop_table('evidence')
```
A real downgrade, honest about its cost: dropping the table discards the metadata. The bytes on
disk are not removed by Alembic, so a downgrade after real uploads needs a manual cleanup — which
is why the docstring says so.
### 4.7 `backend/app/core/security.py` — passwords and tokens

**Purpose.** The only place that knows how a password is hashed and how a token is signed or
verified.

```python
_hasher = PasswordHasher()
```
One hasher per process. Library defaults are Argon2id, `t=3`, `m=64 MiB`, `p=4`, 16-byte salt,
32-byte output — memory-hard on purpose, so a GPU cannot test billions of guesses per second.

```python
def hash_password(plain_password: str) -> str:
    return _hasher.hash(plain_password)
```
The returned string is `$argon2id$v=19$m=65536,t=3,p=4$<salt>$<hash>` — algorithm, parameters and
salt are *inside* it, which is why `users` has no salt column.

```python
def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False
```
Constant-time comparison inside the library. A corrupted or unreadable hash returns `False`
rather than raising, so a data problem cannot become a 500 that reveals the account exists.

```python
@lru_cache(maxsize=1)
def _dummy_hash() -> str: ...

def simulate_verification(plain_password: str) -> None:
    try:
        _hasher.verify(_dummy_hash(), plain_password)
    except (...): pass
```
The timing equaliser. Unknown email ≈ 1 ms, wrong password ≈ 50 ms; an attacker measuring that
difference can enumerate accounts. Verifying against a dummy hash makes both paths cost the same.
`lru_cache` computes the dummy hash once, not on every login.

```python
"sub": str(subject), "role": role, "jti": uuid.uuid4().hex,
"iat": int(now.timestamp()), "exp": int(expires_at.timestamp()),
"iss": settings.jwt_issuer, "aud": settings.jwt_audience, "type": "access",
```
Every claim has a consumer: `sub` identifies the user, `jti` is the revocation handle, `exp` is
enforced on decode, `iss`/`aud` stop a token minted for another service from being accepted, and
`type` stops a future refresh token being used as an access token.

```python
payload = jwt.decode(token, settings.secret_key,
                     algorithms=[settings.jwt_algorithm],
                     audience=settings.jwt_audience, issuer=settings.jwt_issuer,
                     options={"require": ["exp", "iat", "sub", "jti", "aud", "iss"]})
```
`algorithms=[...]` is an **allow-list**. Passing `None`, or trusting the token's own `alg`
header, is the classic "alg: none" vulnerability: an attacker rewrites the header and skips the
signature. `require` refuses a token that simply omits `exp`.

```python
if payload.get("type") != "access":
    raise TokenError("Unexpected token type.")
```
A second lock on the same door — cheap, and it closes the "we add refresh tokens later" hole
before it opens.

### 4.8 `backend/app/core/deps.py` — who is calling, and may they

```python
bearer_scheme = HTTPBearer(scheme_name="BearerToken", auto_error=False, ...)
```
`auto_error=False` is the important flag: FastAPI's default is 403 for a missing header, but a
missing credential is **401**. With it off, our own `UnauthorizedError` decides.

```python
def get_current_user(claims=Depends(get_token_claims), db=Depends(get_db)) -> User:
    if is_revoked(db, claims.jti):
        raise UnauthorizedError(..., code="token_revoked")
    user = db.get(User, int(claims.subject))
    if user is None: raise UnauthorizedError(..., code="user_not_found")
    if not user.is_active: raise ForbiddenError(..., code="account_disabled")
    return user
```
Four checks, four different reasons, in increasing cost: revoked (`SELECT` on a small table), then
parse the subject, then load the user, then check the account state. The **role comes from
`user.role`, not from `claims.role`** — so demoting someone takes effect on their next request
instead of when their token expires (ADR-010).

```python
def require_roles(*allowed: UserRole):
    allowed_set = set(allowed)
    def guard(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_set:
            raise ForbiddenError(f"This action requires one of: "
                                 f"{', '.join(sorted(r.value for r in allowed_set))}.",
                                 code="insufficient_role")
        return current_user
    return guard

CurrentUser  = Annotated[User, Depends(get_current_user)]
AdminUser    = Annotated[User, Depends(require_roles(UserRole.ADMIN))]
EngineerUser = Annotated[User, Depends(require_roles(UserRole.ADMIN, UserRole.ENGINEER))]
```
A dependency factory: the permission is declared next to the endpoint it protects and shows up in
review. The error message lists the roles, so a client learns the rule, not the code.

**Connects to.** `services/tokens.is_revoked`, `core/security.decode_access_token`,
`db/session.get_db`, `models/user.User`. Every protected router imports the three aliases.

### 4.9 `backend/app/services/projects.py` — the permission core

**Purpose.** All project rules live here: who can see one, who can edit one, the visibility
filter, the lifecycle check, ownership transfer and deletion (including its files).

The two functions every other module depends on:

```python
project_service.get_project_for_view(db, project_id, actor)   # 404 if the caller cannot see it
project_service.can_edit(db, project, actor)                  # owner or assigned member?
project_service.can_view(db, project, actor)                  # owner, member, or admin?
```
`evidence.py` calls exactly these, which is the point: **Phase 6 did not invent a second
permission system**, it composed Phase 5's.

Behaviour verified by tests, in the order a request hits it:

1. **Visibility is a SQL predicate**, not a Python filter — `list_projects` builds a `WHERE`
   clause, so `total` counts only what the caller may see (`test_total_respects_visibility`).
2. **404 before 403**: an invisible project raises `NotFoundError` before any role nuance.
3. **`completed` is admin-only**: the transition is legal, but the actor is not
   (`403 completion_requires_admin`).
4. **Ownership transfer** deletes the promoted user's redundant `project_members` row in the same
   transaction — otherwise the owner would also be a member, two answers to one question.
5. **`delete_project`** collects the project's `storage_key`s *before* the cascade and removes the
   files *after* the commit, because `ON DELETE CASCADE` destroys the keys along with the rows.

### 4.10 `backend/app/services/evidence.py` — the pipeline

```python
project = _project_for_upload(db, project_id, actor)
```
Two gates in one call: `get_project_for_view` (404 if invisible) then `can_edit` (403
`read_only_project` if visible but read-only).

```python
if declared_size is not None and declared_size > settings.upload_limit_bytes:
    raise PayloadTooLargeError(..., details={"limit_bytes": ..., "received_bytes": declared_size})
```
Advisory only — the client could lie. The real enforcement is inside `storage.save()`, which
counts bytes while copying.

```python
safe_name = normalise_filename(filename)
spec = resolve_declared_type(safe_name, content_type)
head = stream.read(HEAD_BYTES)
stream.seek(0)
validate_signature(head, spec)
if spec.is_archive: validate_archive(stream)
if spec.extension == ".json": validate_json_document(stream)
```
Peek 512 bytes, rewind, then check. `seek(0)` matters: the storage layer needs the stream from
byte zero, and `validate_archive` / `validate_json_document` also rewind in a `finally`.

```python
stored = storage.save(stream, project_id=project.id,
                      extension=spec.extension, max_bytes=settings.upload_limit_bytes)
```
One call does four things: pick a UUID key, hash while writing, enforce the limit, delete the
partial file on any exception.

```python
existing_id = db.scalar(select(Evidence.id).where(
    Evidence.project_id == project.id, Evidence.checksum == stored.checksum))
if existing_id is not None:
    storage.delete(stored.key)
    raise ConflictError("This exact file has already been uploaded to this project.",
                        code="duplicate_evidence", details={"evidence_id": existing_id})
```
Duplicate detection *after* writing, because the checksum only exists once the bytes were
streamed. The consequence is explicit cleanup — the second copy is deleted before the error.

```python
try:
    db.commit()
except IntegrityError:
    db.rollback(); storage.delete(stored.key)
    raise ConflictError(..., code="duplicate_evidence")
except SQLAlchemyError:
    db.rollback(); storage.delete(stored.key)
    raise StorageUnavailableError("The evidence could not be recorded. Please try again.")
```
`IntegrityError` = the unique constraint fired (two uploads raced past the pre-check).
Any other database error = the row will never exist, so the file must go.

```python
def delete_evidence(db, evidence_id, actor) -> None:
    if actor.role is not UserRole.ADMIN:
        raise ForbiddenError("Deleting evidence requires the admin role.", code="delete_requires_admin")
    evidence = _evidence_or_404(db, evidence_id)
    storage_key = evidence.storage_key
    db.delete(evidence); db.commit()
    try: get_storage().delete(storage_key)
    except StorageError: logger.error("evidence_file_orphaned ...")
```
Row first, bytes second, and a storage failure is **logged, not raised** — the delete already
succeeded in the database, so a 500 would invite a retry of a completed request.

### 4.11 `backend/app/services/storage.py` — the interface and the local backend

```python
class StorageBackend(Protocol):
    def save(self, stream: BinaryIO, *, project_id: int, extension: str,
             max_bytes: int) -> StoredObject: ...
    def iter_chunks(self, key: str) -> Iterator[bytes]: ...
    def exists(self, key: str) -> bool: ...
    def delete(self, key: str) -> bool: ...
```
No `Path`, no filename, no directory: exactly what both a filesystem and S3 can implement.
`iter_chunks` yields **bytes**, which is why an S3 backend will not change a single caller.

```python
self.root = (root / "evidence").resolve()
```
Everything lives under one subdirectory, so the storage root can also hold other artefacts later
(reports, exports) without a second setting.

```python
pure = PurePosixPath(key)
if pure.is_absolute() or ".." in pure.parts:
    raise StorageFailureError("invalid storage key")
candidate = (self.root / key).resolve()
if not candidate.is_relative_to(self.root):
    raise StorageFailureError("storage key escapes the storage root")
```
Two checks. The first is a string-level refusal; the second catches what strings cannot — a
symlink that resolves outside the root.

```python
key = f"{project_id}/{uuid4().hex}{extension}"
with target.open("xb") as destination:
    while chunk := stream.read(CHUNK_SIZE):
        size += len(chunk)
        if size > max_bytes: raise StorageTooLargeError(...)
        digest.update(chunk)
        destination.write(chunk)
except BaseException:
    target.unlink(missing_ok=True); raise
```
`"xb"` fails on an existing key (a collision must be an error, never a silent overwrite).
`BaseException` also catches `KeyboardInterrupt` and the `GeneratorExit` a disconnecting client
causes — every path deletes the partial file. `fsync` afterwards makes the write durable before
the row claims the file exists.

```python
if size == 0:
    target.unlink(missing_ok=True)
    raise StorageFailureError("refusing to store an empty file")
```
An empty file would hash to `e3b0c442…` and make every duplicate check a false positive.

```python
def _prune(self, directory: Path) -> None:
    if directory == self.root: return
    try: directory.rmdir()
    except OSError: pass
```
`rmdir` refuses a non-empty directory — exactly the race-safe behaviour wanted: a concurrent
upload keeps the folder, and the failure is ignored on purpose.

### 4.12 `backend/app/services/file_validation.py` — the three checks

```python
UNSPECIFIED_CLAIM: Final[str] = "application/octet-stream"
def _claims(*values: str) -> frozenset[str]:
    return frozenset({*values, UNSPECIFIED_CLAIM})
```
`octet-stream` means "the client did not say". PowerShell and curl send it for every file; treating
it as a claim blocked all real uploads (see §2 Phase 6, error 1).

```python
BLOCKED_EXTENSIONS = frozenset({".exe", ".dll", ".msi", ".scr", ".com", ".bat", ".cmd",
                                ".ps1", ".vbs", ".js", ".jar", ".sh", ".bin", ".py",
                                ".rb", ".php", ".pl"})
BLOCKED_ARCHIVE_MEMBERS = BLOCKED_EXTENSIONS | {".html", ".htm", ".svg"}
```
Checked *before* the allow-list so the refusal can be specific ("executables are never
evidence"). The archive list adds the three types a browser would render — stored HTML is a
stored-XSS vector.

```python
name = raw.replace("\\", "/").split("/")[-1]
name = "".join(c for c in name if c.isprintable()).strip()
name = name.strip(".")
```
Traversal is neutralised **structurally**: everything before the last separator is discarded, so
`../../etc/passwd` becomes `passwd`, which then fails the extension check on its own merits.

```python
if spec.magic and not head.startswith(spec.magic):
    raise FileValidationError(..., details={"rule": "signature_mismatch"})
```
The check a client cannot lie about: `%PDF-`, `\x89PNG\r\n\x1a\n`, `\xff\xd8\xff`, and three ZIP
signatures. Text types instead assert "decodes as UTF-8, no NUL byte", trimming up to three
trailing bytes so a multi-byte character cut at the 512-byte boundary is not a rejection.

```python
total_uncompressed = sum(member.file_size for member in members)
if total_uncompressed > MAX_ARCHIVE_UNCOMPRESSED_BYTES:   # 200 MB
    raise ... {"rule": "archive_too_large"}
for member in members:
    if member_path.is_absolute() or ".." in member_path.parts: raise ... "archive_path_traversal"
    if member_path.suffix.lower() in BLOCKED_ARCHIVE_MEMBERS:  raise ... "archive_blocked_member"
```
The zip-bomb guard: 3 KB can declare 40 GB. A size limit on the upload cannot catch that; the
declared uncompressed total can.

### 4.13 `backend/app/api/v1/evidence.py` — thin controllers

```python
def _content_disposition(file_name: str) -> str:
    ascii_fallback = file_name.encode("ascii", "ignore").decode().replace('"', "") or "evidence"
    return f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{quote(file_name)}"
```
Three problems, two lines: `attachment` (save, never render), RFC 5987 `filename*` (UTF-8 names),
and quote-stripping (a filename containing `"` or a newline could inject a second header).

```python
def download_evidence(actor: CurrentUser, evidence_id: int = Path(ge=1), db=Depends(get_db)):
    evidence, storage = evidence_service.resolve_download(db, evidence_id, actor)
    return StreamingResponse(storage.iter_chunks(evidence.storage_key),
        media_type=evidence.file_type,
        headers={"Content-Disposition": _content_disposition(evidence.file_name),
                 "X-Content-Type-Options": "nosniff",
                 "Content-Length": str(evidence.file_size)})
```
`resolve_download` authorises **and** checks `exists()` before the response starts, because a
`StreamingResponse` sends its 200 headers before the first byte. Without it, a missing file would
be a 200 with a truncated body.

```python
def upload_evidence(actor: EngineerUser, file: UploadFile = File(...),
                    category: EvidenceCategory = Form(...), ...):
    evidence = evidence_service.create_evidence(db, ..., stream=file.file, ...)
```
`actor: EngineerUser` is not unused — the dependency runs before the body is read, so a viewer is
refused without consuming 10 MB. `file.file` passes the file object, not `await file.read()`.

### 4.14 `backend/tests/conftest.py` — isolation

```python
@pytest.fixture(autouse=True)
def isolated_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    storage_root = tmp_path / "storage"
    storage_root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "storage_dir", storage_root)
    return storage_root
```
`autouse` because the failure without it is silent: a test would write into the developer's real
`backend/storage/`. The `mkdir` is not cosmetic — omitting it made the health probe report
"storage degraded" and six unrelated tests fail with 503. A fixture that redirects a real
dependency must create what it points at.

Tests also get their own SQLite file per test (`tmp_path`), so a suite run can never touch
`transitionproof.db`. That is why the project can honestly say "never use the production database
for tests".
---

## 5. Concepts, in English and Kannada, with real code

Format for each: **English → Kannada → code from this repository → real-world example.**
Only technologies that actually exist in the repository are covered. React appears here **only**
as "planned, not present".

### 5.1 Python fundamentals used here

**English.** This project uses type hints (`Mapped[int]`), dataclasses (`StoredObject`), context
managers (`with`), generators (`yield`), f-strings, and exceptions with custom classes. A generator
is the reason a 10 MB download never sits in memory: it yields one 64 KiB chunk at a time.

**Kannada.** ಇಲ್ಲಿ type hints, dataclasses, `with` context manager, `yield` generator ಮತ್ತು ನಮ್ಮದೇ
exception classes ಬಳಸಿದ್ದೇವೆ. `yield` ಇದ್ದರಿಂದ ಫೈಲ್ ತುಂಡು ತುಂಡಾಗಿ ಹೋಗುತ್ತದೆ - ಪೂರ್ತಿ ಫೈಲ್
memory ಗೆ ಬರುವುದಿಲ್ಲ.

**Code** (`services/storage.py`):
```python
while chunk := stream.read(CHUNK_SIZE):
    yield chunk
```
The walrus operator assigns *and* tests in one line; the loop ends on the first empty read.

**Real world.** Streaming a video: the player starts after a few hundred kilobytes, not after the
whole file. Same idea, different payload.

### 5.2 FastAPI

**English.** A Python web framework where a function + type hints = an endpoint with validation,
serialisation and documentation. Dependencies (`Depends`) run before the function and can reject
the request.

**Kannada.** FastAPI ನಲ್ಲಿ function ಮತ್ತು type hints ಬರೆದರೆ ಸಾಕು - validation, JSON conversion,
`/docs` ಎಲ್ಲವೂ ತಾನೇ ಆಗುತ್ತದೆ. `Depends` ಮೂಲಕ auth ಮತ್ತು database session ಬರುತ್ತದೆ.

**Code** (`api/v1/evidence.py`):
```python
@router.get("/evidence/{evidence_id}", response_model=EvidenceRead)
def get_evidence(actor: CurrentUser, evidence_id: int = Path(ge=1), db: Session = Depends(get_db)):
```
`CurrentUser` is a dependency disguised as a parameter; `Path(ge=1)` rejects `0` and negatives
before the function runs.

**Real world.** A restaurant menu that refuses impossible orders (item 0, quantity -3) before the
kitchen ever sees them.

### 5.3 REST APIs

**English.** Resources are nouns in the URL, actions are HTTP methods, and status codes carry
meaning: 201 created, 204 deleted, 404 absent, 409 conflict, 413 too large, 422 unacceptable, 503
retry later.

**Kannada.** URL resource ಅನ್ನು ಸೂಚಿಸುತ್ತದೆ, method ಕ್ರಿಯೆಯನ್ನು. Status code ಒಪ್ಪಂದದ ಭಾಗ -
201 ಸೃಷ್ಟಿ, 204 ಅಳಿಸುವಿಕೆ, 409 ಘರ್ಷಣೆ, 413 ದೊಡ್ಡ ಫೈಲ್.

**Code** (`api/v1/evidence.py`):
```python
@router.post("/projects/{project_id}/evidence", status_code=status.HTTP_201_CREATED)
@router.delete("/evidence/{evidence_id}", status_code=status.HTTP_204_NO_CONTENT)
```
**Real world.** A library: the shelf is the URL, "borrow"/"return" are the methods, and the
receipt says what happened (`201`, `409 already borrowed`).

### 5.4 SQLAlchemy (the ORM)

**English.** Python classes map to tables; instances map to rows. You express queries in Python,
and it generates SQL for the configured dialect — the same code on SQLite and PostgreSQL.

**Kannada.** Python class = table, object = row. ನಾವು Python ನಲ್ಲಿ query ಬರೆಯುತ್ತೇವೆ, ಅದು SQL
ಆಗಿ ಬದಲಾಗುತ್ತದೆ. ಒಂದೇ code SQLite ಮತ್ತು PostgreSQL ಎರಡಕ್ಕೂ ಕೆಲಸ ಮಾಡುತ್ತದೆ.

**Code** (`services/evidence.py`):
```python
existing_id = db.scalar(select(Evidence.id).where(
    Evidence.project_id == project.id, Evidence.checksum == stored.checksum))
```
**Real world.** A translator between you and a foreign librarian: you ask in your language, the
book arrives, and you never learn the librarian's grammar.

### 5.5 The database actually used: SQLite (PostgreSQL-ready)

**English.** Development uses a single file, `backend/transitionproof.db` — zero installation, and
a fresh file per test. Production is one setting away: `DATABASE_URL=postgresql+psycopg://...`.
The code avoids dialect-specific SQL, and `PRAGMA foreign_keys=ON` makes SQLite enforce FKs like
PostgreSQL.

**Kannada.** ಅಭಿವೃದ್ಧಿಗೆ SQLite ಒಂದು ಫೈಲ್ - install ಬೇಕಿಲ್ಲ, test ಗೆ ಹೊಸ ಫೈಲ್. Production ಗೆ
`DATABASE_URL` ಒಂದೇ ಬದಲಾಯಿಸಿದರೆ ಸಾಕು. SQLite ನಲ್ಲಿ foreign key ಗೆ PRAGMA ಬೇಕು.

**Code** (`db/session.py`): `cursor.execute("PRAGMA foreign_keys=ON")`

**Real world.** Practising driving in an empty car park (SQLite) before the motorway
(PostgreSQL) — same controls, fewer consequences.

### 5.6 Alembic (migrations)

**English.** Version control for the database schema. Each revision has `upgrade()` and
`downgrade()`; `alembic history` shows the chain, `alembic current` where you are, `alembic check`
whether the models and the database disagree.

**Kannada.** Database ರಚನೆಗೆ version control. ಪ್ರತಿ revision ಗೆ `upgrade()` ಮತ್ತು `downgrade()`.
`alembic check` ಮಾಡೆಲ್ ಮತ್ತು database ಬೇರೆಯಾಗಿದೆಯೇ ಎಂದು ಹೇಳುತ್ತದೆ.

**Code:** 4 revisions, `<base> -> 754cf27ad3bb -> 094be2909f41 -> b7c41d9f2ae3 -> dc4239208469`.

**Real world.** Git for the table structure. Without it, "why does the staging database have a
column production lacks?" has no answer.

### 5.7 JWT

**English.** A signed token in three dot-separated parts. The server verifies the signature and
reads claims without storing a session. Here the token proves *identity*; the role is re-read from
the database so revocation is immediate.

**Kannada.** JWT ಎಂದರೆ signed token - header.payload.signature. Server session ಇಟ್ಟುಕೊಳ್ಳಬೇಕಿಲ್ಲ.
ನಮ್ಮಲ್ಲಿ token ಗುರುತು ಮಾತ್ರ ಹೇಳುತ್ತದೆ; role ಅನ್ನು database ನಿಂದ ಓದುತ್ತೇವೆ.

**Code** (`core/security.py`):
```python
"sub": str(subject), "jti": uuid.uuid4().hex, "exp": int(expires_at.timestamp()),
"iss": settings.jwt_issuer, "aud": settings.jwt_audience, "type": "access"
```
**Real world.** A signed event wristband: security can verify it without phoning the organiser, and
a cancelled wristband can still be refused at the door if the list is checked.

### 5.8 RBAC

**English.** Permissions attached to roles. This project has two dimensions: the global role is a
ceiling, project ownership/membership is the door. `ADMIN` everything, `ENGINEER` own/assigned
projects, `VIEWER` read-only.

**Kannada.** Role ಗೆ ಅನುಮತಿ. ಇಲ್ಲಿ ಎರಡು ಆಯಾಮ - ಜಾಗತಿಕ role (ಮೇಲ್ಛಾವಣಿ) ಮತ್ತು project ಪ್ರವೇಶ
(ಬಾಗಿಲು). ಎರಡೂ ಇದ್ದರೆ ಮಾತ್ರ ಕೆಲಸ.

**Code** (`core/deps.py`):
```python
EngineerUser = Annotated[User, Depends(require_roles(UserRole.ADMIN, UserRole.ENGINEER))]
```
**Real world.** A hospital: your badge says "nurse" (role), but you still cannot open another
ward's medicine cabinet (project access).

### 5.9 CRUD

**English.** Create, Read, Update, Delete. Every resource here has all four, plus rules: a project
cannot skip the lifecycle, evidence metadata can only change two fields, deletes are admin-only.

**Kannada.** ಸೃಷ್ಟಿ, ಓದು, ಬದಲಾವಣೆ, ಅಳಿಸುವಿಕೆ. ಇಲ್ಲಿ ಪ್ರತಿ resource ಗೂ ನಾಲ್ಕೂ ಇವೆ, ಜೊತೆಗೆ ನಿಯಮ -
project lifecycle ದಾಟಲಾಗದು, evidence ನಲ್ಲಿ ಎರಡು field ಮಾತ್ರ ಬದಲಾಯಿಸಬಹುದು.

**Code:** `POST/GET/PUT/DELETE /api/v1/projects/{id}` and the same shape for evidence.

**Real world.** A spreadsheet you can add rows to, filter, edit and delete — except here every
change is permission-checked and auditable.

### 5.10 Foreign keys

**English.** A column that must reference an existing row. `evidence.project_id` references
`migration_projects.id` with `ON DELETE CASCADE`; `evidence.uploaded_by` references `users.id`
with `ON DELETE RESTRICT`.

**Kannada.** ಇನ್ನೊಂದು table ನ id ಅನ್ನು ಸೂಚಿಸುವ column. Project ಅಳಿಸಿದರೆ evidence ಸಹ ಹೋಗುತ್ತದೆ
(CASCADE); evidence ಇರುವ user ಅಳಿಸಲಾಗದು (RESTRICT).

**Code** (`models/evidence.py`):
```python
project_id: Mapped[int] = mapped_column(ForeignKey("migration_projects.id", ondelete="CASCADE"))
uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
```
**Real world.** A passport number on a visa application: it must match a real passport, and the
passport record cannot simply vanish.

### 5.11 Relationships

**English.** How Python walks from a row to its neighbours. `evidence.project`, `evidence.uploader`,
`project.evidence`. `lazy="joined"` loads the neighbour in the same query to avoid N+1.

**Kannada.** ಒಂದು ಸಾಲಿನಿಂದ ಇನ್ನೊಂದಕ್ಕೆ ಹೋಗುವ ದಾರಿ. `lazy="joined"` ಇಲ್ಲದಿದ್ದರೆ 50 ಸಾಲಿಗೆ 50
ಹೆಚ್ಚುವರಿ query ಹೋಗುತ್ತದೆ (N+1).

**Code:** `uploader: Mapped[User] = relationship("User", foreign_keys=[uploaded_by], lazy="joined")`

**Real world.** A contact list where each entry already shows the company name — instead of you
phoning the company for every row.

### 5.12 File uploads

**English.** A request whose body is bytes, with a filename and a Content-Type chosen by the client.
Validation happens before storage; storage happens before the database row; the row is deleted if
the file cannot be committed.

**Kannada.** ಫೈಲ್ ಬೈಟ್‌ಗಳು request body ನಲ್ಲಿ ಹೋಗುತ್ತವೆ, ಜೊತೆಗೆ client ಕೊಟ್ಟ ಹೆಸರು ಮತ್ತು type.
ಮೊದಲು ಪರಿಶೀಲನೆ, ಆಮೇಲೆ storage, ಕೊನೆಗೆ database ಸಾಲು.

**Code** (`api/v1/evidence.py`): `file: UploadFile = File(...)` → `stream=file.file`.

**Real world.** Airport security: check the bag, then load it, then print the manifest. If loading
fails, the bag does not stay on the tarmac.

### 5.13 Local storage

**English.** Bytes on the same disk as the application, under `backend/storage/evidence/<project_id>/<uuid><ext>`,
outside anything the web server serves. The user's filename never becomes a path.

**Kannada.** ಅದೇ ಡಿಸ್ಕ್‌ನಲ್ಲಿ, web server serve ಮಾಡದ folder ನಲ್ಲಿ. ಬಳಕೆದಾರರ ಹೆಸರು ಎಂದಿಗೂ path
ಆಗುವುದಿಲ್ಲ - random UUID ಮಾತ್ರ.

**Code** (`services/storage.py`): `key = f"{project_id}/{uuid4().hex}{extension}"`

**Real world.** A hotel keeps your luggage in a locked room with a numbered tag — the number, not
your name, is what the staff handle.

### 5.14 SHA-256

**English.** A 64-character fingerprint of bytes. Same bytes → same fingerprint; one changed byte →
different fingerprint; you cannot reverse it. Used for duplicate detection, provenance and
integrity. Not used for passwords (that is Argon2id).

**Kannada.** ಬೈಟ್‌ಗಳ ಬೆರಳಚ್ಚು - 64 ಅಕ್ಷರ. ಒಂದು ಬೈಟ್ ಬದಲಾದರೂ ಸಂಪೂರ್ಣ ಬದಲಾಗುತ್ತದೆ. Duplicate ಪತ್ತೆ,
ಸಾಕ್ಷಿ, integrity ಗೆ ಬಳಸುತ್ತೇವೆ. Password ಗೆ ಅಲ್ಲ.

**Code** (`services/storage.py`): `digest = hashlib.sha256()` … `digest.update(chunk)`
then `StoredObject(..., checksum=digest.hexdigest())`.

**Real world.** A tamper-evident seal on a medicine bottle: identical contents give an identical
seal, and any opening is obvious.

### 5.15 Git and GitHub

**English.** Git records snapshots of the project; GitHub hosts them. A `.gitignore` is the
boundary of what may be published. This repository was initialised at `transitionproof/` because
the parent folder is an unrelated personal repository.

**Kannada.** Git snapshot ಇಡುತ್ತದೆ, GitHub ಅದನ್ನು host ಮಾಡುತ್ತದೆ. `.gitignore` ಯಾವುದು publish
ಆಗಬಾರದು ಎಂದು ಹೇಳುತ್ತದೆ. ಇಲ್ಲಿ `transitionproof/` ಒಳಗೆ ಹೊಸ repo ಮಾಡಲಾಗಿದೆ.

**Code** (`.gitignore`): `.env`, `*.db`, `backend/storage/`, `.venv/`.

**Real world.** A filing cabinet with a shredder list: some papers go to the archive, some must
never leave the room.

### 5.16 Testing with Pytest

**English.** Tests are functions named `test_*`; fixtures provide ready-made objects (`db_session`,
`client`, `admin_client`, `make_user`). Each test gets its own SQLite file and its own storage
folder, so tests cannot affect each other or your real data.

**Kannada.** `test_` ಎಂಬ ಹೆಸರಿನ function ಗಳು. Fixtures ಸಿದ್ಧ ವಸ್ತುಗಳನ್ನು ಕೊಡುತ್ತವೆ. ಪ್ರತಿ test ಗೆ
ಸ್ವಂತ database ಫೈಲ್ ಮತ್ತು storage folder - ಒಂದು test ಇನ್ನೊಂದಕ್ಕೆ ತೊಂದರೆ ಕೊಡುವುದಿಲ್ಲ.

**Code** (`tests/conftest.py`): `isolated_storage` autouse fixture.

**Real world.** Crash-test dummies instead of passengers: you test the failure on something
replaceable.

### 5.17 Security (the whole picture in this project)

**English.** Argon2id passwords; JWT with an algorithm allow-list, issuer/audience/type checks and
a `jti` deny-list; role read from the database; two-dimensional authorisation; 404 instead of 403;
`extra="forbid"` on inputs; whitelist response schemas; upload validation by bytes; generated
storage names; `attachment` + `nosniff` downloads; no secret in the repository.

**Kannada.** ಒಂದೇ ಒಂದು ರಕ್ಷಣೆ ಸಾಲದು. Password hash, JWT ಪರಿಶೀಲನೆ, role + project ಎರಡೂ ಗೇಟ್,
404 ಮೂಲಕ ಮಾಹಿತಿ ಮರೆಮಾಡುವುದು, ಬೈಟ್ ಪರಿಶೀಲನೆ, random storage ಹೆಸರು - ಎಲ್ಲವೂ ಸೇರಿ ರಕ್ಷಣೆ.

**Code:** see §4.7–§4.12.

**Real world.** A bank branch: locked door, guard, teller authorisation, and a receipt that hides
the vault code — not just one of those.

### 5.18 API integration (frontend ↔ backend) — **planned, not implemented**

**English.** The contract exists and is testable; the client does not. A future React screen will
call `POST /api/v1/projects/{id}/evidence` with `FormData`, read `items`/`total` from the list
endpoint, and treat `401` as "log in again", `403` as "not permitted", `404` as "gone", `409` as
"already uploaded".

**Kannada.** ಒಪ್ಪಂದ ಸಿದ್ಧವಿದೆ, client ಇನ್ನೂ ಇಲ್ಲ. React page ಬಂದಾಗ `FormData` ಮೂಲಕ upload
ಮಾಡುತ್ತದೆ, `items`/`total` ಓದುತ್ತದೆ, 401/403/404/409 ಗಳಿಗೆ ಬೇರೆ ಬೇರೆ ಪ್ರತಿಕ್ರಿಯೆ ಕೊಡುತ್ತದೆ.

**Code:** the only consumer today is `backend/tests/test_evidence.py` (HTTPX `TestClient`).

**Real world.** A published electrical standard: sockets and plugs are specified, but the appliance
is not built yet. The standard is still useful — and it is what stops the appliance from melting.
---

## 6. Windows PowerShell runbook (clone → push)

Every command below is Windows PowerShell 7 (also works in 5.1 unless noted), from any directory.

### 6.1 Clone and open

```powershell
cd C:\Users\divakar v\Projects
git clone https://github.com/Divakar-v-cse/TransitionProof.git
cd TransitionProof
code .
```

Expected:
```
Cloning into 'TransitionProof'...
remote: Enumerating objects: 100, done.
Receiving objects: 100% (100/100), done.
```

| Error | Cause | Fix |
|-------|-------|-----|
| `Repository not found` | private repo + no auth, or typo | sign in with `gh auth login`, or check the URL |
| `code` is not recognised | VS Code CLI not on PATH | open VS Code → Command Palette → "Shell Command: Install 'code' command in PATH" |

### 6.2 Create the virtual environment and install

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

Expected:
```
Successfully installed fastapi-0.165.0 sqlalchemy-2.1.9 pydantic-2.14.4 alembic-1.20.1 ...
```

Activating (`\.venv\Scripts\Activate.ps1`) is convenient but optional; calling
`.\.venv\Scripts\python.exe` directly avoids the execution-policy problem entirely.

| Error | Cause | Fix |
|-------|-------|-----|
| `running scripts is disabled on this system` | execution policy blocks `Activate.ps1` | use `.\.venv\Scripts\python.exe -m ...`, or `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` |
| `Could not find a version that satisfies` | no network / wrong Python | check `python --version` (3.11+) |
| `error: Microsoft Visual C++ 14.0 required` | a wheel-less dependency | use Python 3.12 (all wheels published) |

### 6.3 Configure environment variables

```powershell
cd ..
Copy-Item .env.example .env
# generate a real signing key and paste it into SECRET_KEY=
python -c "import secrets; print(secrets.token_urlsafe(48))"
notepad .env
```

Expected `.env` (the parts that matter):
```
DATABASE_URL=sqlite:///./transitionproof.db
SECRET_KEY=<the 64-character value you just generated>
MAX_UPLOAD_SIZE_MB=10
STORAGE_DIR=./storage
```

Verify:
```powershell
cd backend
.\.venv\Scripts\python.exe check_setup.py
```

Expected: every line `[PASS]`, ending with
`No blocking problems. 0 warning(s). Environment is ready for Phase 2.`

`.env` is git-ignored. Confirm it:
```powershell
git check-ignore -v .env
```
Expected: `.gitignore:6:.env    .env`

| Error | Cause | Fix |
|-------|-------|-----|
| `[FAIL] SECRET_KEY is still the placeholder` | `.env` not edited | paste the generated key |
| `[FAIL] .env file not found` | copied to the wrong folder | `.env` goes **beside** `.gitignore` (project root) |

### 6.4 Migrations

```powershell
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\alembic.exe current
.\.venv\Scripts\alembic.exe history
.\.venv\Scripts\alembic.exe check
```

Expected:
```
dc4239208469 (head)
b7c41d9f2ae3 -> dc4239208469 (head), evidence table
...
No new upgrade operations detected.
```

| Error | Cause | Fix |
|-------|-------|-----|
| `Can't locate revision identified by '...'` | stale `alembic_version` row | inspect, then `alembic stamp head` **only** if the schema truly matches |
| `table ... already exists` | `create_all` ran first | delete the dev `.db` (dev only) and re-run `upgrade head` |
| `No such file: alembic.ini` | wrong folder | run from `backend/` |

### 6.5 Start the backend

```powershell
cd C:\Users\divakar v\Projects\TransitionProof
powershell -ExecutionPolicy Bypass -File .\scripts\run-backend.ps1
# or a different port / no auto-reload
powershell -ExecutionPolicy Bypass -File .\scripts\run-backend.ps1 -Port 8001 -NoReload
```

Expected:
```
Starting TransitionProof API
  Swagger UI : http://127.0.0.1:8000/docs
  Health     : http://127.0.0.1:8000/health
INFO:     Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)
```

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health | ConvertTo-Json -Depth 4
```

Expected: `"status": "ok"` and a `checks` array with `application`, `configuration`, `storage`,
`database` all `ok`.

| Error | Cause | Fix |
|-------|-------|-----|
| `[Errno 10048]` / `address already in use` | previous server still bound | `Get-NetTCPConnection -LocalPort 8000 \| Select-Object OwningProcess`, then `Stop-Process -Id <pid>` |
| `503` with `storage` degraded | storage folder missing | `New-Item -ItemType Directory -Force backend\storage` |
| server restarts in a loop (`--reload`) | a syntax error on save | read the traceback in the terminal; `-NoReload` to see it once |

### 6.6 Frontend

**There is no frontend to start.** `frontend/` contains only `README.md`; there is no
`package.json`, no Vite, no `npm run dev`. Commands that would apply once Phase 11 exists:

```powershell
cd frontend
npm install
npm run dev          # http://127.0.0.1:5173
```
Do not run these today: npm will fail with `ENOENT: no such file or directory, open
'...\package.json'`, which is the honest state of the project, not a bug in your setup.

### 6.7 Run the tests

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q
```

Expected (executed at audit time):
```
209 passed in 57.83s
```

Useful variants:
```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_evidence.py -q      # 61 passed
.\.venv\Scripts\python.exe -m pytest -k "evidence and permission" -q
.\.venv\Scripts\python.exe -m pytest --collect-only -q             # 209 tests collected
.\.venv\Scripts\ruff.exe check .                                   # All checks passed!
```

| Error | Cause | Fix |
|-------|-------|-----|
| `fixture 'admin_client' not found` | running a test file outside `tests/` | run from `backend/` |
| tests pass but real uploads 422 | client sends a wrong specific MIME type | see §2 Phase 6 error 1 |
| `pytest: command not found` | venv not used | `.\.venv\Scripts\python.exe -m pytest` |

### 6.8 Git status, commit, push

```powershell
cd C:\Users\divakar v\Projects\TransitionProof
git status
git status --short
git diff
```

Expected after a clean checkout: `nothing to commit, working tree clean`.

```powershell
git add -A
git status --short          # read this before committing
git commit -m "Describe what changed and why"
git push
```

Expected:
```
[main 1a2b3c4] Describe what changed and why
 3 files changed, 120 insertions(+), 4 deletions(-)
Enumerating objects: 7, done.
To https://github.com/Divakar-v-cse/TransitionProof.git
   2677c0d..1a2b3c4  main -> main
```

**Before every commit, run this one-liner** — it must print nothing:

```powershell
git status --porcelain | Select-String -Pattern "\.env$|\.db$|storage/|\.venv/"
```

| Error | Cause | Fix |
|-------|-------|-----|
| `Authentication failed` on push | no cached credential | `gh auth login` (browser flow) — never paste a token into chat |
| `Updates were rejected because the remote contains work you do not have` | remote moved ahead | `git pull --rebase` then push; read the diff first |
| `refusing to allow an OAuth App to create or update workflow` | token lacks `workflow` scope | `gh auth refresh -s workflow` |
| a `.db` or `.env` appears in `git status` | `.gitignore` edited | restore the ignore rule; never `git add -f` it |
---

## 7. Interview preparation

100 questions: 30 beginner, 30 intermediate, 20 advanced, 20 on the actual code.
Each answer is stated in the context of **this** project, then one Kannada line.

### 7.1 Thirty beginner questions

**1. What is an API?**
A contract that lets one program ask another for work over HTTP. TransitionProof's API is the
`/api/v1/*` surface documented at `/docs`.
*Kannada:* API ಎಂದರೆ ಎರಡು programs ನಡುವಿನ ಒಪ್ಪಂದ - ಇಲ್ಲಿ `/api/v1/*` endpoints.

**2. What is HTTP and what are methods?**
The protocol browsers and servers speak. Methods name the intent: `GET` read, `POST` create,
`PUT` update, `DELETE` remove.
*Kannada:* HTTP ಎಂದರೆ browser ಮತ್ತು server ನಡುವಿನ ಭಾಷೆ; method ಉದ್ದೇಶ ಸೂಚಿಸುತ್ತದೆ.

**3. What does status code 201 mean, and 204?**
201 = created, and the body returns the new resource. 204 = done, with deliberately no body
(evidence delete).
*Kannada:* 201 ಸೃಷ್ಟಿ, 204 ಯಶಸ್ವಿ ಅಳಿಸುವಿಕೆ (body ಇಲ್ಲ).

**4. Difference between 401 and 403?**
401 = "I do not know who you are" (missing/expired/revoked token). 403 = "I know you, but this
role may not do it."
*Kannada:* 401 ಗುರುತು ಗೊತ್ತಿಲ್ಲ, 403 ಗುರುತು ಗೊತ್ತು ಆದರೆ ಅನುಮತಿ ಇಲ್ಲ.

**5. What is JSON?**
A text format of objects, arrays and scalars. Every non-file response here is JSON, including the
error envelope.
*Kannada:* JSON ಎಂದರೆ text ರೂಪದ data ರಚನೆ; ಎಲ್ಲಾ response ಗಳು JSON.

**6. What is REST?**
A style where URLs are nouns and methods are actions, with meaningful status codes. `/projects/3/evidence`
is a resource; `POST` creates one.
*Kannada:* REST ನಲ್ಲಿ URL ವಸ್ತು, method ಕ್ರಿಯೆ, status code ಅರ್ಥ.

**7. What is FastAPI and why was it chosen?**
A Python framework that turns type hints into validation, serialisation and OpenAPI docs, with
dependency injection built in. Chosen for automatic docs and native Pydantic validation.
*Kannada:* FastAPI type hints ನಿಂದಲೇ validation, JSON, `/docs` ಎಲ್ಲವನ್ನೂ ಮಾಡುತ್ತದೆ.

**8. What is a virtual environment?**
An isolated Python installation per project, so dependencies do not collide. Here it is
`backend/.venv`, invoked as `.\.venv\Scripts\python.exe`.
*Kannada:* ಪ್ರತಿ project ಗೆ ಪ್ರತ್ಯೇಕ Python ಪರಿಸರ - dependency ಗಳು ಬೆರೆಯುವುದಿಲ್ಲ.

**9. What is `pip` and what is `requirements.txt`?**
The package installer, and the exact list of packages (with versions) it should install.
`requirements-dev.txt` adds pytest and ruff.
*Kannada:* pip package install ಮಾಡುತ್ತದೆ; requirements.txt ಯಾವ version ಬೇಕು ಎಂದು ಹೇಳುತ್ತದೆ.

**10. What is `.env` and why is it not committed?**
A local file of environment variables — database URL, signing key, upload limit. It holds secrets,
so `.gitignore` excludes it and `.env.example` documents the shape.
*Kannada:* `.env` secrets ಇಡುವ ಫೈಲ್; ಹಾಗಾಗಿ git ಗೆ ಸೇರಿಸುವುದಿಲ್ಲ.

**11. Git vs GitHub?**
Git is the local version-control tool; GitHub is a hosting service for Git repositories.
*Kannada:* Git ಸ್ಥಳೀಯ version control, GitHub ಅದನ್ನು host ಮಾಡುವ ಸೇವೆ.

**12. What is a commit?**
A snapshot of the project plus a message, identified by a hash (`2677c0d`).
*Kannada:* commit ಎಂದರೆ ಯೋಜನೆಯ snapshot ಮತ್ತು ಒಂದು ಸಂದೇಶ.

**13. What is a branch?**
A movable pointer to a line of commits. `main` is the default here.
*Kannada:* branch ಎಂದರೆ commits ಸರಣಿಗೆ ತೆರೆಯುವ ದಾರಿ.

**14. What do clone, pull, push do?**
Clone copies a repository; pull brings remote commits down; push sends local commits up.
*Kannada:* clone ನಕಲು, pull ಕೆಳಗೆ ತರುತ್ತದೆ, push ಮೇಲೆ ಕಳುಹಿಸುತ್ತದೆ.

**15. What is a database migration?**
A versioned, reviewable change to the schema, with `upgrade()` and `downgrade()`. This project has
four, head `dc4239208469`.
*Kannada:* migration ಎಂದರೆ schema ಬದಲಾವಣೆಯ versioned ಫೈಲ್ - upgrade ಮತ್ತು downgrade ಸಹಿತ.

**16. Table, row, column?**
A table is a kind of record (`evidence`), a row is one record, a column is one field with a type.
*Kannada:* table ಒಂದು ರೀತಿಯ ದಾಖಲೆ, row ಒಂದು ನಮೂದು, column ಒಂದು ಕ್ಷೇತ್ರ.

**17. What is a primary key?**
The unique identifier of a row — `id`, an auto-incrementing integer here.
*Kannada:* primary key ಪ್ರತಿ ಸಾಲನ್ನು ಪ್ರತ್ಯೇಕವಾಗಿ ಗುರುತಿಸುತ್ತದೆ.

**18. What is a foreign key?**
A column that must reference an existing row in another table. `evidence.project_id` must exist in
`migration_projects`.
*Kannada:* foreign key ಇನ್ನೊಂದು table ನ ಇರುವ ಸಾಲನ್ನು ಸೂಚಿಸುತ್ತದೆ.

**19. SQL vs ORM?**
SQL is the query language; an ORM (SQLAlchemy) lets you write Python that generates SQL. This
project uses the ORM, so the same code runs on SQLite and PostgreSQL.
*Kannada:* SQL ಭಾಷೆ, ORM ಅದನ್ನು Python ನಿಂದ ಬರೆಯಲು ಬಿಡುತ್ತದೆ.

**20. What is a JWT?**
A signed token with three parts; the server verifies the signature and reads claims without a
stored session.
*Kannada:* JWT signed token - server session ಇಟ್ಟುಕೊಳ್ಳದೆ ಗುರುತು ಪರಿಶೀಲಿಸಬಹುದು.

**21. Hashing vs encryption?**
Hashing is one-way (passwords — you verify by hashing the attempt); encryption is reversible with a
key (you need the data back).
*Kannada:* hash ಒಂದೇ ದಿಕ್ಕು, encryption ಹಿಂತಿರುಗಿಸಬಹುದು.

**22. Why Argon2id and not SHA-256 for passwords?**
SHA-256 is designed to be fast; Argon2id is memory-hard and slow, so guessing is expensive.
*Kannada:* SHA-256 ವೇಗವಾಗಿದೆ (ಅದು password ಗೆ ತಪ್ಪು); Argon2id ನಿಧಾನ ಮತ್ತು memory ಬೇಕು.

**23. What is a role?**
A named bundle of permissions: ADMIN, ENGINEER, VIEWER. It is a ceiling, not a key.
*Kannada:* role ಎಂದರೆ ಅನುಮತಿಗಳ ಗುಂಪು - ಇದು ಮೇಲ್ಛಾವಣಿ ಮಾತ್ರ.

**24. What is CORS?**
A browser rule about which origins may call the API; the server answers with
`Access-Control-Allow-Origin`. Configured for `localhost:5173` for the future frontend.
*Kannada:* ಯಾವ origin ಗಳು API ಕರೆಯಬಹುದು ಎಂಬ browser ನಿಯಮ.

**25. What is middleware?**
Code that wraps every request — here it assigns a request id, times the call and logs one line.
*Kannada:* middleware ಪ್ರತಿ request ಸುತ್ತ ಹೋಗುವ code (request id, time, log).

**26. Path parameter vs query parameter?**
Path identifies a resource (`/evidence/12`); query modifies a read (`?limit=2&category=other`).
*Kannada:* path resource ಗುರುತಿಸುತ್ತದೆ, query ಫಲಿತಾಂಶವನ್ನು ಸೀಮಿತಗೊಳಿಸುತ್ತದೆ.

**27. What is a file upload, technically?**
An HTTP request whose body carries bytes plus a client-chosen filename and Content-Type, usually
as `multipart/form-data`.
*Kannada:* ಬೈಟ್‌ಗಳು + client ಕೊಟ್ಟ ಹೆಸರು/type ಹೋಗುವ request.

**28. What is SHA-256 used for here?**
The fingerprint of stored bytes: duplicate detection, provenance in reports, and integrity checks.
*Kannada:* ಬೈಟ್‌ಗಳ ಬೆರಳಚ್ಚು - duplicate, ಸಾಕ್ಷಿ, integrity ಗೆ.

**29. What is a unit test vs an integration test?**
A unit test exercises one function in isolation; an integration test exercises the whole stack
(HTTP → router → service → database). Most tests here are integration tests via `TestClient`.
*Kannada:* unit test ಒಂದು function, integration test ಇಡೀ ದಾರಿ (HTTP ನಿಂದ database ವರೆಗೆ).

**30. What is a fixture in pytest?**
A reusable setup provided by parameter name — `client` gives a test HTTP client, `make_user` gives
a user with a chosen role.
*Kannada:* fixture ಎಂದರೆ ಸಿದ್ಧ ಸೆಟಪ್ - ಹೆಸರು ಬರೆದರೆ pytest ಅದನ್ನು ಕೊಡುತ್ತದೆ.

### 7.2 Thirty intermediate questions

**31. How does a request travel through this application?**
Middleware → dependency (auth, role) → router function → service → ORM → database, then back up
through the response model; errors short-circuit into the envelope at any point.
*Kannada:* middleware → auth dependency → router → service → ORM → database, ನಂತರ ಹಿಂತಿರುಗಿ.

**32. Why is the session created per request, not per module?**
A shared session leaks state between users and holds a connection forever. `get_db` yields one
session per request and closes it in `finally`.
*Kannada:* ಪ್ರತಿ request ಗೆ ಒಂದು session - ಬೇರೆ ಬೇರೆ users ನಡುವೆ state ಸೋರುವುದಿಲ್ಲ.

**33. What does `expire_on_commit=False` change?**
After commit, loaded attributes stay readable, so a response model can access `project.id` without
another `SELECT` or a `DetachedInstanceError`.
*Kannada:* commit ನಂತರವೂ object ನ ಬೆಲೆಗಳು ಓದಲು ಸಿಗುತ್ತವೆ.

**34. Why `lazy="joined"` on `owner` and `uploader`?**
To avoid N+1: listing 50 rows would otherwise fire 50 extra queries for usernames.
*Kannada:* N+1 ತಪ್ಪಿಸಲು - ಇಲ್ಲದಿದ್ದರೆ ಪ್ರತಿ ಸಾಲಿಗೂ ಹೆಚ್ಚುವರಿ query.

**35. Why is visibility a SQL predicate rather than a Python filter?**
Because `total` must count only what the caller may see; filtering after `LIMIT` would report a
page of 50 out of 1000 while the caller can see 3.
*Kannada:* `total` ಸರಿಯಾಗಿರಬೇಕಾದರೆ ಫಿಲ್ಟರ್ SQL ನಲ್ಲೇ ಇರಬೇಕು.

**36. Why 404 instead of 403 for an invisible project?**
A 403 confirms the object exists — an existence oracle that enables enumeration.
*Kannada:* 403 ಕೊಟ್ಟರೆ "ಇದೆ" ಎಂದು ತಿಳಿಯುತ್ತದೆ; ಹಾಗಾಗಿ 404.

**37. What exactly makes duplicate evidence impossible?**
`UNIQUE(project_id, checksum)` in the database. The service pre-check only produces a nicer
message; two concurrent uploads can both pass it.
*Kannada:* database ನ unique constraint ನಿಜವಾದ ಖಾತರಿ; service check ಸಂದೇಶಕ್ಕಷ್ಟೇ.

**38. Why is the checksum computed during the write?**
So the file is read once. It also means duplicate detection can only happen after the write, which
is why the "delete the new copy" branch is mandatory.
*Kannada:* ಫೈಲ್ ಒಮ್ಮೆ ಮಾತ್ರ ಓದಲಾಗುತ್ತದೆ; ಹಾಗಾಗಿ duplicate ಪರಿಶೀಲನೆ ಬರೆದ ಮೇಲೆ.

**39. Why is the size limit enforced inside the copy loop?**
A client can lie about `Content-Length`. Counting bytes while writing means a 5 GB upload stops at
10 MB instead of filling the disk first.
*Kannada:* client ಸುಳ್ಳು ಹೇಳಬಹುದು; ಬರೆಯುವಾಗಲೇ ಎಣಿಸಿದರೆ ಡಿಸ್ಕ್ ತುಂಬುವುದಿಲ್ಲ.

**40. Why delete the file when the insert fails?**
There is no transaction across a filesystem and a database. A file with no row is an orphan no API
call can reach.
*Kannada:* database ಮತ್ತು disk ಒಂದೇ transaction ಅಲ್ಲ; ಆದ್ದರಿಂದ ಫೈಲ್ ಅಳಿಸಬೇಕು.

**41. Why row-first on delete?**
If the byte deletion fails you have an invisible orphan; if the row survived after the bytes were
gone you would advertise evidence nobody can download.
*Kannada:* ಸಾಲು ಮೊದಲು - ಕಾಣದ orphan ಒಳ್ಳೆಯದು, ಸುಳ್ಳು ಭರವಸೆ ಕೆಟ್ಟದು.

**42. What does `Content-Disposition: attachment` prevent?**
The browser rendering the file in the app's origin — an uploaded HTML or SVG could otherwise run
script against your session.
*Kannada:* browser ಫೈಲ್ ತೋರಿಸದೆ save ಮಾಡುತ್ತದೆ - stored XSS ತಪ್ಪುತ್ತದೆ.

**43. Why `X-Content-Type-Options: nosniff`?**
It stops the browser guessing a different type than declared and executing the bytes.
*Kannada:* browser type ಊಹಿಸಿ execute ಮಾಡದಂತೆ ತಡೆಯುತ್ತದೆ.

**44. Why is `storage_key` excluded from the response?**
A response schema is a whitelist; an undeclared field cannot serialise. Knowing the layout would
let a client reason about the disk, and it is useless to them.
*Kannada:* response schema whitelist - storage path ಎಂದಿಗೂ ಹೊರಗೆ ಹೋಗುವುದಿಲ್ಲ.

**45. Why `extra="forbid"` on the update schema?**
So sending `checksum` is a 422, not a silently ignored field. Silently ignoring teaches the client
that the change worked.
*Kannada:* ಹೆಚ್ಚುವರಿ field ಕಳುಹಿಸಿದರೆ 422 - ಮೌನವಾಗಿ ನಿರ್ಲಕ್ಷಿಸುವುದಿಲ್ಲ.

**46. What is IDOR and where is it blocked?**
Insecure Direct Object Reference: acting on an id without checking permission.
`get_evidence_for_view` authorises against the evidence's **project**.
*Kannada:* id ಬದಲಿಸಿ ಇನ್ನೊಬ್ಬರ data ನೋಡುವುದು; ಇಲ್ಲಿ project ಮೇಲೆ ಅನುಮತಿ ಪರಿಶೀಲನೆ.

**47. Why re-read the role from the database?**
A token lives an hour; if the role inside it were trusted, a demotion would be delayed. The
dependency loads the user, so revocation and demotion are immediate.
*Kannada:* token ಒಳಗಿನ role ನಂಬದೆ database ನಿಂದ ಓದುತ್ತೇವೆ - ಬದಲಾವಣೆ ತಕ್ಷಣ ಜಾರಿಗೆ.

**48. How does logout actually work?**
`POST /auth/logout` writes the token's `jti` to `revoked_tokens`; `get_current_user` checks that
list on every request.
*Kannada:* logout token ನ `jti` ಅನ್ನು deny-list ಗೆ ಸೇರಿಸುತ್ತದೆ.

**49. Why is login failure identical for unknown email and wrong password?**
To prevent account enumeration. `simulate_verification` equalises timing as well as the message.
*Kannada:* ಯಾವ email ಇದೆ ಎಂದು ತಿಳಿಯದಂತೆ ಎರಡೂ ಒಂದೇ ರೀತಿ, ಸಮಯವೂ ಸಮ.

**50. What is the state machine in Phase 5?**
`PROJECT_STATUS_TRANSITIONS` maps each status to its legal successors; `completed` is terminal and
admin-only. `allowed_transitions` is computed on read, never stored.
*Kannada:* ಯಾವ ಸ್ಥಿತಿಯಿಂದ ಯಾವ ಸ್ಥಿತಿಗೆ ಹೋಗಬಹುದು ಎಂಬ ನಕ್ಷೆ; `completed` ಕೊನೆ, admin ಮಾತ್ರ.

**51. Why return `allowed_transitions` instead of documenting it?**
So a client never re-implements the graph — and cannot drift from the server's version of it.
*Kannada:* client ತಾನೇ ನಿಯಮ ಬರೆಯಬೇಕಿಲ್ಲ, server ಹೇಳುತ್ತದೆ.

**52. What is a data migration and how was Phase 5's written?**
Autogenerate diffs schema, not meaning. Phase 5's was hand-written: add nullable columns, `UPDATE`
each old status, backfill `owner_id`, then tighten to NOT NULL, with a real downgrade.
*Kannada:* ಅರ್ಥ ಬದಲಾಗುವ migration ಕೈಯಿಂದ ಬರೆಯಬೇಕು - ಹಂತ ಹಂತವಾಗಿ.

**53. Why `PRAGMA foreign_keys=ON`?**
SQLite ignores foreign keys unless told otherwise, per connection — dev would accept data that
PostgreSQL rejects.
*Kannada:* SQLite default ಆಗಿ foreign key ಪರಿಶೀಲಿಸುವುದಿಲ್ಲ; PRAGMA ಬೇಕು.

**54. Why a `BigInteger` for file size when the limit is 10 MB?**
The column should not need a migration the day the limit changes.
*Kannada:* ಮಿತಿ ಬದಲಾದಾಗ migration ಬೇಕಾಗಬಾರದು.

**55. What does `batch_alter_table` do and why use it?**
It emulates `ALTER TABLE` on SQLite by rebuilding the table, and keeps every later migration in one
style.
*Kannada:* SQLite ಗೆ `ALTER` ಇಲ್ಲ; ಇದು table ಮರುನಿರ್ಮಿಸಿ ಅದನ್ನು ಸಾಧ್ಯ ಮಾಡುತ್ತದೆ.

**56. How do tests stay isolated?**
A fresh SQLite file per test (`tmp_path`) and an autouse fixture that redirects `storage_dir` to a
temp folder.
*Kannada:* ಪ್ರತಿ test ಗೆ ಹೊಸ database ಫೈಲ್ ಮತ್ತು ಹೊಸ storage ಫೋಲ್ಡರ್.

**57. Why does the health probe return 503?**
503 tells a load balancer "do not send traffic, try later" — a 500 would say "this always fails".
*Kannada:* 503 ಎಂದರೆ ಸ್ವಲ್ಪ ಸಮಯದ ನಂತರ ಪ್ರಯತ್ನಿಸಿ; 500 ಎಂದರೆ ಶಾಶ್ವತ ವೈಫಲ್ಯ.

**58. What is the request id for?**
One string that ties a user-visible error to exactly one log line, so support can find the traceback.
*Kannada:* ಒಂದು error ಗೆ ಒಂದೇ log ಸಾಲು ಸಿಗುವಂತೆ ಮಾಡುವ ಗುರುತು.

**59. Where does `uploaded_by` come from?**
The token, not the request body: `uploaded_by=actor.id`. A client cannot claim to be someone else.
*Kannada:* token ನಿಂದ ಬರುತ್ತದೆ, body ನಿಂದ ಅಲ್ಲ.

**60. What would you change first if this had real users?**
Move the deny-list and rate limiting into shared storage (Redis), add malware scanning, and put the
files in S3 with lifecycle rules — the interface already allows the last one.
*Kannada:* ಮೊದಲು rate limit, malware scan, ಮತ್ತು S3 - interface ಈಗಾಗಲೇ ಸಿದ್ಧ.

### 7.3 Twenty advanced questions

**61. Where can this system still lose consistency, and what is the mitigation?**
Between the commit and the byte deletion on a failed delete: the orphan file is logged
(`evidence_file_orphaned`) and needs a reconciliation job — designed, not built.
*Kannada:* commit ಮತ್ತು ಫೈಲ್ ಅಳಿಸುವಿಕೆ ನಡುವೆ; log ಇರುತ್ತದೆ, reconciliation job ಇನ್ನೂ ಇಲ್ಲ.

**62. Two identical uploads arrive in the same millisecond. Trace it.**
Both pass the pre-check (no row yet), both write files with different UUID keys, one insert wins,
the other gets `IntegrityError` from `UNIQUE(project_id, checksum)`, rolls back, deletes its file,
returns 409 `duplicate_evidence`.
*Kannada:* ಎರಡೂ pre-check ದಾಟುತ್ತವೆ; database constraint ಒಂದನ್ನು ತಡೆಯುತ್ತದೆ, ಆ ಫೈಲ್ ಅಳಿಸಿಹೋಗುತ್ತದೆ.

**63. Why is the duplicate check per project and not global?**
The same firewall export may legitimately be evidence for two different migrations; uniqueness
scoped to a project expresses "this proof is already attached here".
*Kannada:* ಒಂದೇ ಫೈಲ್ ಬೇರೆ project ಗೆ ಸಾಕ್ಷಿಯಾಗಬಹುದು; ಹಾಗಾಗಿ project ಒಳಗೆ ಮಾತ್ರ unique.

**64. How would you prove a stored file has not been tampered with months later?**
Re-hash the bytes and compare with `evidence.checksum`; a mismatch means either the file or the row
changed. A report can also name the exact hash it was based on.
*Kannada:* ಮತ್ತೆ SHA-256 ಲೆಕ್ಕಿಸಿ ಹೋಲಿಸಿ - ಬದಲಾಗಿದ್ದರೆ ಗೊತ್ತಾಗುತ್ತದೆ.

**65. Why is `iter_chunks` a generator rather than returning bytes or a path?**
Bytes would load 10 MB into memory per request; a path is a filesystem concept that S3 cannot
implement. A generator streams and stays portable.
*Kannada:* ಬೈಟ್‌ಗಳು memory ತುಂಬುತ್ತವೆ, path S3 ಗೆ ಇಲ್ಲ; generator ಎರಡೂ ಸಮಸ್ಯೆ ಬಿಡಿಸುತ್ತದೆ.

**66. What is the risk of `except BaseException` in `save()`?**
It also catches `KeyboardInterrupt`/`SystemExit` — acceptable **only** because it re-raises after
cleanup; it is there to catch `GeneratorExit` from a disconnecting client.
*Kannada:* ಅದು ಎಲ್ಲವನ್ನೂ ಹಿಡಿಯುತ್ತದೆ, ಆದರೆ ಮತ್ತೆ raise ಮಾಡುತ್ತದೆ - ಉದ್ದೇಶ partial ಫೈಲ್ ಅಳಿಸುವುದು.

**67. How does the health probe avoid becoming a second implementation of the app?**
`services/health.py` only *measures*: a `SELECT 1`, a writability check on the storage directory,
configuration presence. It never re-implements business logic.
*Kannada:* ಅದು ಅಳೆಯುತ್ತದೆ ಅಷ್ಟೇ, ವ್ಯಾಪಾರ ನಿಯಮಗಳನ್ನು ಮತ್ತೆ ಬರೆಯುವುದಿಲ್ಲ.

**68. What would break first at 1000 concurrent uploads?**
The per-request session pool and the single SQLite file. Fixes: PostgreSQL, a connection pool sized
deliberately, uploads streamed to S3 (no local disk), and a worker for scanning.
*Kannada:* SQLite ಫೈಲ್ ಮತ್ತು session pool; PostgreSQL ಮತ್ತು S3 ಬೇಕು.

**69. Why is the response schema a whitelist and the request schema a blacklist?**
Responses must not leak new fields by accident (whitelist), while inputs must reject unexpected
fields loudly (`extra="forbid"`).
*Kannada:* response ನಲ್ಲಿ ಏನು ಹೋಗುತ್ತದೆ ಎಂದು ಪಟ್ಟಿ, request ನಲ್ಲಿ ಏನು ಬರಬಾರದು ಎಂದು ನಿಷೇಧ.

**70. How does the design survive an S3 move without touching the service layer?**
`StorageBackend` has four methods and no `Path`; only `get_storage()` chooses an implementation.
*Kannada:* interface ನಾಲ್ಕು method ಮಾತ್ರ, path ಇಲ್ಲ; ಒಂದೇ factory ಬದಲಾಯಿಸಿದರೆ ಸಾಕು.

**71. Why keep `completed` admin-only rather than owner-only?**
Signing off is an accountability act, not a project-management act; separating "did the work" from
"certified the work" is the point of the product.
*Kannada:* ಕೆಲಸ ಮಾಡಿದವರು ಮತ್ತು ಪ್ರಮಾಣೀಕರಿಸಿದವರು ಬೇರೆ ಇರಬೇಕು.

**72. What stops an engineer from editing evidence to hide a failure?**
Only the uploader or an admin may edit metadata; the bytes and checksum are immutable
(`extra="forbid"`); replacing a file means a new row with a new checksum, leaving the old one
visible.
*Kannada:* ಬೈಟ್/checksum ಬದಲಾಯಿಸಲಾಗದು; ಹೊಸ ಫೈಲ್ ಎಂದರೆ ಹೊಸ ಸಾಲು.

**73. Where would audit logging go next?**
The logger already emits structured events (`evidence_uploaded`, `evidence_deleted`,
`evidence_access_denied`); Phase 12 turns them into an `AuditLog` table with actor, target and
before/after.
*Kannada:* ಈಗ log ಸಾಲುಗಳು; Phase 12 ನಲ್ಲಿ AuditLog table.

**74. How do you test a 10 MB boundary without slow tests?**
Override `settings.max_upload_size_mb` in a fixture, and test the storage-level limit separately
with a small `max_bytes`. The live run tested the real 10 MB boundary once, by hand.
*Kannada:* setting ಬದಲಿಸಿ ಸಣ್ಣ ಮಿತಿಯಲ್ಲಿ test ಮಾಡಿ; ನಿಜವಾದ 10 MB ಒಮ್ಮೆ ಕೈಯಿಂದ.

**75. Why is `SECRET_KEY` rotation an operational problem?**
Every issued token becomes invalid at once. The correct move is a planned re-login window, or a
key-id scheme so old and new keys coexist briefly.
*Kannada:* key ಬದಲಿಸಿದರೆ ಎಲ್ಲಾ token ರದ್ದು - ಯೋಜಿತ window ಬೇಕು.

**76. What is the threat model for an uploaded ZIP?**
Zip slip (`../` member paths), embedded executables, and expansion bombs. All three are checked
before storage; extraction itself is never performed by the app.
*Kannada:* ಮೂರು ಅಪಾಯ - path traversal, ಒಳಗಿನ executable, ಮತ್ತು zip bomb; ಮೂರೂ ಪರಿಶೀಲನೆ.

**77. How would you add a new evidence category safely?**
The enum is stored as a `VARCHAR(40)` (not a native enum), so adding a member is a Python change
plus, if you want strict DB-level enforcement, a migration. Existing rows are unaffected.
*Kannada:* `VARCHAR` ಆಗಿರುವುದರಿಂದ ಹೊಸ ಮೌಲ್ಯ ಸೇರಿಸುವುದು ಸುಲಭ.

**78. Why `PUT` for a partial update instead of `PATCH`?**
A deliberate simplification: the body model has all fields optional and the endpoint documents that
only two are writable. `PATCH` would be more precise REST; the contract is explicit either way.
*Kannada:* ಇಲ್ಲಿ PUT partial body ಸ್ವೀಕರಿಸುತ್ತದೆ - ಸರಳತೆಗಾಗಿ; PATCH ಹೆಚ್ಚು ನಿಖರ ಆಗುತ್ತಿತ್ತು.

**79. What is the biggest hidden assumption in the upload path?**
That `UploadFile` is seekable — Starlette spools multipart parts to a temporary file above a
threshold, which is why `seek(0)` works. A truly streaming-only source would need buffering.
*Kannada:* `seek(0)` ಕೆಲಸ ಮಾಡುತ್ತದೆ ಎಂಬ ಊಹೆ - Starlette ಫೈಲ್ ಅನ್ನು ತಾತ್ಕಾಲಿಕವಾಗಿ ಇಡುತ್ತದೆ.

**80. If you had one more week, what would you build and why?**
The evidence list/upload UI (smallest path to a demo someone can click) and the reconciliation job
for orphaned files (the only known consistency gap).
*Kannada:* UI ಮತ್ತು orphan ಫೈಲ್ ಸ್ವಚ್ಛಗೊಳಿಸುವ job.

### 7.4 Twenty questions on this actual code

**81. Which file decides the HTTP status for a business failure?**
`app/core/errors.py` — each `AppError` subclass declares `status_code` and `code`; the handler maps
them.
*Kannada:* `errors.py` ನಲ್ಲಿ ಪ್ರತಿ error class ತನ್ನ status ಮತ್ತು code ಹೇಳುತ್ತದೆ.

**82. Where is "evidence can only be edited by its uploader" implemented, and why there?**
`services/evidence.py::_require_metadata_editor`. It cannot be a dependency: a dependency sees the
token and the path, not which row the id points at.
*Kannada:* service ನಲ್ಲಿ, ಏಕೆಂದರೆ dependency ಗೆ ಯಾವ ಸಾಲು ಎಂದು ಗೊತ್ತಿಲ್ಲ.

**83. What prevents a client from writing `storage_key`?**
`class EvidenceRead(BaseModel)` does not declare it — a response schema only serialises declared
fields.
*Kannada:* response model ನಲ್ಲಿ field ಇಲ್ಲದಿದ್ದರೆ ಅದು ಹೊರಗೆ ಹೋಗುವುದಿಲ್ಲ.

**84. Which two settings control uploads, and where are they read?**
`storage_dir` and `max_upload_size_mb` in `core/config.py`; read via `settings.absolute_storage_dir`
and `settings.upload_limit_bytes` by storage, the validator and the health probe.
*Kannada:* ಎರಡು settings - ಸ್ಟೋರೇಜ್ path ಮತ್ತು ಗರಿಷ್ಠ ಗಾತ್ರ.

**85. What does `test_checksum_is_the_sha256_of_the_stored_bytes` actually assert?**
That hashing the file read back from storage equals the `checksum` in the response — the claim is
checked against bytes, not against itself.
*Kannada:* ಸಂಗ್ರಹಿಸಿದ ಫೈಲ್ ಅನ್ನು ಮತ್ತೆ hash ಮಾಡಿ response ನ checksum ಗೆ ಹೋಲಿಸುತ್ತದೆ.

**86. Where would a new file type be added, and what else must change?**
`FILE_TYPES` in `services/file_validation.py`, plus a test for acceptance and one for the
signature-mismatch case. Nothing else needs to know.
*Kannada:* `FILE_TYPES` ಒಂದೇ ಸ್ಥಳ, ಜೊತೆಗೆ test.

**87. How does the list response know the uploader's username?**
`Evidence.uploader` relationship with `lazy="joined"`, read by
`schemas/evidence.py::evidence_to_read`.
*Kannada:* `uploader` relationship `joined` ಆಗಿದೆ, ಹಾಗಾಗಿ ಹೆಚ್ಚುವರಿ query ಇಲ್ಲ.

**88. Why does `delete_project` collect storage keys before deleting?**
`ON DELETE CASCADE` removes the evidence rows, and with them the only record of where the bytes
are. Collect first, delete rows, then delete files.
*Kannada:* cascade ಸಾಲುಗಳನ್ನು ಅಳಿಸುತ್ತದೆ; keys ಮೊದಲು ಸಂಗ್ರಹಿಸಬೇಕು.

**89. Difference between `get_project_for_view` and `get_project_for_edit`?**
The first raises 404 when the caller cannot see the project; the second additionally raises 403
when the caller may see but not edit.
*Kannada:* ಒಂದು ನೋಡಲು, ಇನ್ನೊಂದು ಬದಲಾವಣೆಗೆ - 404 ಮತ್ತು 403 ವ್ಯತ್ಯಾಸ.

**90. Which test would fail first if `allowed_transitions` were stored instead of computed?**
`test_project_status.py` walks the lifecycle and asserts the returned set after each move; a stored
copy would go stale the moment a transition is added.
*Kannada:* lifecycle ನಡಿಗೆಯ test - ಸಂಗ್ರಹಿಸಿದರೆ ಹಳೆಯದಾಗುತ್ತದೆ.

**91. Why does `main.py` register exception handlers before the routers?**
So anything raised later already has a handler.
*Kannada:* ಮೊದಲು handler ಸಿದ್ಧವಾದರೆ ನಂತರ ಏನೇ ತಪ್ಪಾದರೂ ಒಂದೇ ರೂಪದಲ್ಲಿ ಉತ್ತರ ಸಿಗುತ್ತದೆ.

**92. What does `enforce_token_lifetime_limit()` protect against?**
A misconfigured `ACCESS_TOKEN_EXPIRE_MINUTES` (e.g. 100000) that would make revocation practically
useless; startup refuses it.
*Kannada:* ತುಂಬಾ ಉದ್ದ token ಆಯುಷ್ಯ - ಅದನ್ನು startup ನಲ್ಲೇ ತಡೆಯುತ್ತದೆ.

**93. Where is `request_id` generated, and where is it used?**
`core/middleware.py` (per request, into logs and the response header) and `core/errors.py` (into
the error envelope).
*Kannada:* middleware ನಲ್ಲಿ ಸೃಷ್ಟಿ, log ಮತ್ತು error body ಎರಡರಲ್ಲೂ ಬಳಕೆ.

**94. What makes 61 evidence tests fast despite touching the filesystem?**
`tmp_path` per test plus small files; the 10 MB path is simulated with a lowered setting, except
one deliberate test of the real limit.
*Kannada:* ಪ್ರತಿ test ಗೆ ತಾತ್ಕಾಲಿಕ ಫೋಲ್ಡರ್ ಮತ್ತು ಸಣ್ಣ ಫೈಲ್.

**95. Why does `LocalFileStorage.__init__` create the root eagerly?**
So the first upload cannot fail on a missing directory, and the health probe has something real to
test for writability.
*Kannada:* ಮೊದಲ upload ವಿಫಲವಾಗದಂತೆ, ಮತ್ತು health probe ಗೆ ನಿಜವಾದ ಜಾಗ.

**96. How is `file_type` chosen for a ZIP sent as `application/x-zip-compressed`?**
`spec.canonical_mime` — the table's canonical value (`application/zip`), not the client's claim.
*Kannada:* client ಹೇಳಿದ್ದಲ್ಲ, ನಮ್ಮ ಕ್ಯಾನೊನಿಕಲ್ ಮೌಲ್ಯ.

**97. Which single line, if removed, would let someone download another project's file?**
The `can_view` check inside `get_evidence_for_view`. Every read path funnels through it, which is
why it is one function and not three copies.
*Kannada:* ಒಂದೇ ಸಾಲಿನ ಪರಿಶೀಲನೆ - ಎಲ್ಲಾ ಓದುವ ದಾರಿಗಳು ಅದೇ function ಮೂಲಕ.

**98. What does the `evidence` table deliberately NOT contain?**
The bytes, the original path, and any URL. It holds facts *about* the file and one opaque pointer.
*Kannada:* ಫೈಲ್‌ನ ಬೈಟ್‌ಗಳು, path, URL - ಯಾವುದೂ ಇಲ್ಲ.

**99. How does the API behave for `GET /api/v1/evidence/0`?**
`Path(ge=1)` rejects it before any database work — 422 `validation_error`, not 404.
*Kannada:* 0 ಅನ್ನು route ಪರಿಶೀಲನೆಯೇ ತಡೆಯುತ್ತದೆ - 422.

**100. Which part of the codebase is the best example of "fail loudly"?**
`config._reject_unsafe_production_secret` and the SQLite PRAGMA in `db/session.py`: both turn a
silent, production-only bug into an immediate, explainable failure.
*Kannada:* ಎರಡೂ ಸೈಲೆಂಟ್ ದೋಷವನ್ನು ತಕ್ಷಣದ ಸ್ಪಷ್ಟ ವೈಫಲ್ಯವಾಗಿ ಬದಲಾಯಿಸುತ್ತವೆ.

### 7.5 How to describe this project in an interview

> "TransitionProof is a backend for infrastructure-migration readiness. A team creates a project,
> uploads the proof files the migration produced, and the platform will later verify them and
> produce a readiness report where missing evidence is `NOT_VERIFIED`, never `PASS`.
>
> Six phases are built: configuration and probes, the API skeleton with a single error envelope,
> the database layer with Alembic, authentication with Argon2id and revocable JWTs, project
> ownership with a validated five-state lifecycle, and evidence upload with three-layer file
> validation, SHA-256 provenance and a storage abstraction ready for S3. The suite is 209 tests,
> all passing, and the whole thing is 97 files — no frontend yet, and I say that plainly.
>
> The part I would defend in review is the authorisation model: a global role is a ceiling and
> project access is the door, both enforced in the backend, with 404 instead of 403 so ids cannot be
> enumerated. The second part is the evidence pipeline: two stores have to agree, so every failure
> path deletes the file it just wrote, and delete goes row-first.
>
> The best bug story I have is the octet-stream one: every real upload was refused while every unit
> test passed, because PowerShell and curl label everything `application/octet-stream`. I found it
> by running the API, not by trusting the suite."

Then stop talking and let them pick a thread — §7.3 is where the interesting follow-ups live.

---

## 8. Testing evidence (executed, not estimated)

| Command | Result |
|---------|--------|
| `.\.venv\Scripts\python.exe -m pytest -q` | **209 passed in 57.83s** |
| `.\.venv\Scripts\python.exe -m pytest tests\test_evidence.py -q` | **61 passed in 25.66s** |
| `pytest --collect-only -q` | 209 tests collected |
| `.\.venv\Scripts\ruff.exe check .` | All checks passed! |
| `.\.venv\Scripts\alembic.exe check` | No new upgrade operations detected. |
| `.\.venv\Scripts\alembic.exe current` | dc4239208469 (head) |
| `python check_setup.py` | 0 warnings, environment ready |

Per module (collected counts):

```
tests/test_api_v1.py             5      tests/test_probes.py              7
tests/test_auth.py              28      tests/test_project_ownership.py  20
tests/test_db.py                14      tests/test_project_status.py     15
tests/test_docs.py               4      tests/test_projects_api.py       21
tests/test_errors.py             8      tests/test_rbac.py               14
tests/test_evidence.py          61      tests/test_users_admin.py        12
```

Failed: **0**. Skipped: **0**. Frontend tests: **none exist** (no frontend code).
Test database: a `tmp_path` SQLite file per test — never `transitionproof.db`.

---

## 9. What is not built

| Item | Status | Note |
|------|--------|------|
| React UI (every screen) | **NOT IMPLEMENTED** | `frontend/README.md` only |
| Verification engine, drift, risk, scoring | **NOT IMPLEMENTED** | Phases 7–10, deliberately not started |
| PDF/CSV reports | **NOT IMPLEMENTED** | `app/reports/` is an empty package |
| S3 backend | **NOT IMPLEMENTED** | interface ready; implementation is Phase 15 |
| Malware / secret scanning of uploads | **NOT IMPLEMENTED** | format validation only, documented as such |
| Orphan-file reconciliation job | **NOT IMPLEMENTED** | failures are logged, not repaired |
| Terraform, Docker, CI | **NOT IMPLEMENTED** | `infra/terraform/README.md` only |
| OpenAPI description text | **FIXED** | `main.py` now describes the shipped API and all 11 tag groups |

That row was the kind of thing an audit exists to find. It was cosmetic (a docstring shown in
Swagger), and it is listed here rather than quietly fixed, because changing application code was
outside this task's instruction not to modify working code.

---

*End of guide. Generated from the repository at commit `2677c0d`; every command and count above was
executed in this workspace.*

---

## 10. Current state (supersedes §8 and §9)

The tables in §8 and §9 describe the repository as it stood after Phase 6. The project now
goes to Phase 15, so those rows are kept for history and corrected here.

| Item | Then (§8/§9) | Now, verified |
|---|---|---|
| Backend tests | 209 passed | **329 passed**, 0 failed, 0 skipped |
| Frontend tests | none (no frontend) | **44 passed** in 5 files |
| React UI | NOT IMPLEMENTED | 18 pages, `npm run build` succeeds |
| Verification, drift, risk, readiness | NOT IMPLEMENTED | implemented with their own test modules |
| PDF/CSV reports | NOT IMPLEMENTED | three formats, stored bytes + SHA-256 |
| Docker / Terraform / CI | NOT IMPLEMENTED | images build; `terraform validate` + plan, never applied |
| OpenAPI description text | stale ("Phase 4") | **fixed** — API summary plus all 11 tag groups described; no undocumented tags remain |

Phase guides, in order, with the reasoning and the code: `docs/PHASE-11-GUIDE.md` (frontend),
`PHASE-12-GUIDE.md` (audit + reports), `PHASE-13-GUIDE.md` (tests, security, dependencies),
`PHASE-14-GUIDE.md` (Docker/CI, including the three deployment defects found and closed), `PHASE-15-GUIDE.md`
(Terraform/AWS).

Everything from §1 to §7 still applies: phases 1–6 were not rebuilt, only extended.

**Kannada.** §8 ಮತ್ತು §9 ಹಳೆಯ ಸ್ಥಿತಿಯನ್ನು ತೋರಿಸುತ್ತವೆ. ಈಗಿನ ನಿಜವಾದ ಸಂಖ್ಯೆಗಳು ಮೇಲಿನ ಕೋಷ್ಟಕದಲ್ಲಿವೆ:
backend 329, frontend 44, ಮತ್ತು UI, reports, Docker, Terraform ಎಲ್ಲವೂ ಇದೆ.

---

## 11. Update — 1 December 2026

Three things changed after §10 was written. Each is verified; none is projected.

### 11.1 The dependency tree is now clean

`npm audit` and `npm audit --omit=dev` both report **0 vulnerabilities**. Reaching that
needed the major toolchain upgrade the earlier report listed as "known limitation":
Vite 5.4 → **8.4.0**, Vitest 2.1 → **5.1.2**, `@vitejs/plugin-react` 4.7 → **6.3.0**, on
Node v22.23.2. The application's own dependency (React Router) is already on 7.18.7, the
release that fixes the open-redirect advisory.

Proof it still works: `tsc --noEmit` clean, **44/44** frontend tests pass, and
`npm run build` produces `index-*.js` at 625.77 kB in 3.79 s.

### 11.2 PostgreSQL is no longer theoretical

The project had no PostgreSQL driver in `requirements.txt`, so it could not connect to the
database its own deployment path targets. `psycopg[binary]>=3.2,<4.0` is now required, and
`tests/test_postgres_integration.py` runs **11 integration tests** against a real
`postgres:16-alpine` server: connection and driver, Alembic to head, every model table,
foreign keys, unique constraints, rollback semantics, project CRUD over HTTP, evidence
upload, audit rows, report bytes with SHA-256, and readiness assessment persistence.

The first run failed, which is the useful part: a unique-constraint name was 72 bytes and
PostgreSQL truncates at 63, so `alembic upgrade head` created nothing. SQLite has no such
limit, so 329 tests had been passing over an unbuildable schema. Renamed to
`uq_config_snapshots_project_name_side_version`.

Run it with:

```
$env:TP_TEST_POSTGRES_URL = "postgresql+psycopg://tp_test:...@127.0.0.1:55432/tp_test"
python -m pytest tests/test_postgres_integration.py -q    # 11 passed
```

Without the variable the 11 tests are skipped, keeping the default run fast.

### 11.3 Docker is verified end to end

`docker compose build` produces both images; `docker compose up -d --wait` reports
`backend Up (healthy)` and `frontend Up (healthy)` **on the volume created by the previous
release**, which is the upgrade path that first exposed the bug. Through nginx:
`/api/v1/health` → 200 with application / configuration / storage / database all `ok`,
`/` → 200, a deep link → 200, and an unauthenticated `/api/v1/projects` → 401.

### 11.4 Current numbers

| Measure | Value |
|---|---|
| Backend, SQLite | 329 passed (11 PostgreSQL tests skipped by default) |
| Backend, PostgreSQL enabled | 11 passed |
| Frontend | 44 passed |
| npm advisories | 0 (production and development) |
| Python advisories | 0 (`pip-audit`) |
| Terraform | fmt clean, validate success, plan 45 add / 0 / 0, never applied |

**Kannada.** ಮೂರು ಬದಲಾವಣೆ: (1) npm audit ಎರಡೂ ರೀತಿಯಲ್ಲಿ 0 - Vite 8, Vitest 5 ಗೆ ಏರಿಸಿದೆವು;
(2) PostgreSQL ಗೆ ನಿಜವಾದ ಸಂಪರ್ಕ ಮತ್ತು 11 integration test - ಅದರಲ್ಲಿ ಒಂದು deployment blocker
(63 ಅಕ್ಷರ ಮೀರಿದ constraint ಹೆಸರು) ಸಿಕ್ಕಿ ಸರಿಪಡಿಸಲಾಯಿತು; (3) Docker stack ಎರಡೂ container
`healthy` ಆಗಿ ಚಾಲನೆಯಲ್ಲಿದೆ.

---

## 12. Release state — 28 December 2026 (supersedes §10 and §11)

§10 and §11 recorded the repository as it stood after Phases 11–15. This section records what
the repository is on 28 December 2026, after the A–H completion pass. Every number, count and
message in this section was produced by a command run in this workspace on this date; the few
things that could not be run here (a Docker build, a `terraform apply`, a GitHub Actions run)
are named as such and are not presented as verified.

Where a figure here differs from an earlier section, this section is the measured one.

### 12.1 Backend architecture

| Layer | Location | What it owns |
|---|---|---|
| Entry point | `app/main.py` | `create_app()` factory, OpenAPI metadata, `RequestContextMiddleware`, one error envelope |
| Probes | `app/api/probes.py` | `/health`, readiness and liveness outside the versioned prefix |
| API v1 | `app/api/v1/router.py` | One aggregator that mounts ten resource routers |
| Schemas | `app/schemas/` | Pydantic request/response models, separate from ORM models |
| Services | `app/services/` | Business rules: projects, evidence, storage, tokens, users, audit, reports, readiness, risk, configuration, file validation |
| Verification engine | `app/verification/` | Pure rule functions: `rules.py`, `drift.py`, `risks.py`, `readiness.py` |
| Persistence | `app/models/`, `app/db/` | SQLAlchemy 2 models, session factory, dialect-aware column types |
| Config | `app/core/config.py` | One `Settings` object read from environment (and optional `.env`) |
| Cross-cutting | `app/core/` | Security (Argon2id, JWT), errors, middleware, structured logging, time, enums |

Measured API surface, read from the generated OpenAPI document: **46 paths, 58 operations,
11 tag groups** (`audit and reports`, `auth`, `configurations`, `evidence`, `projects`,
`readiness`, `risks`, `service`, `system`, `users`, `verifications`).

Design rules the code enforces, not just documents:

* **One error envelope.** Every failure — validation, auth, not-found, unexpected 500 — leaves
  through the same JSON shape with a stable error code, so the frontend has one branch to write.
* **A rule never returns PASSED because a file exists.** `verification/rules.py` is data plus a
  pure function over bytes; an unparseable file, or one that says nothing about the question,
  is `NEEDS_REVIEW`. A screenshot or a PDF is never pretended to be understood.
* **Readiness is weighted arithmetic with gates.** Ten dimensions, weights summing to 100, four
  levels (90–100 `READY`, 75–89 `CONDITIONALLY_READY`, 50–74 `NEEDS_IMPROVEMENT`, 0–49
  `NOT_READY`); a gate cannot be traded away by another dimension's score.
* **Risks and drift are derived, deterministic rules.** Each stored risk names the rule that
  raised it (`VRF-FAILED`, `EVD-MISSING`, `DRF-CRITICAL`, …); nothing is learned or guessed.
* **Reports are snapshots in three formats.** PDF, CSV and JSON rendered from the stored rows
  once, stored as bytes with their SHA-256. A report quoted next month matches the screen it
  was generated from; reportlab is a declared runtime dependency because rendering is a core
  feature, not an optional extra.
* **Audit recording never breaks the action it describes.** A failed audit insert is logged
  and swallowed; the helper strips anything resembling a token or password before writing.

Persistence is SQLAlchemy 2 on SQLite (development default) or PostgreSQL through `psycopg`
(declared in `requirements.txt` since §11.2). There are **10 Alembic revisions**; on this date
`alembic upgrade head` applied all ten to a fresh database and `alembic check` reported
"No new upgrade operations detected."

The backend test suite is **23 modules, 444 tests** — see §12.11 for the per-module counts and
the executed result.

### 12.2 Frontend architecture

| Concern | Choice (as installed) |
|---|---|
| UI | React 18.3.1, React Router 7.18.7, Recharts 2.12.7 |
| Build | Vite 8.4.0, TypeScript 5.6.2, Tailwind CSS 3.4.13 |
| Unit tests | Vitest 5.1.2, Testing Library, jsdom 31.3.0, `@vitest/coverage-v8` |
| Accessibility | axe-core 4.10.2 driven from the Vitest route sweep |
| Browser tests | Playwright 1.66.1, Microsoft Edge by default, bundled Chromium in CI |

Structure: **18 pages** (`src/pages/*.tsx`) behind **19 route entries** in `src/App.tsx` —
public `/login` and `/register`; protected `/`, `/projects`, `/projects/new`,
`/projects/:id`, `/projects/:id/edit`; ten per-project workspaces (evidence, verifications,
configurations, drifts, risks, remediation, readiness, audit, reports, detail); `/profile`;
admin-only `/admin/users`; and a catch-all not-found route.

Supporting modules: `src/lib/api.ts` is the only place `fetch` is called — it attaches the
bearer token, parses the one error envelope, clears the token and broadcasts
`UNAUTHORIZED_EVENT` on a 401; `src/lib/auth.tsx` holds the `AuthProvider` context;
`src/components/` holds `Layout`, `ProjectNav` and the shared `ui.tsx` primitives
(`Spinner`, form field, status badge, empty state, error panel).

What the tests prove, and what they do not:

* 81 unit tests in 7 files exercise every route at least once and run an **axe-core sweep over
  every page**; the two real accessibility defects that sweep found (an unlabelled status
  filter on Projects, an unlabelled level filter on Risks) were fixed in the application.
* Coverage floors live in `vitest.config.ts` — statements 60, branches 45, functions 45,
  lines 60 — so deleting tests fails the run instead of quietly lowering a number.
* Playwright drives the **production bundle** (`vite build` then `vite preview`), with every
  `/api/v1` request answered by `page.route`: 8 critical journeys and 4 screenshot baselines,
  all green on Windows + Edge on this date.
* The screenshot baselines are platform-specific (Windows + Edge). `visual.spec.ts` skips
  itself elsewhere; the Linux CI job runs the 8 journeys and skips the 4 visual comparisons.
* jsdom applies no CSS layout, so the unit suite cannot see a broken layout — that is exactly
  why the real-browser suite exists. Neither suite hits a live backend.

### 12.3 PostgreSQL concurrency

SQLite serialises writers with a database-wide lock, so a "concurrent" bug cannot be observed
on it. The PostgreSQL suites are therefore a separate, **opt-in** pair of modules that run only
when `TP_TEST_POSTGRES_URL` is set:

| Module | Tests | What it does |
|---|---|---|
| `tests/test_postgres_integration.py` | 11 | Driver and server identity, Alembic to head, every table present, foreign keys and unique constraints enforced, rollback, project CRUD over HTTP, evidence upload, audit rows, report bytes + SHA-256, readiness persistence |
| `tests/test_postgres_concurrency.py` | 13 | Two sessions on **separate connections**, synchronised with `threading.Barrier` |

The concurrency module covers: an uncommitted update or insert invisible to another session;
two writers updating the same project (both commit — last write wins, nothing is lost
silently); updates to different fields; `SELECT … FOR UPDATE NOWAIT` failing while a lock is
held; `FOR UPDATE` blocking until the holder commits; a duplicate-evidence race leaving exactly
one row; a duplicate storage key rejected even for different bytes; a duplicate project-name
race creating one project; rollback discarding only its own work; a lock still available after
a rolled-back holder; two sessions locking rows in the same order and not deadlocking; and the
opposite locking order raising a real deadlock error from the server.

Each run creates a throw-away database named `tp_it_<random>` from the URL's maintenance
database and drops it afterwards; no application database is touched. When the variable is
unset both modules skip, which keeps the default `pytest` run fast.

How this was run on 28 December 2026:

```powershell
# PostgreSQL 16.2 from the pgserver 0.1.4 wheel bundled in the virtual environment,
# started on 127.0.0.1:55432 with role tp_test (LOGIN CREATEDB) and database tp_test.
$env:TP_TEST_POSTGRES_URL = "postgresql+psycopg://tp_test:tp_test_only_pw@127.0.0.1:55432/tp_test"
python -m pytest -q          # 444 passed, 0 skipped
```

The 63-byte constraint-name defect from §11.2 stays fixed: a unique-constraint name longer
than PostgreSQL's identifier limit had silently produced an empty schema on the first
PostgreSQL run.

### 12.4 S3 storage and configuration

Evidence bytes sit behind the `StorageBackend` protocol in `app/services/storage.py`
(`save`, `iter_chunks`, `exists`, `delete`, `check`). Two implementations exist:
`LocalFileStorage` (default) and `S3Storage` (`app/services/s3_storage.py`), selected by
`STORAGE_BACKEND=local|s3`. The evidence service does not know which one answered.

| Property | Behaviour |
|---|---|
| Key layout | `<S3_PREFIX>/<project_id>/<uuid4-hex><extension>` (prefix defaults to `evidence`) |
| Filename safety | The user's filename is never part of a key; a key arriving for read or delete is re-validated (`_checked_key`) and absolute keys, `..`, backslashes, keys outside the prefix and non-normalised keys are refused |
| Size limit | Enforced **before** any upload: the stream is spooled (memory up to 8 MiB, temp file beyond), hashed and size-checked while spooling; an empty file is refused; nothing is stored if a check fails |
| Integrity metadata | Each object carries `sha256`, `size-bytes`, `project-id` as S3 metadata plus a guessed or supplied `Content-Type`; the row stores the same checksum |
| Encryption | No SSE header unless `S3_KMS_KEY_ID` is set; with it the upload requests `aws:kms` with that key id. Without it the bucket's default encryption applies (the Terraform bucket is SSE-KMS encrypted by default) |
| Credentials | Deliberately absent from `Settings`: boto3 resolves `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY`, `~/.aws`, SSO, or the ECS task role. Nothing to leak in a config dump, a log line or the OpenAPI document |
| Access model | No `ACL` argument on upload and no public URLs: objects follow the bucket policy, and every download is streamed through the authorised API endpoint |
| Backend switching | Copies nothing. Rows whose bytes are in the other backend report missing (`storage_missing`, 404 on download). Moving data is an explicit copy job, never a side effect of a config change |
| Failure handling | Missing object → `StorageFailureError` → 404, not a 500. A failed upload or delete is logged with bucket, key and exception class only |
| Health | `check()` calls `HeadBucket`; `GET /api/v1/health` reports the storage component and `describe_storage()` names the backend (`local` or `s3:<bucket>/<prefix>`) without secrets |
| Packaging | boto3 lives in `requirements-s3.txt` (also pulled by `requirements-dev.txt`), imported lazily: a disk-backed deployment carries no AWS SDK, and selecting `s3` without boto3 fails loudly at startup rather than on the first upload |

Configuration is entirely environment: `STORAGE_BACKEND`, `S3_BUCKET` (required when `s3`),
`S3_PREFIX`, `S3_REGION`, `S3_ENDPOINT_URL` (MinIO / LocalStack), `S3_ADDRESSING_STYLE`
(`auto` or `path`), `S3_KMS_KEY_ID`. `Settings` refuses an unknown backend name and refuses
`s3` without a bucket at startup.

In the Terraform stack the ECS task runs with `STORAGE_BACKEND=s3`, `S3_BUCKET`, `S3_REGION`
and `S3_PREFIX=evidence`; its task role is limited to `s3:GetObject`, `s3:PutObject`,
`s3:DeleteObject`, `s3:ListBucket` on that bucket and its objects and `kms:Decrypt` /
`kms:GenerateDataKey` on the project key. The task role has no Secrets Manager permission:
the database URL and signing key are injected by the ECS agent through the execution role
(§12.6). The bucket has versioning enabled, default SSE-KMS with a bucket key, and all four
public-access blocks set.

The S3 backend has **36 tests** against moto's in-process S3 (no AWS account, no bucket, no
credentials): round trip, key layout, metadata and content type, KMS request only when
configured, empty and oversized refusal *before* upload, missing-object behaviour, idempotent
delete, traversal-shaped keys refused, keys outside the prefix refused, bad extensions refused,
startup validation of the backend and bucket, API-level upload/download/delete, the duplicate
upload removing the second object, and switching back reporting the evidence as missing.

### 12.5 Structured logging

`app/core/logging.py` replaces `print()` with four pieces:

1. **Context** — `log_context(...)` opens a per-request scope and `bind_log_context(...)`
   mutates the current context. The context is a mutable dict inside a `ContextVar` on
   purpose: FastAPI runs `def` dependencies in a worker thread that receives a *copy* of the
   context, and only mutation of the shared dict is visible back in the request task. Each
   request therefore logs with its `request_id`, `user_id` and `project_id` on every line
   without each call site passing them.
2. **Filter** — `LogContextFilter` copies those values onto every `LogRecord`, filling a dash
   where a value is unknown.
3. **Formatters** — `TextFormatter` for a terminal and `JsonFormatter` (one JSON object per
   line, parseable by CloudWatch Logs Insights) for a log shipper. Both redact the final
   string, including tracebacks.
4. **Handlers** — stdout and a size-rotating file (`LOG_MAX_BYTES`, `LOG_BACKUP_COUNT`, default
   5 MB × 5 ≈ 30 MB ceiling), plus age-based pruning at startup (`LOG_RETENTION_DAYS`, default
   14; `0` disables). `LOG_TO_FILE=false` gives console-only for containers that ship stdout.

Redaction is the second line of defence, not a licence to log secrets. Passwords in
`key=value` and `key: value` forms, bearer tokens, bare JWTs, AWS access key ids, credentials
inside database URLs, private-key blocks, quoted secrets in dict reprs, and sensitive keys in
`extra` are replaced with `[REDACTED]`; prose that merely contains the word "password" without
a value is left alone. The redactor is idempotent. What never reaches a line: passwords,
password hashes, JWTs, API keys, `Authorization` headers and the contents of uploaded evidence
(evidence lines carry id, size, category and checksum status only).

The request middleware honours an incoming `X-Request-ID` or generates a 12-hex one, echoes it
on the response, and adds `X-Process-Time-ms`. A login failure line carries no user id; an id
from one request never leaks into the next.

**55 logging tests** cover the redaction matrix, context isolation, both formatters, rotation
from settings, pruning (including the boundary and the disabled case), JSON output, and
end-to-end assertions that the request id header is echoed and logged, that an authenticated
request logs the user id, that a project-scoped request logs the project id, and that evidence
content never reaches the log.

In the Terraform stack the task sets `LOG_FORMAT=json` and ships stdout to a CloudWatch log
group; the image creates `/app/logs` owned by the unprivileged user so file logging also works
inside the container.

### 12.6 Terraform infrastructure

Terraform **1.9.8**, AWS provider `~> 5.60`, random provider `~> 3.6`. State is local by
default; `terraform/backend.tf.example` is an S3 + DynamoDB lock template that is never copied
automatically, and no backend block is hard-coded.

| Module | Owns |
|---|---|
| `networking` | VPC, public and private subnets across the AZ list, internet gateway, one NAT gateway (deliberate cost trade-off), route tables and associations |
| `security` | Customer-managed KMS key and three security groups: ALB (HTTPS in), ECS (only from the ALB), RDS (only from ECS), with explicit egress |
| `storage` | Evidence bucket: versioning, default SSE-KMS with bucket key, all four public-access blocks |
| `database` | RDS PostgreSQL 16 subnet group and instance (`db.t4g.micro`, 20→100 GB, encrypted with the project key, not publicly accessible, 7-day backups, deletion protection on, final snapshot kept), random password, Secrets Manager secret holding username / password / host / port / dbname, and a sensitive `database_url` output: the URL-encoded `postgresql+psycopg://…?sslmode=require` URL SQLAlchemy is given |
| `app_secrets` | One CMK-encrypted Secrets Manager secret (`<name>-app`) holding `DATABASE_URL` (from the database module) and `SECRET_KEY` (a 64-character alphanumeric `random_password`). Nothing in it is typed by a human |
| `compute` | ECS cluster, task execution role (plus an inline policy for the one application secret and `kms:Decrypt` on the project key), task role (S3 and KMS only), task definition (Fargate, 512 CPU / 1024 memory) with a `secrets` block injecting `DATABASE_URL` and `SECRET_KEY`, service (2 tasks), ALB with HTTP listener and an HTTPS listener when TLS is configured, target group, CloudWatch log configuration, environment including `STORAGE_BACKEND=s3`, `S3_*`, `LOG_FORMAT=json` |
| `monitoring` | Log group (30-day retention) and three CloudWatch alarms: ALB 5xx, unhealthy hosts, database CPU |
| `ecr` (optional) | Repository and a lifecycle policy, created only when `create_ecr_repository=true` |
| `alerts` (optional) | SNS topic and optional email subscription (`create_alarm_topic`, `alarm_email`); an existing topic ARN wins via `alarm_sns_topic_arn`; an email subscription stays `PendingConfirmation` until a human clicks the link |
| `edge` (optional) | ACM certificate, Route 53 validation record, optional hosted zone (`create_route53_zone` + `route53_zone_name`) |
| `dns` (optional) | The alias record that publishes the load balancer under `domain_name` |

Optional features are driven by `create_ecr_repository`, `domain_name` with either
`certificate_arn` or `route53_zone_id`, or `create_route53_zone` + `route53_zone_name`;
`create_alarm_topic` + `alarm_email` or `alarm_sns_topic_arn`; `container_image` overrides the
image (otherwise the ECR repository when created, otherwise
`ghcr.io/divakar-v-cse/transitionproof-backend:latest`). `offline_plan=true` turns off the
provider's credential check so `plan` runs with placeholder credentials and no AWS account.

Executed on this date with Terraform 1.9.8 on Windows:

| Command | Result |
|---|---|
| `terraform fmt -check -recursive` | exit 0 |
| `terraform init -backend=false -input=false` | providers installed, no backend |
| `terraform validate` | "Success! The configuration is valid." |
| `terraform plan -var-file=ci-plan.tfvars.json` | **49 to add**, 0 change, 0 destroy |
| same + `domain_name`, `create_route53_zone`, `route53_zone_name`, `create_ecr_repository`, `create_alarm_topic`, `alarm_email` | **59 to add**, 0 change, 0 destroy |
| same + `domain_name`, `certificate_arn`, `route53_zone_id` | **51 to add**, 0 change, 0 destroy |
| `terraform show -json plan-default.tfplan` | 49 resource changes; the task definition references `var.app_secret_arn` twice and no longer contains `DATABASE_SECRET_ARN`; the `task_execution_secrets` policy is present |
| `domain_name` alone (no certificate, no zone) | refused by a resource precondition at `modules/edge/main.tf`: "DOMAIN_NAME is set without CERTIFICATE_ARN, so ACM needs a DNS validation record. Set ROUTE53_ZONE_ID … or CREATE_ROUTE53_ZONE=true with ROUTE53_ZONE_NAME." |

**Runtime secrets wiring (fixed 28 December 2026, commit `94a8ff8`).**
The first version of this stack had a real gap: the task ran with
`ENVIRONMENT=production`, but `SECRET_KEY` was not injected at all, and it passed
`DATABASE_SECRET_ARN` as a plain environment variable while the application reads
`DATABASE_URL` — and that secret stores username, password, host, port and dbname as separate
JSON keys that ECS cannot assemble into a URL. A first apply would have created the
infrastructure and started tasks that exit at import. The wiring is now:

* **`modules/app_secrets`** creates `<name>-app`, a Secrets Manager secret encrypted with the
  project's customer-managed KMS key, holding two keys: `DATABASE_URL` (passed in from the
  database module) and `SECRET_KEY` (a 64-character alphanumeric `random_password`, about 380
  bits). The DB credentials secret from §12.6's `database` row is kept for operators and
  rotation; the application never reads it.
* **`modules/database`** composes `DATABASE_URL` once, next to the password and endpoint it
  describes: `postgresql+psycopg://<user>:<password>@<rds address>:<port>/<dbname>?sslmode=require`.
  Every component goes through `urlencode()`, because the generated password deliberately
  contains `# % + ? = : [ ] { }`-style characters that would otherwise terminate the URL's
  userinfo or query. `sslmode=require` makes the driver refuse a plaintext connection; it
  encrypts without pinning the RDS CA (that would need the RDS CA bundle mounted and
  `verify-full`). The output is marked `sensitive`.
* **`modules/compute`** replaces the `DATABASE_SECRET_ARN` variable with `app_secret_arn` and
  uses the ECS container `secrets` block, `valueFrom = "<arn>:DATABASE_URL::"` and
  `"<arn>:SECRET_KEY::"` (empty version field = current version). The ECS agent — not the
  application — resolves them at task start.
* **Roles.** The execution role gains an inline policy `task_execution_secrets`: 
  `secretsmanager:GetSecretValue` on that one secret ARN and `kms:Decrypt` on the project key
  (needed because the secret uses a CMK, not the AWS-managed key). The AWS-managed execution
  policy still covers image pull and logs. The task role loses its
  `secretsmanager:GetSecretValue` statement: the running process never called Secrets Manager,
  so the permission was only standing risk.
* **Names.** `DATABASE_URL` and `SECRET_KEY` are the application's own settings in
  `app/core/config.py`; nothing new was invented on the Python side.

Verified without applying: `fmt` clean, `validate` valid, the three plans above, and a URL
composed exactly as `modules/database` does it — with every special character the password
generator allows — round-trips through SQLAlchemy `make_url` (password intact, driver
`postgresql+psycopg`, query `sslmode=require`) and loads into `Settings(environment=
"production")` without triggering the secret-key or storage guards. What a plan cannot show
is the resolved `container_definitions` (the secret ARN is created in the same run, so the
value is unknown until apply); the first `terraform apply` remains the only proof that ECS
resolves the two secret keys at runtime. The stack is still **never applied**.

### 12.7 CI/CD pipeline

`.github/workflows/ci.yml` triggers on push to `main`, pull requests to `main`, and
`workflow_dispatch`. It declares `permissions: contents: read` at workflow level, one
concurrency group per ref with `cancel-in-progress: true`, and has **six jobs**:

| Job | Runs on | Steps |
|---|---|---|
| `backend` | ubuntu-latest, working-directory `backend` | PostgreSQL 16-alpine service container with health check; Python 3.12 with pip cache; `pip install -r requirements-dev.txt`; `ruff check .`; `alembic upgrade head` then `alembic check`; `python check_setup.py`; `pytest -q --junitxml=test-results.xml` with `TP_TEST_POSTGRES_URL` pointing at the service; uploads the JUnit XML |
| `frontend` | ubuntu-latest, `frontend` | Node 22 with npm cache; `npm ci --no-audit --no-fund`; `npm run lint` (application types); `npm run test:types` (test types); `npm run test:coverage` (thresholds from `vitest.config.ts`); `npm run build`; uploads `coverage/` and `dist/` |
| `e2e` | ubuntu-latest, `frontend` | Node 22; `npm ci`; `npx playwright install --with-deps chromium`; `npx playwright test` with `PLAYWRIGHT_CHANNEL=chromium`; uploads `test-results/` and `playwright-report/` |
| `security` | ubuntu-latest | `pip-audit -r backend/requirements.txt --ignore-vuln CVE-2026-137940`; `npm audit --omit=dev --audit-level=high` in `frontend`; `python scripts/secret_scan.py` |
| `terraform` | ubuntu-latest, `terraform` | `hashicorp/setup-terraform` 1.9.8 (`terraform_wrapper: false`); placeholder AWS environment with metadata disabled; `fmt -check -recursive`; `init -backend=false -input=false`; `validate`; two offline plans (default and all optional features) from `ci-plan.tfvars.json` |
| `docker` | ubuntu-latest, needs `backend` and `frontend` | `docker/setup-buildx-action`, then `docker/build-push-action` for `./backend` and `./frontend` with `push: false` |

Every job is read-only: nothing deploys, pushes an image or needs an AWS credential; the
Terraform job plans with placeholder values and `offline_plan=true`, so no request leaves the
runner.

Validation actually executed on this date:

* `actionlint` 1.7.7 on the workflow: exit 0, no findings.
* YAML parses; jobs evaluate to `backend, frontend, e2e, security, terraform, docker`; event
  keys are `push, pull_request, workflow_dispatch`.
* The workflow has **never run on GitHub** — there is no GitHub authentication in this
  environment (§12.12). Its steps were executed by hand on Windows, not by the runner; the
  Linux-specific parts (`--with-deps chromium`, service containers, buildx) are unverified
  until the first push.

One real defect was found in the hand-run: `check_setup.py` labelled a missing `.env` as
"… MISSING …" and the blocker rule treated any label containing `MISSING` as blocking, so the
"Configuration check" step would have failed on every clean CI checkout (which has no `.env`
by design, only environment variables). The script now excludes the documented warnings (a
missing `.env`, a placeholder secret) explicitly; with environment variables set and no `.env`
it prints "No blocking problems. 1 warning(s)." and exits 0.

### 12.8 Security configuration

| Area | What is in place |
|---|---|
| Passwords | Argon2id (`time_cost=3`, 64 MiB memory, parallelism 4) with per-hash salt; a dummy hash equalises timing for unknown accounts; rehash-on-login when parameters change |
| Tokens | JWT HS256 with `iss` and `aud` checked on every request; 60-minute default lifetime; revoked-token table; inactive users refused |
| Authorisation | A global role is a ceiling and project membership is the door, both enforced in the backend; out-of-scope ids answer 404, not 403, so ids cannot be enumerated |
| Startup guards | Production refuses the placeholder `SECRET_KEY` or any key shorter than 32 characters; an unknown storage backend or `s3` without a bucket refuses to start |
| CORS | Explicit origin list (`CORS_ORIGINS`), localhost:5173 in development |
| Uploads | Three-layer validation (extension, declared type, content signature), 10 MB limit, SHA-256 provenance, filename never used as a path, key re-validated on every read/delete |
| Frontend container | `nginxinc/nginx-unprivileged:1.27-alpine`, port 8080, security headers `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, proxies only `/api/`, 12 MB body cap, SPA fallback |
| Backend container | Multi-stage wheel build, runtime as uid 10001, `/app/logs` and `/data/storage` owned by that user, healthcheck, migrations run before uvicorn in the image CMD |
| Secret hygiene | `.env` and variants ignored, `*.pem`/`*.key` ignored, Terraform state and tfvars ignored, only `.env.example` committed; no credential in code, Terraform or CI |

Audit results on this date, with the commands that produced them:

| Check | Result |
|---|---|
| `python scripts/secret_scan.py` | "Secret scan clean: 242 tracked files checked, 76 skipped", exit 0 — the one shape that looked like a credential (`modules/database/main.tf`, the composed URL) carries an explicit `secret-scan: ignore` with its reason: it holds only HCL interpolations |
| `pip-audit -r backend/requirements.txt` | 1 advisory: **pillow 13.0.0, CVE-2026-137940**, no fixed version published |
| `pip-audit … --ignore-vuln CVE-2026-137940` | "No known vulnerabilities found, 1 ignored", exit 0 |
| `pip-audit -r backend/requirements-dev.txt` | only pillow CVE-2026-137940 (after `pytest` was raised to `>=9.0.3` for PYSEC-2026-1845); the dev requirements are not installed in the runtime image |
| `npm audit` / `npm audit --omit=dev` | 0 vulnerabilities in both |

**Pillow CVE-2026-137940 reviewed, accepted, pinned as an exception.** The advisory is an
integer overflow in Pillow's `ImageMath` divide/modulo operators: `INT32_MIN / -1` (or `% -1`)
overflows and raises a hardware divide exception, reachable from a crafted mode-`I` TIFF
passed to `ImageMath`. Pillow enters this project only as a dependency of reportlab, which uses
it to embed images in PDFs. This application renders reports from text and tables
(`Paragraph`, `Table`, `SimpleDocTemplate`) and never imports PIL, never calls `ImageMath` and
never accepts an image for report rendering, so the vulnerable path is not reachable through
the API. With no fixed release available, the advisory is ignored **by id, in one place, with
this reasoning written next to it** in `.github/workflows/ci.yml`; any new advisory still
fails the job. The exception should be removed as soon as a fixed Pillow ships.

The scanner is deliberately high-signal rather than exhaustive: AWS key ids and secret
assignments, PEM private-key blocks, JWTs, `scheme://user:password@host` URLs, long
`password`/`secret`/`token`/`api_key` literals and GitHub tokens, scanned over files git
tracks. Paths that are *supposed* to hold fake credentials (tests, docs/`*.md`,
`.env.example`, workflows, requirements files) are skipped by an explicit list in the script,
and a line can opt out only with `secret-scan: ignore` plus a reason. That trade-off means a
real secret pasted into a Markdown file would not be flagged — the reason the list is visible
code rather than a config nobody reads.

Residual risks, stated rather than smoothed over: the SPA keeps its bearer token in
`localStorage` (no refresh-token rotation; a CSP is not set on the nginx responses); the login
endpoint has no rate limiter (Argon2 cost is the only throttle); HSTS is not sent by nginx
because TLS terminates at the load balancer; there is no Dependabot configuration, so
advisory detection depends on the CI audit jobs running; and branch protection on GitHub
could not be inspected without authentication.

### 12.9 Local development and deployment

Prerequisites: Python 3.12, Node 22 and npm; Microsoft Edge for the PDF builder and the default
Playwright channel (Playwright's own Chromium also works); Docker only for the container path;
PostgreSQL only for the concurrency suites (a PostgreSQL 16 server, local or containerised).

Backend, from the repository root in PowerShell:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Copy-Item ..\.env.example ..\.env          # edit it: generate a real SECRET_KEY
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

`Settings` reads `<repo>/.env` first and `backend/.env` second, then real environment
variables; relative `STORAGE_DIR` and `LOG_DIR` resolve against `backend/`, never the current
directory. Swagger UI is at `http://127.0.0.1:8000/docs`, health at `/api/v1/health`.
`AUTO_CREATE_TABLES=true` is a development convenience; production sets it false and lets
`alembic upgrade head` own the schema (the container CMD already does).

Frontend, in a second terminal:

```powershell
cd frontend
npm ci
npm run dev          # http://localhost:5173, proxies /api/v1 to VITE_PROXY_TARGET
```

Frontend environment: `VITE_API_BASE=/api/v1` and `VITE_PROXY_TARGET=http://127.0.0.1:8000`
(see `frontend/.env.example`). Production build: `npm run build` (type check, then Vite);
the nginx image serves `dist/` and proxies `/api/` to the `backend` service.

Containers:

```powershell
# from the repository root, with SECRET_KEY set in .env (32+ characters, not the placeholder)
docker compose build
docker compose up -d --wait
# API http://localhost:8000/api/v1/health, UI http://localhost:8080
```

Compose runs the backend with `ENVIRONMENT=production`, `DATABASE_URL=sqlite:////data/storage/
transitionproof.db` and `STORAGE_DIR=/data/storage` on the named volume `tp-data`; the database
lives under `/data/storage` because that directory is created by the image and owned by
uid 10001 in volumes from earlier releases too. The frontend waits for the backend to be
healthy. Docker is **not installed in this verification environment**, so the images were not
rebuilt on 28 December 2026; the compose verification in §11.3 is the last executed evidence.

Deployment path: build and push the two images to a registry, point `container_image` (or
`create_ecr_repository`) at the backend image, and let the Terraform stack run it on ECS
Fargate behind the ALB, with RDS PostgreSQL and the S3 bucket — after closing the two wiring
gaps in §12.6. The GitHub Actions workflow builds both images but never pushes and never
deploys.

### 12.10 Environment variables

| Variable | Default | Notes |
|---|---|---|
| `APP_NAME` | `TransitionProof` | Shown in OpenAPI and logs |
| `ENVIRONMENT` | `development` | `production` activates the secret-key guard and disables nothing else implicitly |
| `DEBUG` | `true` | |
| `LOG_LEVEL` | `INFO` | Unknown values fall back to INFO |
| `LOG_FORMAT` | `text` | `json` for CloudWatch/Loki; unknown falls back to text |
| `LOG_DIR` | `./logs` | Relative to `backend/` |
| `LOG_TO_FILE` | `true` | `false` = console only |
| `LOG_MAX_BYTES` | `5242880` | Per-file rotation size |
| `LOG_BACKUP_COUNT` | `5` | Rotated files kept |
| `LOG_RETENTION_DAYS` | `14` | Pruned at startup; `0` disables |
| `API_V1_PREFIX` | `/api/v1` | |
| `CORS_ORIGINS` | `["http://localhost:5173","http://127.0.0.1:5173"]` | JSON list |
| `DATABASE_URL` | `sqlite:///./transitionproof.db` | PostgreSQL: `postgresql+psycopg://user:pass@host:5432/db` |
| `AUTO_CREATE_TABLES` | `true` | Must be `false` in production, where Alembic owns the schema |
| `SQL_ECHO` | `false` | Logs every statement |
| `SECRET_KEY` | dev placeholder | Production refuses the placeholder or anything shorter than 32 characters |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | |
| `STORAGE_BACKEND` | `local` | `local` or `s3`; anything else refuses to start |
| `STORAGE_DIR` | `./storage` | Relative to `backend/` |
| `MAX_UPLOAD_SIZE_MB` | `10` | Enforced before bytes are stored |
| `S3_BUCKET` | empty | Required when `STORAGE_BACKEND=s3` |
| `S3_PREFIX` | `evidence` | Key prefix |
| `S3_REGION` | `ap-south-1` | |
| `S3_ENDPOINT_URL` | empty | For MinIO/LocalStack; empty = real AWS |
| `S3_ADDRESSING_STYLE` | `auto` | `path` for MinIO typically |
| `S3_KMS_KEY_ID` | empty | Empty = bucket default encryption |

Fixed (not exposed as settings): `JWT_ALGORITHM=HS256`, `JWT_ISSUER=transitionproof`,
`JWT_AUDIENCE=transitionproof-api`. AWS credentials are never settings — boto3's own chain
resolves them.

In the ECS task (`ENVIRONMENT=production`) two of these are not plain environment entries:
`DATABASE_URL` and `SECRET_KEY` are injected from the `<name>-app` Secrets Manager secret
through the container `secrets` block (§12.6); the task also sets `STORAGE_BACKEND=s3`,
`S3_BUCKET`, `S3_REGION`, `S3_PREFIX=evidence` and `LOG_FORMAT=json` as ordinary values.

Frontend (`frontend/.env`): `VITE_API_BASE` (default `/api/v1`), `VITE_PROXY_TARGET`
(dev proxy target only). Test-only switches: `TP_TEST_POSTGRES_URL` (enables the 24 PostgreSQL
tests), `PLAYWRIGHT_CHANNEL` (`msedge` default, `chromium` in CI).

### 12.11 Testing and troubleshooting

Commands executed on 28 December 2026 in this workspace:

| Command | Result |
|---|---|
| `python -m pytest -q` (backend, `TP_TEST_POSTGRES_URL` set) | **444 passed, 0 failed, 0 skipped** — 253.40 s on pytest 8.4.2 and again 265.01 s on pytest 9.2.0 after the dev-dependency bump; the standalone run earlier in the day took 170.36 s |
| `python -m ruff check .` (backend) and `ruff check scripts` | All checks passed |
| `python -m alembic upgrade head` / `alembic check` (fresh SQLite) | 10 revisions applied; "No new upgrade operations detected." |
| `python check_setup.py` (env vars set, no `.env`) | "No blocking problems. 1 warning(s)." exit 0 |
| `npm run test:coverage` (frontend) | **81 passed** in 7 files; statements **61.29 %** (559/912), branches **47.40 %** (374/789), functions **45.84 %** (127/277), lines **62.79 %** (508/809) — above the 60/45/45/60 floors. A few async paths are timing-dependent, so these move by a fraction of a percent between runs (the first pass on this date read 61.18 / 47.27 / 45.84 / 62.66) |
| `npm run lint` and `npm run test:types` | clean (application and test TypeScript projects) |
| `npm run build` | `index-Bbq4lNYB.js` 625.87 kB (gzip 175.64 kB), CSS 20.63 kB, built in 1.03 s; chunk-size warning over 500 kB |
| `npx playwright test` | **12 passed** (8 journeys + 4 visual baselines) in 12.7 s on Windows + Edge |
| `terraform fmt -check -recursive`, `validate`, plans | see §12.6 (49 / 59 / 51 to add; precondition refusal) |
| `actionlint` 1.7.7 | exit 0 |
| `python scripts/secret_scan.py` | clean, exit 0 |
| `pip-audit -r backend/requirements.txt` | one advisory (Pillow), no fix; with the pinned ignore: 0 unignored, exit 0 |
| `npm audit` / `npm audit --omit=dev` | 0 vulnerabilities |

Backend tests per module (collected count; every one of them passed in the run above):

```
tests/test_api_v1.py                      5    tests/test_probes.py                     7
tests/test_audit_coverage.py              7    tests/test_project_ownership.py         20
tests/test_auth.py                       28    tests/test_project_status.py            15
tests/test_db.py                         14    tests/test_projects_api.py              21
tests/test_docs.py                        4    tests/test_rbac.py                      14
tests/test_drift.py                      20    tests/test_readiness.py                 24
tests/test_errors.py                      8    tests/test_reports.py                  12
tests/test_evidence.py                   61    tests/test_risks.py                    27
tests/test_intelligence_integration.py    5    tests/test_s3_storage.py               36
tests/test_logging.py                    55    tests/test_users_admin.py               12
tests/test_postgres_concurrency.py       13    tests/test_verifications.py            25
tests/test_postgres_integration.py       11
```

The 1075 warnings in that run are deprecation notices from third-party libraries plus
`InsecureKeyLengthWarning` from the deliberately short **test** signing key used inside
`conftest.py`; the production guard rejects anything under 32 characters, and the CI secret is
longer.

What was **not** run here, and is not claimed: a Docker build (no Docker CLI on this machine),
a GitHub Actions execution (no GitHub authentication), a `terraform apply` (never run by
design), and any browser other than Edge on Windows.

Troubleshooting the failures this project has actually produced:

| Symptom | Cause | Fix |
|---|---|---|
| `test_postgres_*.py` shows as skipped | `TP_TEST_POSTGRES_URL` unset — by design | Set it to a PostgreSQL URL whose role may create databases |
| `FATAL: role "tp_test" does not exist` | Role not created in the server you pointed at | Create the role and database, or point the URL at an existing superuser/maintenance database |
| `Connection refused` on 55432 | The local PostgreSQL process stopped (for example when its parent shell was killed) | Start it again detached; check the listening port before running pytest |
| `STORAGE_BACKEND=s3 requires S3_BUCKET to be set` | `s3` selected without a bucket | Set `S3_BUCKET`; `Settings` refuses to start otherwise |
| `StorageNotInstalledError` on first upload | boto3 not installed | `pip install -r requirements-s3.txt` |
| `STORAGE_BACKEND='s4' is not supported` | Typo in the backend name | Use `local` or `s3` |
| Download answers 404 `storage_missing` after switching backends | Bytes live in the other backend; switching copies nothing | Copy the objects deliberately, or switch back |
| `PermissionError: '/app/logs'` in a container | Log directory missing or not owned by uid 10001 | The shipped image creates it; a custom image must too |
| `unable to open database file` in compose | SQLite file placed outside the image-owned directory | Keep it under `/data/storage` as compose does |
| `SECRET_KEY is still the development placeholder` at startup | `ENVIRONMENT=production` with the placeholder | Generate a 48-byte random key and inject it as `SECRET_KEY` |
| Visual Playwright tests are skipped | Baselines are Windows + Edge; the spec skips elsewhere | Run on Windows + Edge, or accept the skip on Linux |
| Playwright: browser not found | No Edge on the machine | `npx playwright install chromium` and set `PLAYWRIGHT_CHANNEL=chromium` |
| `check_setup.py` exits 1 with `.env file MISSING` | No `.env` in a clean checkout | Fixed in this pass: it is now a warning; environment variables are enough |
| `scripts/build_guide_pdf.py` ruff PLW1510 | `subprocess.run` without an explicit `check=` | Fixed: `check=False` with the reason — success is decided by the PDF existing, and stderr is surfaced in the error |
| Pillow CVE-2026-137940 fails the audit | No fixed release | Pinned, documented ignore in CI until a fix ships |

### 12.12 Verification log and document status

* This guide and `TRANSITIONPROOF_COMPLETE_PROJECT_GUIDE.pdf` were regenerated from
  `docs/TRANSITIONPROOF-COMPLETE-GUIDE.md` with `scripts/build_guide_pdf.py` (Markdown → styled
  HTML → headless Microsoft Edge → PDF) on 28 December 2026; the PDF text was extracted again
  and compared with the Markdown.
* Fixes made during this pass: `scripts/build_guide_pdf.py` (PLW1510, explicit `check=False`);
  `backend/check_setup.py` (missing `.env` no longer blocks a clean checkout); this section.
* Second pass, same date: the Terraform ECS secrets gap described in §12.6 was closed in
  commit `94a8ff8` — `app_secrets` module, composed and URL-encoded `DATABASE_URL` with
  `sslmode=require`, ECS `secrets` injection of `DATABASE_URL` and `SECRET_KEY`, execution-role
  policy for the one secret plus `kms:Decrypt`, task role reduced to S3 and KMS. Plans moved
  from 45 / 55 / 47 to 49 / 59 / 51 to add. `markdown` is now declared in
  `backend/requirements-dev.txt` because the documented PDF build needs it, and `pytest` in
  the same file is raised to `>=9.0.3,<10.0` — the first release fixing PYSEC-2026-1845
  (predictable `/tmp/pytest-of-<user>` directories on UNIX, a local test-host issue; the
  runtime image never installs pytest). The full suite was re-run under pytest 9.2.0: 444
  passed. `pip-audit -r requirements-dev.txt` now reports only the accepted Pillow advisory.
  Still never applied.
* Phases on this date: A (PostgreSQL concurrency tests), B (S3 backend), D (structured
  logging) were already committed; C was completed (coverage gate, route smoke tests, axe
  sweep, Playwright journeys and baselines); E was completed (optional edge/ECR/alerts/DNS
  modules); F (the workflow rewrite, secret scanner and CI tfvars) is commit `472e164`; G
  (this section, the regenerated PDF and the two script fixes) is the commit that adds this
  text; H is the regression and release review reported in §12.11 and §12.6.
* Not committed, not claimed: a push to GitHub, a Docker build, a workflow run, a
  `terraform apply`.

**Kannada.** ಇದು 28 ಡಿಸೆಂಬರ್ 2026 ರ ನಿಜವಾದ ಸ್ಥಿತಿ. Backend 444 test, frontend 81 test, E2E 12
test — ಎಲ್ಲವೂ pass. S3 storage, structured logging, PostgreSQL concurrency test, ಆರು CI jobs,
ಮತ್ತು ಐಚ್ಛಿಕ Terraform features ಸೇರಿವೆ. Terraform ಇನ್ನೂ apply ಮಾಡಿಲ್ಲ; ECS secrets wiring
ಸರಿಪಡಿಸಲಾಗಿದೆ (§12.6). Docker ಈ ಯಂತ್ರದಲ್ಲಿ ಇಲ್ಲ, GitHub push ಇನ್ನೂ ಆಗಿಲ್ಲ. ಈ ದಾಖಲೆ ಮತ್ತು PDF
ಇದೇ Markdown ನಿಂದ ಮಾಡಲಾಗಿದೆ.

---

## 13. Phase H — CI results, deployment prerequisites and rollback (28 December 2026)

§12 recorded the code, the local tests and the plan-only Terraform review. This section adds
what happened when the nine commits were pushed: the six-job workflow ran on GitHub for the
first time, and it passed. Everything in §13.2 and §13.3 about GitHub is read from the
GitHub API for that run (run number 8, id `52267827795`); nothing here is projected.

### 13.1 Repository state at review time

| Check | Result |
|---|---|
| Branch | `main`, tracking `origin/main` |
| Local HEAD | `9fb98c24ac00757ad7be0f8f057bb8964d91d41e` |
| `origin/main` after `git fetch origin` | the same commit |
| Working tree | clean; no untracked, staged or unstaged changes |
| History | preserved; the push was a fast-forward, no `--force` or `--force-with-lease` |

### 13.2 GitHub Actions — the first real run

Run: [#8 · CI · 52267827795](https://github.com/Divakar-v-cse/TransitionProof/actions/runs/52267827795),
triggered by the push of `9fb98c2` to `main`, 28 December 2026 09:37:59 UTC → 09:41:13 UTC
(3 min 14 s). **Conclusion: success.** Workflow `CI`, run number 8.

| Job | Conclusion | Duration (UTC) | Evidence |
|---|---|---|---|
| Security (dependency audit and secret scan) | success | 35 s (09:38:13 → 09:38:48) | [job 161637095144](https://github.com/Divakar-v-cse/TransitionProof/actions/runs/52267827795/job/161637095144) |
| Backend (lint, migrate, test) | success | 1 m 47 s (09:38:14 → 09:40:01) | [job 161637095283](https://github.com/Divakar-v-cse/TransitionProof/actions/runs/52267827795/job/161637095283) |
| Terraform (fmt, validate, plan) | success | 17 s (09:38:07 → 09:38:24) | [job 161637095440](https://github.com/Divakar-v-cse/TransitionProof/actions/runs/52267827795/job/161637095440) |
| Frontend (types, tests with coverage, build) | success | 22 s (09:38:06 → 09:38:28) | [job 161637095542](https://github.com/Divakar-v-cse/TransitionProof/actions/runs/52267827795/job/161637095542) |
| End-to-end (Playwright journeys) | success | 37 s (09:38:06 → 09:38:43) | [job 161637095664](https://github.com/Divakar-v-cse/TransitionProof/actions/runs/52267827795/job/161637095664) |
| Docker images build | success | 1 m 05 s (09:40:08 → 09:41:13) | [job 161638175449](https://github.com/Divakar-v-cse/TransitionProof/actions/runs/52267827795/job/161638175449) |

Artifacts attached to the run: `backend-test-results` (8.5 kB JUnit XML),
`frontend-coverage` (175 kB), `frontend-dist` (179 kB), and the two buildx build-record
artifacts `Divakar-v-cse~TransitionProof~BW6VMB.dockerbuild` /
`~U7PH2Q.dockerbuild`. Job logs are not downloadable without repository admin rights, so
per-test counts in CI are confirmed by job conclusion and artifact presence, not by log
text; the local counts remain 444 backend, 81 frontend unit, 12 Playwright.

What was reviewed in `.github/workflows/ci.yml`:

* **Triggers** — `push` to `main`, `pull_request` to `main`, `workflow_dispatch`. A pull
  request runs the same six jobs without any write permission.
* **Permissions** — workflow-level `permissions: contents: read` only. No job asks for more.
  No repository secret, AWS credential or registry login is used by any job.
* **Concurrency** — group `ci-${{ github.ref }}`, `cancel-in-progress: true`: a new push
  supersedes a still-running run on the same ref.
* **Dependencies** — only `docker` declares `needs: [backend, frontend]`; the other five are
  independent and ran in parallel (five jobs started within 09:38:06–09:38:14). Docker waits
  for the two jobs whose outputs it would ship, and still builds with `push: false`.
* **Caching** — `actions/setup-python@v5` with `cache: pip` keyed on
  `backend/requirements-dev.txt`; `actions/setup-node@v4` with `cache: npm` keyed on
  `frontend/package-lock.json` in the frontend, e2e and security jobs. The Docker job uses
  no explicit buildx cache: both images were built from scratch in 65 s total.
* **PostgreSQL** — the backend job starts a `postgres:16-alpine` service container with
  `pg_isready` health checks every 5 s (10 retries) and sets
  `TP_TEST_POSTGRES_URL=postgresql+psycopg://postgres:postgres@127.0.0.1:5432/postgres`, so the
  24 PostgreSQL tests (13 concurrency + 11 integration) really execute on every push rather
  than skipping.
* **Artifacts** — JUnit XML from pytest, coverage and the production bundle from the
  frontend; the Playwright report path is described below.
* **Overlap** — backend and frontend jobs run on separate runners; the 1 m 47 s backend job
  is the critical path. The Docker job is the only one that starts late, by design.

Two findings from the run, both real:

1. **Playwright artifact annotation (warning, now fixed).** The e2e job's
   `Upload Playwright report` step reported "No files were found with the provided path:
   frontend/test-results frontend/playwright-report. No artifacts will be uploaded." The
   cause: `frontend/playwright.config.ts` configured only the `list` reporter, so a passing
   run wrote neither directory (screenshots and traces are kept only on failure). The config
   now also uses Playwright's `html` reporter with `open: "never"` and output folder
   `playwright-report` (already in `.gitignore`), and a local re-run produced
   `playwright-report/index.html` while still passing 12/12. The next run of the workflow
   will attach that report; the annotation is expected to disappear. This run's e2e job is
   still a success; only the artifact was missing.
2. **Node 20 deprecation notices (informational).** `actions/checkout@v4`,
   `actions/setup-node@v4`, `actions/setup-python@v5`, `actions/upload-artifact@v4` and
   `hashicorp/setup-terraform@v3` target Node 20 and GitHub currently forces them onto
   Node 24. They ran successfully. Bumping the action majors is a separate, deliberate
   change (each needs its changelog read), not something to fold into this phase.

History, for honesty: seven earlier runs on this repository (29 November and 1 December 2026)
belong to the previous two-job workflow and show `failure` — the backend job failed at the
`Lint` step in those snapshots. They are not runs of this workflow. Run #8 is the first
execution of the six-job pipeline and the first green CI run on `main`.

**Second run — both fixes verified.** Commit `4a3a28d` (the Phase H commit: Playwright HTML
reporter, boto3 in the backend image, this section) was pushed at 09:47 UTC and run #9,
[id `52269316516`](https://github.com/Divakar-v-cse/TransitionProof/actions/runs/52269316516),
completed with **all six jobs successful** again (28 December 2026 09:47:14 → 09:50:36 UTC):

| Job | Conclusion | Duration | What it proves |
|---|---|---|---|
| Security (dependency audit and secret scan) | success | 19 s | audits and secret scan still clean |
| Backend (lint, migrate, test) | success | 1 m 50 s | lint, migrations, check_setup and the 444-test suite with PostgreSQL on the new commit |
| Terraform (fmt, validate, plan) | success | 17 s | fmt, init, validate and both offline plans |
| Frontend (types, tests with coverage, build) | success | 28 s | both type checks, coverage thresholds, build |
| End-to-end (Playwright journeys) | success | 43 s | the eight journeys, and the `Upload Playwright report` step succeeded; the `playwright-report` artifact (195 KB) is attached |
| Docker images build | success | 1 m 07 s | the backend image **with boto3** built (step 09:49:43 → 09:50:11) and the frontend image built |

Run #9 has six artifacts: `playwright-report` (195 KB), `backend-test-results` (8.28 KB),
`frontend-coverage` (170 KB), `frontend-dist` (175 KB) and the two buildx build records. Its
only annotations are the five Node 20 deprecation notices — the "No files were found"
warning is gone. The e2e job's steps, read from the GitHub API, list `Journeys` and
`Upload Playwright report` both as success.

### 13.3 Docker verification

**On GitHub's runner it is proven; on this machine it is not.** The `Docker images build` job
succeeded on `ubuntu-latest` (buildx, `docker/build-push-action@v6`, `push: false`) and built
both images; the evidence is the job result above plus the two buildx build-record artifacts.
That is CI evidence, not a local build.

On the development machine Docker is not installed (`docker` is not on `PATH`; no Docker
Desktop or `C:\Program Files\Docker`), so no image was built or run here in Phase H and no
local Docker claim is made. The last local compose evidence is §11.3 (29 November 2026).

What the Dockerfiles contain, read on this date:

* `backend/Dockerfile` — two stages on `python:3.12-slim`: a builder that installs
  `build-essential` and wheels `requirements.txt` **and `requirements-s3.txt`** into
  `/wheels`, and a runtime that installs from those wheels with `--no-index`. It creates user/group `app` (uid/gid 10001),
  creates `/app/logs` and `/data/storage` owned by that user, declares `VOLUME ["/data"]`,
  runs as `USER app`, exposes 8000, has a `HEALTHCHECK` against `/api/v1/health`, and its
  `CMD` is `python -m alembic upgrade head && exec python -m uvicorn app.main:app --host
  0.0.0.0 --port 8000`. boto3 is in the image because the Terraform task runs
  `STORAGE_BACKEND=s3` (finding and fix below).
* `frontend/Dockerfile` — `node:22-alpine` builder runs `npm ci` against the committed lockfile
  and `npm run build`; runtime is `nginxinc/nginx-unprivileged:1.27-alpine` with
  `frontend/nginx.conf`, static files on 8080 and a `HEALTHCHECK` using `wget`.
* `docker-compose.yml` — `backend` (build `./backend`, `tp-data` volume, healthcheck) and
  `frontend` (build `./frontend`, published port, depends on backend being healthy).

**Third finding, fixed in this phase: the image did not contain boto3.** Reading the
Dockerfile against the Terraform task definition showed a mismatch: ECS starts the container
with `STORAGE_BACKEND=s3`, but `backend/Dockerfile` installed only `requirements.txt`, and
boto3 lives in `requirements-s3.txt`. The task would have started, imported the storage
factory and exited with "STORAGE_BACKEND=s3 needs boto3. Install the optional extra: pip
install -r requirements-s3.txt" — after a successful apply. The failure path was reproduced
locally by blocking the boto3 import in a fresh interpreter and calling `get_storage()`:
`StorageNotInstalledError` with exactly that message. The Dockerfile now wheels and installs
`requirements.txt` **and** `requirements-s3.txt` in both stages (a few MB more in the image;
nothing else changes). The wheel resolution for the combined pair was checked locally with
`pip wheel -r requirements.txt -r requirements-s3.txt` (44 wheels, including boto3 1.45.8,
botocore 1.45.8, reportlab 4.5.1, psycopg-binary 3.3.11). The rebuilt image was verified by
run #9 of the `Docker images build` job, where `Build backend image` succeeded on the commit
that adds boto3 (step 09:49:43 → 09:50:11 UTC); Docker is not installed here, so that build
is the only image-build evidence for the change.

Exact commands to run where Docker is available (from the repository root):

```powershell
docker version
docker compose build
docker compose up --detach --wait
docker compose ps
curl.exe -fsS http://localhost:8080/            # frontend through nginx
curl.exe -fsS http://localhost:8080/api/v1/health
docker compose logs backend --tail 50
docker compose down                               # keep the named volume
docker compose down --volumes                     # remove the demo database too
```

A green `docker build` is not a substitute for `docker compose up --wait` reporting both
containers healthy; both remain to be observed on a Docker-capable machine.

### 13.4 Security and dependency review (Phase H)

| Check | Result on this date |
|---|---|
| `pip-audit -r backend/requirements.txt` | 1 advisory: pillow 13.0.0 **CVE-2026-137940**, no fix; with `--ignore-vuln CVE-2026-137940`: "No known vulnerabilities found, 1 ignored" |
| `pip-audit -r backend/requirements-dev.txt` | only the same pillow advisory since pytest was raised to `>=9.0.3` (PYSEC-2026-1845) |
| `npm audit` / `npm audit --omit=dev --audit-level=high` | 0 vulnerabilities both; the CI job audits production dependencies only |
| `python scripts/secret_scan.py` | clean, 242 tracked files, 76 skipped, exit 0 |
| Lockfiles | `frontend/package-lock.json` lockfileVersion 3, committed, `npm ci` used in three CI jobs and the frontend image; `backend/requirements*.txt` pinned with upper bounds |
| Committed credentials | none: no `.env`, AWS key, GitHub token or private key in tracked files or history; test fixtures use obvious placeholders |
| CI dependency in the workflow | `pip-audit` is installed unpinned in the security job (latest at run time); pinning it is a reasonable follow-up, not a vulnerability |

* **Pillow exception** — still one pinned ignore in the workflow
  (`--ignore-vuln CVE-2026-137940`) with the reachability reasoning in a comment above it:
  the advisory needs `ImageMath` division/modulo on a crafted mode-`I` TIFF; the API renders
  report-lab text and tables and never imports PIL. Any new advisory fails the job.
* **ECS Secrets Manager** — fixed in `94a8ff8`: `<name>-app` secret (CMK-encrypted) with
  `DATABASE_URL` and `SECRET_KEY`, injected through the container `secrets` block using
  `:DATABASE_URL::` / `:SECRET_KEY::`. The execution role reads only that secret ARN
  (`secretsmanager:GetSecretValue`) and decrypts only the project key (`kms:Decrypt`); the
  task role keeps S3 and KMS permissions and nothing in Secrets Manager.
* **IAM least privilege** — task role: Get/Put/Delete/List on the evidence bucket and its
  objects, Decrypt/GenerateDataKey on the project key. Execution role: AWS-managed ECS
  policy (image pull, logs) plus the one inline secrets policy. Nothing grants `*` on `*`.
* **Database** — RDS not publicly accessible, storage encrypted with the CMK, dedicated
  security group reachable only from the task group, URL carries `sslmode=require` (§13.10
  notes it does not pin the RDS CA).

### 13.5 Terraform review (Phase H)

Re-validated on this date with Terraform 1.9.8: `fmt -check -recursive` exit 0, `validate`
"Success!", offline plans **49** (default), **59** (all optional features: certificate +
Route 53 zone, ECR, SNS topic with email), **51** (supplied certificate + existing zone),
and `domain_name` alone still refused by the precondition. `terraform show -json` on the
default plan: 49 resource changes, task definition references `var.app_secret_arn` twice,
execution-secrets inline policy present, no `DATABASE_SECRET_ARN` anywhere.

* **Optional modules** — `ecr` (repository, immutable tags, scan on push, lifecycle policy),
  `edge` (ACM certificate, Route 53 validation record, optional hosted zone), `dns` (alias
  record to the ALB), `alerts` (SNS topic, optional email subscription), `monitoring` (log
  group, three alarms). Each is driven by variables that default to off; the plans above
  prove both the off and on paths parse and plan.
* **Remote state** — `terraform/backend.tf.example` is an S3 backend with a DynamoDB state
  lock table; it is an example (not active), so the default `init` stays local and CI stays
  credential-free. Copy, rename and fill it before a real apply.
* **Networking / connectivity** — Fargate tasks in private subnets, no public IP; ALB in
  public subnets; task group accepts only from the ALB group; RDS accepts only from the task
  group; one NAT gateway for egress (image pull is via the ECR/registry path, CloudWatch
  logs via the log group).
* **Health checks** — target group checks `/api/v1/health` (HTTP 200, 30 s interval), the
  container's own Docker `HEALTHCHECK` hits the same path, the ECS service has the
  deployment circuit breaker on with rollback.
* **Secret injection** — reviewed in §12.6 and re-checked in the plan JSON here; the only
  thing a plan cannot show is the resolved `container_definitions`, because the secret ARN
  is created in the same run. First apply remains the runtime proof. **Nothing was applied.**

### 13.6 Deployment prerequisites (first staging deployment)

| Item | Requirement |
|---|---|
| Tools | Terraform 1.9.8, AWS CLI v2, Docker (only to build/push the backend image), Git |
| AWS identity | an account and a principal allowed to create VPC, EC2 (NAT), ELB, ECS, ECR, RDS, Secrets Manager, KMS, S3, IAM roles/policies, CloudWatch logs/alarms, SNS, ACM and Route 53 (if used). AdministratorAccess is the blunt way; a scoped deployment role is better |
| Remote state | an S3 bucket (versioned, encrypted) and a DynamoDB table for the lock; edit `terraform/backend.tf` from the example, then `terraform init -migrate-state` |
| Region | `aws_region`, default `ap-south-1` |
| Variables file | a local `staging.tfvars` (never committed): `environment = "staging"`, `allowed_ingress_cidrs = ["<your office/VPN CIDR>"]` (required, `0.0.0.0/0` is rejected), optional `domain_name` + certificate/zone, optional `create_ecr_repository`, `create_alarm_topic`, `alarm_email` |
| Backend image | the task definition defaults to `ghcr.io/divakar-v-cse/transitionproof-backend:latest`. Fargate must be able to pull it: either make that GHCR package public, or set `create_ecr_repository = true` and push the image to the created repository, or pass `container_image` with an image the task can pull |
| Offline switch | `offline_plan` must stay `false` for a real plan/apply (it only exists for CI and reviewers) |
| Cost | NAT gateway, ALB, two Fargate tasks (512 CPU / 1024 MB), RDS `db.t4g.micro` with 20→100 GB gp3, CloudWatch logs/alarms, KMS, Secrets Manager; these bill from the moment they exist |

### 13.7 Required GitHub secrets and variables

**Today: none.** The six CI jobs need no repository secret or variable — all run read-only
with `GITHUB_TOKEN` (workflow permission `contents: read`), placeholder AWS credentials
that the provider never sends anywhere (`offline_plan = true`), and an ephemeral
`postgres`/`postgres` password that belongs to the throwaway service container.

If a deployment workflow is added later (not part of this repository), this is the minimal
set to create then, in the `staging` GitHub Environment with a required reviewer:

| Kind | Name | Purpose |
|---|---|---|
| Variable | `AWS_REGION` | `ap-south-1` |
| Variable | `TF_STATE_BUCKET`, `TF_LOCK_TABLE` | remote state backend |
| Secret (or OIDC role) | `AWS_DEPLOY_ROLE_ARN` | role assumed via GitHub OIDC (`id-token: write`), preferred over long-lived keys |
| Secret (only if not OIDC) | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | scoped deployment user |
| Provider config | `AWS_ACCOUNT_ID`, `ALLOWED_INGRESS_CIDRS` | plan inputs |

No such workflow, secret or variable exists now; nothing in CI requires a user to add one.

### 13.8 AWS deployment instructions (run by a human, after approving cost)

These are the exact steps to follow when a first staging deployment is approved. They were
not executed in this phase and must not be run by automation without that approval.

```powershell
cd terraform

# 1. Remote state (once): create bucket + lock table, then enable the backend
aws s3api create-bucket --bucket <state-bucket> --region ap-south-1 \
  --create-bucket-configuration LocationConstraint=ap-south-1
aws s3api put-bucket-versioning --bucket <state-bucket> --versioning-configuration Status=Enabled
aws dynamodb create-table --table-name <lock-table> \
  --attribute-definitions AttributeName=LockID,AttributeType=S \
  --key-schema AttributeName=LockID,KeyType=HASH --billing-mode PAY_PER_REQUEST
Copy-Item backend.tf.example backend.tf   # fill bucket, key, region, dynamodb_table
terraform init -migrate-state

# 2. Plan (credentials are real here; offline_plan stays false)
terraform plan -var-file=staging.tfvars -out=staging.tfplan
terraform show -json staging.tfplan | Out-File plan.json   # review: expect ~49-59 adds

# 3. Build and publish the backend image (only if not using public GHCR)
aws ecr get-login-password --region ap-south-1 | docker login --username AWS --password-stdin <account>.dkr.ecr.ap-south-1.amazonaws.com
docker build -t <ecr-repo-url>:staging .\backend
docker push <ecr-repo-url>:staging
# then set container_image = "<ecr-repo-url>:staging" in staging.tfvars

# 4. Apply (only after reading the plan in step 2)
terraform apply staging.tfplan

# 5. Smoke test
terraform output app_url          # http://<alb-dns> or https://<domain_name>
curl.exe -fsS "<app_url>/api/v1/health"
aws logs tail <log-group> --follow
```

Post-apply checks: the ECS service reaches `desiredCount` of 2 steady tasks; the target group
shows two healthy targets; the task logs show the JSON startup line and `alembic upgrade
head` applied the 10 revisions; `GET /api/v1/health` returns 200 through the ALB (or through
the domain when `domain_name` was set, after the ACM certificate is issued); then register a
user, create a project, upload an evidence file, run a verification and download a PDF
report — the same journey the Playwright suite covers against a local build.

If anything fails at step 4, the ECS deployment circuit breaker rolls the service back to
the previous task definition; the rest is §13.9.

### 13.9 Rollback procedure

1. **Application (fastest, no Terraform)** — the ECS service has `deployment_circuit_breaker
   { enable = true, rollback = true }`, so a failed deployment reverts by itself. A manual
   rollback to the previous task definition:
   ```powershell
   aws ecs list-task-definitions --family-prefix transitionproof-staging-app --sort DESC --max-items 5
   aws ecs update-service --cluster transitionproof-staging-cluster \
     --service transitionproof-staging-service \
     --task-definition transitionproof-staging-app:<previous-revision>
   aws ecs wait services-stable --cluster transitionproof-staging-cluster \
     --services transitionproof-staging-service
   ```
2. **Infrastructure** — never edit state by hand. Revert the offending commit (or the
   variable change), run `terraform plan -var-file=staging.tfvars`, read it, then
   `terraform apply`. To remove an optional feature (ECR, alarms, edge/DNS), set its flag
   back to `false` and apply the plan that destroys only those resources.
3. **Database schema** — the container runs `alembic upgrade head` at start. A schema
   rollback is `python -m alembic downgrade -1` from a task shell, one revision at a time,
   after checking the migration's `downgrade()`; prefer a forward fix.
4. **Data** — RDS has deletion protection on, 7-day automated backups and a final snapshot
   on delete; restore by point-in-time to a new instance (`aws rds restore-db-instance-to-point-in-time`)
   and repoint `DATABASE_URL` (secret version) if needed. Do not delete the instance as a
   rollback step.
5. **Evidence objects** — the bucket is versioned; a deleted or overwritten object can be
   restored from its previous version. Never disable versioning to "clean up".
6. **Secrets** — the app secret keeps versions; reverting `AWSCURRENT` with
   `aws secretsmanager update-secret-version-stage` restores the old `DATABASE_URL` or
   `SECRET_KEY` (note: rotating `SECRET_KEY` invalidates all issued JWTs).

### 13.10 Known limitations and security exceptions

* **Terraform has never been applied.** Everything in §12.6 and §13.5 is fmt/validate/plan
  evidence plus one URL round-trip test. First apply is still the only proof that ECS
  resolves `DATABASE_URL` and `SECRET_KEY`, that the task reaches RDS with `sslmode=require`,
  and that the execution role's KMS grant is sufficient.
* **Docker was not run on the development machine in Phase H** (not installed). CI built both
  images on `ubuntu-latest`; `docker compose up --wait` was last observed on 29 November 2026.
* **Pillow CVE-2026-137940** — no fixed release; documented ignore in CI, unreachable code
  path from the API (§12.8). Revisit when pillow ships a fix.
* **Screenshot baselines are Windows + Edge only.** CI runs the eight journeys on Linux;
  the four visual tests skip there (documented in `visual.spec.ts`). Cross-platform
  baselines are future work.
* **No login rate limiting, JWT stored in `localStorage`, no CSP/HSTS header at the app
  layer** (nginx sends nosniff/frame-deny/referrer-policy only) — listed in §12.8 as
  residual risks for a public deployment.
* **Single NAT gateway, RDS Multi-AZ off, `db.t4g.micro`, two tasks with no autoscaling** —
  deliberate cost choices for a portfolio/staging stack; not a high-availability design.
* **AWS credentials for a future deployment pipeline** are not configured (none needed by
  CI). Prefer GitHub OIDC over long-lived keys when that pipeline is added.
* **Node 20 action deprecation warnings** in the workflow (informational, §13.2).
* **CI logs are private to repository admins**; job conclusions and artifacts are the
  public evidence used here.

### 13.11 Changes made in Phase H

* `frontend/playwright.config.ts` — added the Playwright HTML reporter (`open: "never"`,
  output `playwright-report`), so the e2e artifact exists on green runs; verified locally:
  12 passed, `playwright-report/index.html` written.
* `backend/Dockerfile` — install `requirements-s3.txt` alongside `requirements.txt`, because
  the ECS task runs `STORAGE_BACKEND=s3` and needs boto3 (§13.3, third finding).
* This section (§13) and the regenerated PDF. No workflow logic was changed: the six jobs
  already passed as committed in `472e164`. Nothing was applied, pushed with force, or
  deployed.

---

## 14. Phase I — Container registry and staging deployment preparation (28 December 2026)

This section prepares the first image publication and the first staging deployment. Nothing
was published, applied, or created in AWS. The optional publish job described in §14.2 has
been linted and parsed, but it has **not yet run on GitHub**; its first execution is the
proof. All commands in §14.5 are for a human with AWS credentials and an approved budget.

### 14.1 CI status of the last runs before this section

Both runs are terminal and both are green for the exact commits they tested.

| Run | Commit | Conclusion | Link |
|---|---|---|---|
| #9 `52269316516` | `4a3a28d` (Phase H fixes) | success, 6/6 jobs | https://github.com/Divakar-v-cse/TransitionProof/actions/runs/52269316516 |
| #10 `52270051798` | `987ef0e` (guide §13) | success, 6/6 jobs | https://github.com/Divakar-v-cse/TransitionProof/actions/runs/52270051798 |

Job results, read from `GET /actions/runs/{id}/jobs` (every job `completed`, conclusion
`success`):

| Job | #9 duration | #10 duration |
|---|---|---|
| Backend (lint, migrate, test) | 1 m 50 s | 2 m 25 s |
| Frontend (types, tests with coverage, build) | 28 s | 27 s |
| End-to-end (Playwright journeys) | 43 s | 54 s |
| Security (dependency audit and secret scan) | 19 s | 25 s |
| Terraform (fmt, validate, plan) | 17 s | 16 s |
| Docker images build (backend + frontend) | 1 m 07 s | 51 s (backend 20 s, frontend 9 s) |

Run #10 artifacts: `playwright-report` (199,027 B), `backend-test-results` (8,570 B),
`frontend-dist` (179,200 B), `frontend-coverage` (174,577 B), two buildx records. Both runs
built **both** Docker images; the backend build includes `requirements-s3.txt` (boto3).

### 14.2 Optional GHCR publishing job

`.github/workflows/ci.yml` now has a seventh job, `publish`, that is **skipped** unless
explicitly requested. The six existing jobs are unchanged.

**When it runs**

| Trigger | Six read-only jobs | `publish` |
|---|---|---|
| push to `main` | run | skipped |
| pull request to `main` | run | skipped |
| `workflow_dispatch`, `publish_images` left at `false` | run | skipped |
| `workflow_dispatch`, `publish_images = true` | run | **runs after all six succeed** |
| push of a tag matching `v*` | run | **runs after all six succeed** |

The job declares `needs: [backend, frontend, e2e, security, terraform, docker]`, so a failed
test, audit, plan or image build blocks publication.

**Permissions and credentials**

| Scope | Where | Purpose |
|---|---|---|
| `contents: read` | workflow root (all jobs) | checkout only |
| `contents: read`, `packages: write` | `publish` job only | push to GHCR |
| `secrets.GITHUB_TOKEN` | `docker/login-action@v3` in `publish` | registry login as `github.actor` |

No PAT, no long-lived registry password, no AWS credential. The token is the automatic,
repository-scoped `GITHUB_TOKEN`; it expires with the run. If the organisation restricts
token permissions, this job-level `packages: write` is the single scope to allow.

**Tags (immutable)**

`docker/metadata-action@v5` with `type=sha,format=long` and `type=ref,event=tag` produces:

* `ghcr.io/divakar-v-cse/transitionproof-backend:sha-<full 40-character commit SHA>` — on
  every publish;
* `ghcr.io/divakar-v-cse/transitionproof-frontend:sha-<full SHA>` — likewise;
* the tag name (for example `v0.1.0`) as an additional tag only when the trigger is a tag push.

Nothing publishes `:latest`, so every deployed reference maps to exactly one commit. The
image namespace is lowercased in a step (`${GITHUB_REPOSITORY_OWNER,,}`) because GHCR
rejects upper-case names. Each image also carries `org.opencontainers.image.source` /
`revision` / `title` labels (metadata-action defaults plus explicit title and description);
the source label links the package to this repository.

**How to publish (when approved)**

Manual dispatch, no tag: GitHub → Actions → **CI** → *Run workflow* → tick
*publish_images* → Run workflow. CLI equivalent:

```powershell
gh auth status                      # must be logged in with workflow scope
gh workflow run ci.yml --ref main -f publish_images=true
gh run watch                        # follow it; it fails if any of the six jobs fails
```

Or a release tag on a commit that is already on `main`:

```powershell
git tag v0.1.0 987ef0e
git push origin v0.1.0
```

The job writes the two tags and digests to the run summary. **Not yet verified:** the job
itself has never executed. What has been verified on this date is that the workflow lints
clean with actionlint 1.7.7, parses as YAML, and declares seven jobs with the permission
scopes above. The first real dispatch is the proof, and the first publish creates both
packages **private**; make them public (Packages → package → Package settings → Change
visibility) or pull them through ECR (below) before the ECS task can use them.

**Pulling without a public package**

Fargate must be able to pull the image anonymously. Two supported routes:

1. GHCR: after the first publish, set both packages to public.
2. ECR: set `create_ecr_repository = true`, apply, then push the same local build:
   ```powershell
   aws ecr get-login-password --region ap-south-1 | docker login --username AWS --password-stdin <account>.dkr.ecr.ap-south-1.amazonaws.com
   docker build -t <ecr-repo-url>:staging .\backend
   docker push <ecr-repo-url>:staging
   ```
   and set `container_image` to that URI (the execution role's managed policy already
   includes ECR pull).

### 14.3 Staging configuration readiness

New file: `terraform/staging.tfvars.example` (copy to `staging.tfvars`, which is gitignored).
It contains no credentials — every password and key is generated by Terraform. Checked
against Terraform 1.9.8 with `offline_plan = true` and explicit zones:

| Plan | Result |
|---|---|
| `terraform plan -var-file=staging.tfvars.example -var offline_plan=true -var 'availability_zones=["ap-south-1a","ap-south-1b"]'` | **50 to add** (49 default + the one `alb_https` ingress rule for the listed CIDR) |
| same plus `domain_name=staging.example.com`, `create_route53_zone=true`, `route53_zone_name=example.com` | **56 to add** (adds ACM certificate, validation record, hosted zone, HTTPS listener, DNS alias) |
| `terraform fmt -check -recursive` | exit 0 |

| Area | State | Note |
|---|---|---|
| Remote state | `terraform/backend.tf.example` only (not active) | S3 backend (`encrypt = true`) with the DynamoDB lock table `transitionproof-tf-lock`, as in the example; copy to `backend.tf`, fill bucket/key/region/table, `terraform init -migrate-state` |
| Variables file | `staging.tfvars.example` | `allowed_ingress_cidrs` has **no default**; `0.0.0.0/0` is rejected by validation; `[]` is valid and means deny-all |
| ALB ingress | `aws_security_group_rule.alb_https` only: TCP **443** from each `allowed_ingress_cidrs` entry, count = list length | No port 80 rule exists. A deployment with no `domain_name` (HTTP-only listener) is therefore **unreachable** — deny-by-default. Staging that must be reachable needs `domain_name` plus a certificate (§14.5). This is consistent with the module's comment "Public entry. Only 443 from the approved ranges", but it means an HTTP-only stack is useful only as an internal test |
| Container image | `container_image` default `""` → ECR repository if `create_ecr_repository = true`, else `ghcr.io/divakar-v-cse/transitionproof-backend:latest` | Pin the immutable `sha-<40 hex>` tag or a digest from §14.2 in `staging.tfvars`; do not rely on `:latest` |
| Secrets Manager | `<name>-app` secret (CMK), keys `DATABASE_URL` and `SECRET_KEY`; `<name>-db` secret (pieces) kept for operators | Injected through the container `secrets` block; no secret value in the task definition or tfvars |
| IAM | Execution role: AWS-managed ECS policy + inline `task_execution_secrets` (`secretsmanager:GetSecretValue` on that one ARN, `kms:Decrypt` on the project key). Task role: S3 Get/Put/Delete/List on the bucket and objects, `kms:Decrypt`/`kms:GenerateDataKey` | No `secretsmanager` on the task role; no `*` resources |
| KMS | One customer-managed key, rotation on, used by S3 (SSE-KMS with bucket key), RDS storage and the app secret | Deleting the key destroys access to all three |
| RDS | PostgreSQL 16, `db.t4g.micro`, 20 GB gp3 (max 100), private subnets, not publicly accessible, encrypted with the CMK, 7-day backups, deletion protection on, final snapshot on delete, SG reachable only from the task SG on 5432 | `DATABASE_URL` carries `sslmode=require` (encrypts, does not pin the RDS CA) |
| ALB / ECS | Internet-facing ALB in public subnets; HTTP:80 forwards or redirects to 443; HTTPS:443 with `ELBSecurityPolicy-TLS13-1-2-2021-06` when `domain_name` is set; target group checks `/api/v1/health`; two Fargate tasks (512 CPU / 1024 MiB) in private subnets, no public IP; deployment circuit breaker with rollback; JSON logs to CloudWatch (30 days) | Task needs NAT egress for GHCR/GHCR or ECR pull and CloudWatch |

### 14.4 Estimated monthly cost in ap-south-1 (order of magnitude)

These are **estimates from public list prices**, not a quote: I did not query the AWS Price
List API in this phase, ap-south-1 rates differ from us-east-1 and change, and the figures
exclude data-transfer beyond the included NAT allowance, LCU charges above baseline,
taxes and any load. Confirm with the AWS Pricing Calculator before approving.

| Item | Basis (default stack) | Est. USD / month |
|---|---|---|
| NAT gateway | 1 × hourly charge (~$0.045–0.062/h) plus ~$0.045–0.062/GB processed | 33–46 |
| Application Load Balancer | hourly charge plus a small LCU allowance for staging traffic | 20–30 |
| Public IPv4 address | 1 (ALB), ~$0.005/h | ~3.65 |
| Fargate | 2 tasks × 0.5 vCPU × 1 GiB × 730 h (365 vCPU-h, 1,460 GiB-h) | 35–50 |
| RDS db.t4g.micro | ~$0.016–0.018/h + 20 GB gp3 | 13–20 |
| Secrets Manager | 2 secrets × $0.40 | ~0.80 |
| KMS | 1 customer-managed key | ~1.00 |
| CloudWatch | log ingestion, 3 alarms, metrics (free tier covers much of this at staging volume) | 2–5 |
| S3 | evidence storage, requests, SSE-KMS calls (~small at staging volumes) | 1–3 |
| ECR (only if enabled) | $0.10/GB-month for one backend image | <1 |
| **Total** | | **≈ 110–170 USD/month (≈ ₹9,500–14,500)** |

The expensive items are the NAT gateway, the ALB and the two Fargate tasks; `desired_count
= 1` and `db_instance_class = "db.t4g.micro"` (already the minimum) are the only easy
levers. `terraform destroy` removes the NAT gateway, ALB, Fargate tasks, RDS (keeping a
final snapshot, deletion protection must be turned off first) and, if enabled, the Route 53
zone; the S3 bucket, KMS key, Secrets Manager secrets and ECR repository also go unless
retained. Do not create the stack until the monthly figure is acceptable.

### 14.5 Manual steps before a staging deployment (human, with approval)

Nothing below has been executed; each step assumes the previous succeeded.

**0. Decide and record.** Approve the cost range above, the region, the hostname and the
office/VPN CIDR. No deployment tool runs without this approval.

**1. Publish the backend image** (§14.2): dispatch `publish_images = true` or push a `v*`
tag; wait for green; note the `sha-<40 hex>` tag or digest. Make the GHCR package public,
or use ECR.

**2. Configure remote state** (once):

```powershell
aws sts get-caller-identity          # confirm you are in the intended account
aws s3api create-bucket --bucket <state-bucket> --region ap-south-1 `
  --create-bucket-configuration LocationConstraint=ap-south-1
aws s3api put-bucket-versioning --bucket <state-bucket> --versioning-configuration Status=Enabled
aws s3api put-bucket-encryption --bucket <state-bucket> --server-side-encryption-configuration '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'
aws dynamodb create-table --table-name <lock-table> `
  --attribute-definitions AttributeName=LockID,AttributeType=S `
  --key-schema AttributeName=LockID,KeyType=HASH --billing-mode PAY_PER_REQUEST
Copy-Item terraform/backend.tf.example terraform/backend.tf   # then fill bucket/key/region/table
cd terraform; terraform init -migrate-state
```

**3. Write `staging.tfvars`** from the example: `allowed_ingress_cidrs` (your egress range,
never `0.0.0.0/0`), `container_image` pinned to the sha tag or digest, `domain_name` plus
certificate/zone (required for reachability, §14.3), optional `create_ecr_repository`,
`create_alarm_topic`, `alarm_email`. Keep `offline_plan = false`.

**4. Plan and review.**

```powershell
terraform plan -var-file=staging.tfvars -out=staging.tfplan
terraform show -json staging.tfplan > plan.json
```

Expected: roughly 50 adds without DNS and 56 with a new zone and certificate; zero
destroys on a first apply. Read the plan for: unexpected replacements, IAM policy
documents (no `*`), the task definition `secrets` block (two entries, no plaintext), the
ALB ingress CIDRs, RDS `publicly_accessible = false`, `storage_encrypted = true`. If a
value is not what you expect, stop and change the variable — never edit state.

**5. Apply after explicit approval.**

```powershell
terraform apply staging.tfplan
terraform output app_url
```

**6. Health checks and smoke tests.**

```powershell
aws ecs wait services-stable --cluster transitionproof-staging-cluster --services transitionproof-staging-service
aws ecs describe-services --cluster transitionproof-staging-cluster --services transitionproof-staging-service --query 'services[0].{desired:desiredCount,running:runningCount,deployments:deployments[].rolloutState}'
curl.exe -fsS https://<domain_name>/api/v1/health
aws logs tail /ecs/transitionproof-staging --since 10m --format short
```

Then the same journey the Playwright suite covers: sign in or register, create a project,
upload an evidence file, run a verification, download a PDF report. Check the task log for
one JSON line per request and for `alembic upgrade head` having run at start.

**7. Rollback** — §13.9: circuit breaker and previous task definition for the app; revert
commit and plan/apply for infrastructure; Alembic downgrade for schema; RDS point-in-time
restore or snapshot; S3 object versions; Secrets Manager version stages.

### 14.6 AWS credentials and permissions needed for step 4–5

Terraform authenticates with the standard provider chain (environment, shared profile, SSO
or an assumed role). Prefer short-lived SSO/role credentials; never put keys in
`staging.tfvars`, the repository or CI.

The deploying principal needs, in the target account and region:

| Service | Actions used |
|---|---|
| STS | `GetCallerIdentity` (always) |
| EC2 / VPC | create/describe/delete VPC, subnets, internet gateway, NAT gateway, EIP, route tables, security groups and rules |
| ELBv2 | create/describe/delete load balancer, target group, listeners |
| ECS | create/update/describe/delete cluster, task definition, service, tags |
| ECR (if enabled) | create/describe/delete repository, lifecycle policy |
| RDS | create/describe/modify/delete DB instance, subnet group, parameter group |
| Secrets Manager | create/describe/put secret value, tag, delete |
| KMS | create key/alias, enable rotation, describe, tag |
| S3 | create/configure bucket (the evidence bucket; the state bucket is created in step 2) |
| IAM | create/delete roles, policies, attachments, pass role to ECS |
| CloudWatch Logs / CloudWatch | log groups, metric alarms |
| SNS (if enabled) | topic, subscription |
| ACM / Route 53 (if DNS) | request/describe certificate, hosted zone and records |

`AdministratorAccess` covers all of it but is broader than necessary; a scoped deployment
role with the services above is preferred. CI itself needs **no** AWS credential in this
design: the Terraform job uses `offline_plan = true` with placeholders.

### 14.7 Verified and not verified in this phase

Verified on this date: the two green CI runs and their six jobs (§14.1); workflow linting
with actionlint 1.7.7 (exit 0) and YAML parsing to seven jobs with the stated permissions;
`staging.tfvars.example` formatting and two offline plans (50 and 56 adds); all prior
local results unchanged (444 backend, 81 frontend, 12 Playwright).

Not verified, and required before staging is real: the `publish` job has never run (no
GHCR package exists yet); no image has been pushed to any registry; Docker is not installed
on the development machine; no `terraform apply` has run, so ECS secret resolution, RDS TLS,
migrations on RDS, ALB health and the reachable HTTPS path are still plan-level; the
ap-south-1 cost figures are estimates, not a quote.
