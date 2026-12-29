# TransitionProof

**Evidence-based infrastructure migration verification and readiness platform.**

> "Is this migrated infrastructure ready for production, and what evidence proves it?"

TransitionProof is a full-stack platform that lets engineering teams create an
infrastructure migration project (for example on-premises Linux to AWS EC2),
upload the evidence produced during that migration, run automated verification
checks against it, detect configuration drift, surface risks, and produce an
audit-ready readiness assessment.

**Status: all phases complete.** FastAPI backend and React/TypeScript frontend, 468 backend
tests (24 of them against real PostgreSQL), 81 frontend unit tests, 12 Playwright tests, a
Terraform AWS reference configuration (validated by plan, never applied), a GitHub Actions
pipeline with read-only backend / frontend / e2e / security / labs / terraform / docker jobs
plus an opt-in GHCR publish job, and the Infrastructure Operations labs in `labs/`. A
free-tier deployment option is in `docs/FREE-TIER-DEPLOYMENT.md`.

---

## Architecture at a glance

```
                    +-------------------------------+
   Browser  ----->  |  React + Vite + TypeScript    |   port 5173 (dev)
                    |  Tailwind CSS + Recharts      |
                    +---------------+---------------+
                                    |  JSON over HTTPS  /api/v1
                                    v
                    +-------------------------------+
                    |  FastAPI (Python)             |   port 8000 (dev)
                    |  routers -> services          |
                    |  verification engine          |
                    |  reports (PDF / CSV)          |
                    +---------------+---------------+
                                    |  SQLAlchemy ORM
                                    v
                    +-------------------------------+
                    |  SQLite (dev)                 |
                    |  PostgreSQL (production-ready)|
                    +-------------------------------+

  Evidence files: uploaded to a private storage folder now,
  S3 in the AWS deployment (Phase 15). Files are never executed.
```

Full detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

---

## Enterprise Migration Assurance & Cutover Intelligence (Modules A–J)

Enterprises moving from on-premises infrastructure to hybrid cloud fail cutovers for
repeatable reasons: configuration drift between source and target, missing backups,
unsupported operating systems, missing dependency edges, incomplete evidence, capacity
shortfalls, unencrypted resources, unverified connectivity, no rollback plan, and data
integrity that was never checked. TransitionProof now turns each of those into an explicit,
explainable check.

| Module | What it does | Where |
|---|---|---|
| A. Infrastructure inventory | Servers, VMs, applications, databases, storage, network, cloud environments, OS, CPU/RAM/storage, environment class; CRUD + CSV import/export | `app/api/v1/migration.py`, `app/models/migration.py`, `app/migration/inventory.py` |
| B. Dependency mapping | Edges `source → depends on → target`; cycle detection, missing dependency detection, upstream/downstream, high-impact ranking, failure impact per resource | `app/migration/graph.py` |
| C. Migration risk intelligence | 10 deterministic rules → score 0–100, severity, explanation, remediation, evidence | `app/migration/risk_rules.py`, `docs/RISK_ENGINE.md` |
| D. Pre-cutover validation | 10 checks → `go` / `go_with_conditions` / `no_go`; any failed check or critical risk blocks GO | `app/migration/validation.py` |
| E. Post-cutover validation | 8 checks comparing source and target → `passed`, `passed_with_warnings`, `failed`, `unverified` (unverified never becomes passed) | `app/migration/validation.py` |
| F. Backup & data integrity | Backup records, SHA-256 verification, restore-test records, alerts (missing / failed / unverified / untested / stale) | `app/migration/backups.py` |
| G. Rollback readiness | Six-item checklist → `ready` / `not_ready`; never executes a rollback | `app/migration/rollback.py` |
| H. Evidence & audit | Reuses existing evidence pipeline (SHA-256, duplicate protection, opaque storage keys); every new write is audited | existing `services/evidence.py`, `services/audit.py` |
| I. Migration operations dashboard | Projects, ready/at-risk, critical risks, passed/failed checks, backup verification, rollback readiness, recent incidents and audit | `GET /api/v1/migration-ops/dashboard` |
| J. Executive reporting | Overview, inventory, risk, pre/post cutover, backups, rollback, evidence, outstanding risks, next steps — JSON, CSV, PDF | `GET /api/v1/projects/{id}/executive-report` |

```
                 ┌───────────────────── FastAPI /api/v1 ──────────────────────┐
 inventory ─────►│ infrastructure  dependencies  migration-risk               │──► rules engines (no ML)
 (CSV/API)       │ pre-cutover-validation  post-cutover-validation            │    graph · risk_rules · validation
                 │ backups (+verify/restore-test)  rollback-assessments      │    rollback · backups
                 │ migration-ops/dashboard   executive-report (pdf/csv/json)  │
                 └───────────────────────────────┬────────────────────────────┘
                                                 ▼
                    infra_resources · infra_dependencies · migration_backups
                    cutover_validations · rollback_assessments   (Alembic b7e3f1c9a2d4)
```

**Demonstration.** `backend/scripts/seed_migration_demo.py` seeds five **SIMULATED**
scenarios — an enterprise migrating 100 servers from an on-premises datacenter to hybrid
cloud, plus blocked-missing-backup, configuration-drift, missing-dependency and
post-cutover-data-integrity-failure cases. All records carry `is_simulated=true` and the
project names are prefixed `[SIMULATED]`. Verified outcomes on a scratch database: scenario
1 `go` → `passed` (10/10 checks), scenario 2 `no_go`, scenario 3 `no_go`, scenario 4
`no_go`, scenario 5 `go` → `failed`.

**Documentation.** [SYSTEM_ARCHITECTURE.md](docs/SYSTEM_ARCHITECTURE.md) ·
[MIGRATION_WORKFLOW.md](docs/MIGRATION_WORKFLOW.md) · [RISK_ENGINE.md](docs/RISK_ENGINE.md) ·
[SECURITY.md](docs/SECURITY.md) · [API_DOCUMENTATION.md](docs/API_DOCUMENTATION.md) ·
[DEMO_GUIDE.md](docs/DEMO_GUIDE.md) · [TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)

**Run it locally.**

```bash
cd backend
pip install -r requirements-dev.txt -r requirements-s3.txt
python -m alembic upgrade head
python scripts/seed_migration_demo.py --reset
uvicorn app.main:app --reload --port 8000        # Swagger: http://localhost:8000/docs
pytest tests/test_migration_assurance.py -q      # 13 tests: inventory, graph, risk, validations, backups, rollback, dashboard, report
```

**Known limitations.** The new modules are API-first: the existing React UI was not extended
with pages for them. Risk and validation are fixed rule tables (no AI/ML). Records describe
infrastructure; the platform does not connect to or change real servers. See the
implementation report for the full not-completed list.

### Advanced assurance capabilities (Phase K)

Eight further capabilities sit on the same project data, all deterministic and explainable:
**dependency intelligence** (critical components, single points of failure, failure-impact
simulation), **predictive failure detection** (least-squares trend, z-score anomaly, fixed
thresholds — labelled as estimates, never confirmed failures), **alert correlation** (groups
related alerts into incidents across the dependency graph, flags duplicates, ranks priority,
keeps the original alert history), **DR simulator** (RTO/RPO evaluation, recovery-test
evidence, `executed_actions: []`), **security assessment** (findings mapped to generic
control categories, explicitly not a certification), **cost optimisation** (configurable
sample pricing, over-provisioning recommendations, no resources changed), **troubleshooting
assistant** (safe read-only commands plus modifying steps that require recorded human
approval and are never executed), and the **migration confidence score** (six weighted
categories from the pre-cutover checks; unverified counts as zero; failed critical checks
block GO).

API: `/api/v1/projects/{id}/dependency-intelligence`, `/metrics` + `/predictions`, `/alerts`
+ `/alerts/correlate` + `/incidents`, `/dr-simulations`, `/security-assessment`,
`/cost-analysis`, `/incidents/{id}/troubleshooting`, `/migration-confidence`.
Details and formulas: [docs/ADVANCED_CAPABILITIES.md](docs/ADVANCED_CAPABILITIES.md).
Schema: Alembic `c9d4e2f6a8b1` (`resource_metrics`, `alerts`, `incidents`, `dr_test_runs`,
`security_assessments`). Tests: `backend/tests/test_advanced_assurance.py` (10 tests).

## Infrastructure Operations portfolio

Alongside the application there is a hands-on operations track aimed at an Infrastructure
Specialist / Infrastructure Operations role: shell tooling for Linux hosts, a local
Prometheus + Grafana monitoring stack, six incident tickets with runbooks, networking notes
with exercises, a working backup and restore drill, and the CI job that checks them.
Index: [labs/README.md](labs/README.md) · interview pack: [docs/INFRASTRUCTURE-OPS-PORTFOLIO.md](docs/INFRASTRUCTURE-OPS-PORTFOLIO.md)

```
+------------------------- application -------------------------+   +-------- operations labs --------+
|  React SPA --HTTPS--> FastAPI (/api/v1) --> PostgreSQL         |   | labs/linux-ops       bash scripts|
|                         |  evidence -> S3 / local storage     |   | labs/monitoring      Prometheus +|
|                         +- Alembic migrations, PDF reports    |   |                      Grafana     |
+----------------------------------------------------------------+   | labs/incidents       6 tickets  |
                 ^ CI: 7 read-only jobs + optional publish            | labs/networking      notes+6    |
                 |  + labs job: bash -n, shellcheck, pytest          |                      drills     |
                                                                    | labs/backup-restore  backup /    |
                                                                    |                      verify /   |
                                                                    |                      restore    |
                                                                    +--------------+------------------+
                                                                                   | blackbox probe
                                                                                   v GET /api/v1/health
```

### Objectives
- Show Linux, networking, monitoring, backup/restore and incident-response skills through
  runnable artefacts, not slides.
- Tie every lab back to the real application: the probe checks its health endpoint, the
  incident tickets quote its `check_setup.py` guard, the backup drill copies its data shape.
- Keep everything local and free: no cloud account is required to run any lab.

### Tools used
| Area | Tools |
|---|---|
| Linux operations | bash, `/proc`, `ps`, `ss`, `systemctl`, `journalctl`, `df`, `du`, `lsof`, `shellcheck` |
| Monitoring | Prometheus, PromQL, Grafana provisioning, node_exporter, blackbox_exporter, Docker Compose |
| Incident management | Markdown tickets with severity/impact/status; alert runbooks tied to `alerts.yml` anchors |
| Networking | `ip`, `ipconfig`, `ping`, `nslookup`/`Resolve-DnsName`, `tracert`/`traceroute`, `ss`/`netstat`, `curl`, `nc` |
| Backup / restore | Python stdlib (`sqlite3` online backup API, `hashlib`), `pg_dump`/`pg_restore` equivalents |
| Automation | GitHub Actions, actionlint, Terraform (fmt/validate/plan only), Dockerfiles, `pip-audit`, `npm audit`, custom secret scanner |

### Setup
1. Application: see "Quick start" below and `docs/PHASE-1-GUIDE.md` (backend venv + frontend npm).
2. Labs, no Docker or Linux needed for this one: `pip install pytest pyyaml shellcheck-py && python -m pytest labs/tests -q`
3. Linux scripts on WSL or a VM: `cd labs/linux-ops && chmod +x *.sh && ./health_check.sh`
4. Monitoring demo (Docker, backend on host port 8000): `cd labs/monitoring && GRAFANA_ADMIN_PASSWORD='local-only' docker compose up -d`, then http://localhost:3000
5. Backup drill: commands in `labs/backup-restore/README.md`

### Measurable evidence (executed, not projected)
| Check | Result | Command |
|---|---|---|
| Backend test suite (incl. 24 PostgreSQL tests) | 445 passed, 0 skipped | `pytest -q` in `backend/` with `TP_TEST_POSTGRES_URL` |
| Frontend unit tests + coverage | 81 passed; statements 61.18 %, lines 62.66 % (floors 60/60) | `npm run test:coverage` in `frontend/` |
| Playwright E2E + visual | 12 passed (8 journeys + 4 screenshot baselines, Windows + Edge) | `npx playwright test` |
| Infrastructure labs | 22 passed: shell syntax/shellcheck, monitoring config + runbook anchors, incident completeness, backup/restore round trip, tamper detection, overwrite refusal | `pytest labs/tests -q` |
| Shell scripts | `bash -n` and `shellcheck 0.12.0 --severity=warning` clean on 4 scripts | `shellcheck labs/linux-ops/*.sh` |
| Terraform | fmt clean, validate valid, offline plans 49 / 59 / 51 to add (never applied) | `terraform validate`, `terraform plan` with `offline_plan=true` |
| Workflow | actionlint 1.7.7 exit 0; 8 jobs (7 read-only + optional publish) | `actionlint .github/workflows/ci.yml` |
| Security | pip-audit (one documented Pillow ignore), npm audit 0, secret scan clean | CI `security` job; `python scripts/secret_scan.py` |

### Screenshots guidance
Nothing is committed under `docs/screenshots/` because a real screenshot must come from
your own run. Capture: the Grafana overview (green "API reachable" plus CPU/memory/disk
graphs), `/alerts` with a rule firing, `health_check.sh` OK and WARN runs showing exit codes
0 and 1, one incident ticket in your notes tool, and the backup -> verify -> restore ->
refusal sequence. Use a terminal font of at least 14 pt, crop to the relevant panel, and
caption what the viewer should notice. The full list is in
`docs/INFRASTRUCTURE-OPS-PORTFOLIO.md` section 4.
Learning guide for Phase 1: [docs/PHASE-1-GUIDE.md](docs/PHASE-1-GUIDE.md)

---

## Repository layout

```
transitionproof/
|-- backend/                 FastAPI application
|   |-- app/
|   |   |-- api/v1/          HTTP routers (thin controllers)
|   |   |-- core/            config + logging  (built in Phase 1)
|   |   |-- db/              engine, session, base model
|   |   |-- models/          SQLAlchemy tables
|   |   |-- schemas/         Pydantic request/response models
|   |   |-- services/        business logic
|   |   |-- verification/    checks, drift, risks, readiness
|   |   `-- reports/         PDF + CSV generation
|   |-- storage/             evidence files (git-ignored, never served as static)
|   |   `-- evidence/<project_id>/<uuid><ext>
|   |-- tests/               Pytest suite
|   |-- check_setup.py       Phase 1 self-check
|   |-- requirements.txt     runtime dependencies
|   `-- requirements-dev.txt runtime + test/lint dependencies
|-- frontend/                React + Vite + TypeScript (Phase 11)
|-- infra/terraform/         AWS infrastructure as code (Phase 15)
|-- scripts/                 Windows PowerShell helper scripts
|-- docs/                    architecture, phase guides, decisions
|-- .env.example             environment variable template
`-- .gitignore
```

---

## Quick start (Windows PowerShell)

```powershell
# 1. Go to the project folder
cd transitionproof

# 2. Check that Python, Node, npm and git are installed
powershell -ExecutionPolicy Bypass -File .\scripts\check-env.ps1

# 3. Create the virtual environment, install dependencies, create .env
powershell -ExecutionPolicy Bypass -File .\scripts\setup-backend.ps1

# 4. Activate the environment for interactive work
.\backend\.venv\Scripts\Activate.ps1

# 5. Re-run the self-check any time
cd backend
python check_setup.py
```

Expected result of step 5: every line starts with `[PASS]` and the script ends
with `Environment is ready for Phase 2.`

### Run the API (Phase 2)

```powershell
# from the project root, in its own terminal
powershell -ExecutionPolicy Bypass -File .\scripts\run-backend.ps1

# then open
#   http://127.0.0.1:8000/docs     Swagger UI
#   http://127.0.0.1:8000/health   health probe

# tests
cd backend; python -m pytest -q
```

Current endpoints:

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| GET | `/` | - | Service card |
| GET | `/health` | - | Infrastructure probe (503 when degraded) |
| GET | `/api/v1/info` | - | API metadata |
| GET | `/api/v1/health` | - | Health with `include_details` |
| POST | `/api/v1/auth/register` | - | Register (201); first account becomes ADMIN |
| POST | `/api/v1/auth/login` | - | Exchange email + password for a JWT |
| POST | `/api/v1/auth/logout` | bearer | Revoke this token (204) |
| GET | `/api/v1/auth/me` | bearer | Current user |
| GET | `/api/v1/users` | ADMIN | List/search users |
| PATCH | `/api/v1/users/{id}` | ADMIN | Change role or active flag |
| POST | `/api/v1/projects` | ENGINEER | Create project (201); caller becomes owner |
| GET | `/api/v1/projects` | any role | List visible projects, filter, paginate |
| GET | `/api/v1/projects/{id}` | any role | Read one (404 if not visible) |
| PUT | `/api/v1/projects/{id}` | ENGINEER (owner/member) | Partial update; status must follow the lifecycle |
| DELETE | `/api/v1/projects/{id}` | ADMIN | Delete (204) |
| GET | `/api/v1/projects/{id}/members` | visible | List access grants |
| POST | `/api/v1/projects/{id}/members` | ADMIN | Grant a user access (201) |
| DELETE | `/api/v1/projects/{id}/members/{user_id}` | ADMIN | Revoke access (204) |
| POST | `/api/v1/projects/{id}/evidence` | ENGINEER (owner/member) | Upload evidence (201, multipart) |
| GET | `/api/v1/projects/{id}/evidence` | visible | List evidence, `limit`/`offset`/`category` |
| GET | `/api/v1/evidence/{id}` | visible via project | Evidence metadata (404 if not visible) |
| GET | `/api/v1/evidence/{id}/download` | visible via project | Stream the file as an attachment |
| PUT | `/api/v1/evidence/{id}` | ADMIN, or uploader | Change `category`/`description` only |
| DELETE | `/api/v1/evidence/{id}` | ADMIN | Delete record, then bytes (204) |

All errors return one envelope: `{"error": {"code", "message", "details", "request_id", "timestamp"}}`.

### Authentication (Phase 4)

```powershell
# register (the first account in an empty database becomes ADMIN)
$body = @{ username="priya.engineer"; email="priya@example.com"
           password="correct-horse-battery"
           password_confirm="correct-horse-battery" } | ConvertTo-Json
Invoke-RestMethod http://127.0.0.1:8000/api/v1/auth/register -Method Post `
  -Body $body -ContentType "application/json"

# login, then call a protected endpoint
$token = (Invoke-RestMethod http://127.0.0.1:8000/api/v1/auth/login -Method Post `
  -Body (@{email="priya@example.com"; password="correct-horse-battery"} | ConvertTo-Json) `
  -ContentType "application/json").access_token
Invoke-RestMethod http://127.0.0.1:8000/api/v1/projects -Headers @{ Authorization = "Bearer $token" }
```

Roles: **ADMIN** (user management + all project operations), **ENGINEER** (create and
update projects), **VIEWER** (read-only). Enforced in the backend on every request;
the role is re-read from the database, so changes apply immediately.

### Projects, ownership and lifecycle (Phase 5)

A project has exactly one **owner** (the creator; transferable by an admin only) and any
number of **members** (access grants an admin manages). Effective permission is the
intersection of the global role and project access, so an engineer cannot touch another
engineer's project and a viewer who is granted access stays read-only.

| Action | VIEWER | ENGINEER | ADMIN |
|--------|:------:|:--------:|:-----:|
| see | assigned only | owned + assigned | all |
| create | - | yes | yes |
| update | - | owned + assigned | any |
| delete | - | - | yes |
| change owner / manage access | - | - | yes |
| set status `completed` | - | - | yes |

Status follows a validated lifecycle - `draft → in_progress → under_verification →
completed`, with `blocked` reachable from the working states. Skipping verification is a
`409`, reopening a completed project is a `409`, and every response carries
`allowed_transitions` so a client never has to guess. A project you may not see returns
`404`, not `403`.

### Evidence upload and storage (Phase 6)

An evidence file belongs to one project and names the user who uploaded it. Ten categories:
`source_infrastructure`, `target_infrastructure`, `network_configuration`,
`security_configuration`, `database_migration`, `application_migration`, `performance_test`,
`backup_and_recovery`, `validation_report`, `other`.

| Rule | Value |
|------|-------|
| Accepted types | PDF, PNG, JPG, JPEG, TXT, CSV, JSON, ZIP |
| Maximum size | 10 MB (`MAX_UPLOAD_SIZE_MB`), enforced while streaming, not after |
| Validation | extension allow-list + declared MIME consistency + **real signature bytes**; ZIP members and expansion size; JSON must parse |
| Refused always | `.exe .dll .msi .scr .com .bat .cmd .ps1 .vbs .js .jar .sh .bin .py .rb .php .pl` (and the same list plus `.html/.htm/.svg` inside a ZIP) |
| Storage | `STORAGE_DIR` (default `backend/storage`), file named `<uuid><ext>`, outside any served directory |
| Provenance | SHA-256 of the stored bytes; `UNIQUE(project_id, checksum)` refuses re-uploads |
| API exposure | `storage_key` is never returned; downloads go through `/evidence/{id}/download` |
| Execution | never. Files are read as bytes/JSON only - no `eval`, no shell, no `subprocess` |

Upload from PowerShell (`-Form` sends `application/octet-stream`, which is treated as
"type unspecified" - the signature check decides):

```powershell
$token = (Invoke-RestMethod http://127.0.0.1:8000/api/v1/auth/login -Method Post `
  -Body (@{email="admin@example.com"; password="correct-horse-battery"} | ConvertTo-Json) `
  -ContentType "application/json").access_token

Invoke-WebRequest http://127.0.0.1:8000/api/v1/projects/1/evidence -Method Post `
  -Headers @{ Authorization = "Bearer $token" } `
  -Form @{ file = Get-Item .\inventory.pdf; category = "source_infrastructure" } `
  -SkipHttpErrorCheck | Select-Object StatusCode, Content
```

Storage is behind a four-method interface (`save`, `iter_chunks`, `exists`, `delete`) with no
filesystem types in it, so an S3 backend is additive (`docs/DECISIONS.md` ADR-016).

Sessions are stateless JWTs (HS256, 60-minute default). `POST /auth/logout` records
the token's `jti` in `revoked_tokens`, so revocation takes effect on the next request;
it does not sign out other devices. `SECRET_KEY` comes from the environment and is
required in production - see `docs/PHASE-4-GUIDE.md` section 6.

### Database (Phase 3)

```powershell
cd backend
alembic upgrade head     # apply migrations
alembic current          # which revision is live
alembic check            # models vs database drift
```

`AUTO_CREATE_TABLES=true` (development) creates missing tables at startup.
In production set it to `false` and run `alembic upgrade head` in the deploy step.

---

## Requirements

| Tool | Version used | Why |
|------|--------------|-----|
| Python | 3.11+ (3.12 test) | Backend runtime |
| Node.js | 20+ (22 test) | Frontend build tooling |
| npm | 10+ | Frontend packages |
| Git | 2.40+ | Version control |
| Docker Desktop | optional until Phase 14 | Containers |

---

## Security rules this project follows

1. No secret is ever committed. `.env` is git-ignored; `.env.example` holds placeholders.
   Startup refuses the placeholder `SECRET_KEY` when `ENVIRONMENT=production`.
2. Passwords are stored only as Argon2id hashes; no plaintext column exists and no
   response schema declares a hash field.
3. Uploaded evidence is stored under generated names and **never executed**.
4. Every API call is authorised by role (Admin / Engineer / Viewer) and project membership.
5. Missing evidence can never produce a `PASS` result.
6. A high readiness score cannot override a failed critical check.
7. Readiness is an **internal assessment**, not a certification of production safety.

---

## Documentation

| Document | Contents |
|----------|----------|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, layers, data flow, design decisions |
| [docs/PHASE-1-GUIDE.md](docs/PHASE-1-GUIDE.md) | Beginner walkthrough, Kannada notes, exercises, interview Q&A |
| [docs/PHASE-2-GUIDE.md](docs/PHASE-2-GUIDE.md) | FastAPI, routers, errors, testing |
| [docs/PHASE-3-GUIDE.md](docs/PHASE-3-GUIDE.md) | Database, ORM, Alembic, migrations |
| [docs/PHASE-4-GUIDE.md](docs/PHASE-4-GUIDE.md) | Hashing, JWT, revocation, RBAC, Windows secrets |
| [docs/PHASE-5-GUIDE.md](docs/PHASE-5-GUIDE.md) | Ownership, membership, state machine, data migration |
| [docs/PHASE-5-VERIFICATION.md](docs/PHASE-5-VERIFICATION.md) | Live API run and the bug it found |
| [docs/PHASE-6-GUIDE.md](docs/PHASE-6-GUIDE.md) | File upload, validation, storage abstraction, S3 path, interview Q&A |
| [docs/PHASE-6-VERIFICATION.md](docs/PHASE-6-VERIFICATION.md) | Two live runs: permission matrix and PowerShell uploads |
| [docs/ROADMAP.md](docs/ROADMAP.md) | The 15 phases and their deliverables |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Architecture decision log (why, not just what) |

---

## Phase 7-10 - Migration Intelligence Platform

Four modules that turn stored evidence into an evidenced go/no-go verdict.

| Phase | Module | What it does |
|---|---|---|
| 7 | Verification engine | 12 deterministic rules over JSON/CSV evidence. Four honest outcomes: PASSED, FAILED, NEEDS_REVIEW (the document does not answer the question), BLOCKED (no evidence). A file that exists can never become PASSED by existing. |
| 8 | Drift detection | Recursive JSON comparison of expected vs actual configuration, with a documented first-match-wins severity table. Idempotent runs; settled records are never reopened. |
| 9 | Risk and remediation | score = probability x impact (both 1-5, CHECKed in the database), documented bands, risks only from a named source. Recommends; never changes infrastructure. |
| 10 | Readiness scoring | Ten weighted dimensions summing to 100, no-data scores 0, six safety gates that can only lower a verdict, append-only assessments with an input fingerprint for staleness. |

Schema head: `7a92b97a3a54`. Five migrations, all create-table except one additive column;
no existing table was altered and no existing record was deleted.

### Verify it locally

```powershell
cd backend
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m pytest -q          # 310 passed
.\.venv\Scripts\python.exe -m ruff check .       # All checks passed!
.\.venv\Scripts\python.exe -m alembic check      # No new upgrade operations detected.
```

The full suite takes about three minutes, longer than a default terminal timeout - run it in
the background or raise the timeout.

### Documentation

- [Phase 7 guide](docs/PHASE-7-GUIDE.md) - verification engine
- [Phase 8 guide](docs/PHASE-8-GUIDE.md) - configuration drift
- [Phase 9 guide](docs/PHASE-9-GUIDE.md) - risk and remediation
- [Phase 10 guide](docs/PHASE-10-GUIDE.md) - readiness scoring
- [Phase 7-10 report](docs/PHASE-7-TO-10-REPORT.md) - architecture, algorithms, test results, limitations
- [Prerequisite audit](docs/PHASE-7-TO-10-PREREQUISITE-AUDIT.md)

**Not implemented:** the React frontend. This repository contains only `frontend/README.md`;
the six Phase 7-10 dashboards exist as REST endpoints only. See "Known limitations" in the
report.

---

## Current state (verified 29 November 2026)

| Area | Result |
|---|---|
| Backend tests | **329 passed** on SQLite + **11 passed** against PostgreSQL, 0 failed |
| Frontend tests | **44 passed** (5 files, Vitest + Testing Library) |
| Python dependencies | `pip-audit`: no known vulnerabilities |
| npm dependencies | **0 vulnerabilities** in production *and* development (Vite 8, Vitest 5, React Router 7) |
| Terraform | `fmt` clean, `validate` success, `plan` 45 add / 0 change / 0 destroy (never applied) |
| Docker | both images build; `docker compose up --wait` reports both containers healthy, API answers through nginx |

> **Later release state (28 December 2026):** 444 backend tests passing with PostgreSQL, 81
> frontend unit tests, 12 Playwright tests, Terraform plan of 49 resources with `DATABASE_URL`
> and `SECRET_KEY` injected into ECS from Secrets Manager. Recorded and dated in
> `docs/TRANSITIONPROOF-COMPLETE-GUIDE.md` §12, and the first six-job GitHub Actions run
> (all jobs green) plus deployment prerequisites and rollback are in §13; the table above is
> the 29 November snapshot.

Guides: `docs/PHASE-1-GUIDE.md` … `docs/PHASE-15-GUIDE.md`, plus
`docs/TRANSITIONPROOF-COMPLETE-GUIDE.md` and `TRANSITIONPROOF_COMPLETE_PROJECT_DOCUMENTATION.pdf`.

**$0/month alternative:** [docs/FREE-TIER-DEPLOYMENT.md](docs/FREE-TIER-DEPLOYMENT.md) —
Vercel (frontend) + Render (backend) + Supabase (PostgreSQL) + Cloudflare R2 (evidence
storage). It uses the same code and environment variables, leaves `terraform/` untouched,
and documents the free-tier limits and their risks. Nothing in it is deployed automatically.
