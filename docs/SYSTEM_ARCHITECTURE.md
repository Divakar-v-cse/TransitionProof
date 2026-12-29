# TransitionProof — System Architecture

TransitionProof is an independent Enterprise Migration Assurance & Cutover Intelligence
Platform. It helps infrastructure teams answer one question with evidence: **is this
environment ready to migrate, did the migration work, and can we roll back?** It is not an
official product of any company and is not connected to any internal enterprise system.

## 1. Context

```
                    ┌──────────────────────────── TransitionProof ────────────────────────────┐
  Engineer /        │  React + TypeScript SPA (Vite)                                           │
  Auditor  ──HTTPS─►│    │  JSON over /api/v1                                                  │
  (browser)         │    ▼                                                                     │
                    │  FastAPI application ──► service layer ──► rules engines (deterministic) │
                    │    auth (JWT, RBAC)         projects       inventory / dependency graph  │
                    │    projects / evidence      evidence       risk rules / validations      │
                    │    reports / audit          audit          rollback / backup alerts      │
                    │       │                        │                    │                    │
                    │       ▼                        ▼                    ▼                    │
                    │  SQLite (dev) / PostgreSQL    Evidence files   PDF / CSV reports          │
                    │  via SQLAlchemy + Alembic     (local or S3)                            │
                    └──────────────────────────────────────────────────────────────────────────┘
```

## 2. Layers

| Layer | Location | Responsibility |
|---|---|---|
| API | `backend/app/api/v1/*.py` | HTTP, validation (Pydantic), authorisation dependencies, response shaping |
| Domain services | `backend/app/services/*.py` | projects, evidence, verification, configuration drift, risk, readiness, audit |
| Migration engines | `backend/app/migration/*.py` | new: inventory CSV, dependency graph, backup alerts, risk rules, pre/post cutover validation, rollback, dashboard/report |
| Models | `backend/app/models/*.py` | SQLAlchemy 2.0 mapped tables |
| Migrations | `backend/migrations/versions/` | 11 Alembic revisions (latest `b7e3f1c9a2d4`) |
| Frontend | `frontend/src/` | React 18 SPA, typed API client, role-aware UI for existing modules |
| Reports | `backend/app/reports/`, `backend/app/migration/reporting.py` | existing PDF/CSV/JSON reports + executive migration report |

## 3. Data model (new tables, all children of `migration_projects`)

| Table | Purpose | Key columns |
|---|---|---|
| `infra_resources` | inventory per project and side | `side` (source/target), `resource_type` (server, vm, application, database, storage, network, cloud_environment), `environment` (development…production), `os_name`, `cpu_cores`, `ram_gb`, `storage_gb`, `encryption_at_rest`, `network_verified`, `health_status` (nullable = unverified), `is_simulated` |
| `infra_dependencies` | directed edges "source depends on target" | `source_id`, `target_id`, unique pair |
| `migration_backups` | backup records | `status` (valid/failed/missing/unverified), `checksum_sha256`, `taken_at`, `verified_at`, `restore_tested`, `is_simulated` |
| `cutover_validations` | append-only validation history | `phase` (pre_cutover/post_cutover), `outcome`, `checks` (JSON), `created_by` |
| `rollback_assessments` | append-only rollback readiness | `status` (ready/not_ready), `checks` (JSON) |

Project deletion cascades all five (foreign keys `ON DELETE CASCADE`). Three-state columns
(`True` / `False` / `NULL`) are deliberate: `NULL` means "not verified" and every engine
reports it as **unverified**, never as passed.

## 4. Engines (all deterministic, no ML)

- **Dependency graph** (`graph.py`): adjacency lists, DFS cycle detection, transitive
  upstream/downstream closures, high-impact ranking, missing dependency detection for
  applications.
- **Risk rules** (`risk_rules.py`): ten fixed rules, weighted score capped at 100, overall
  severity never below the worst finding. See `RISK_ENGINE.md`.
- **Pre-cutover validation** (`validation.py`): ten checks → `go`, `go_with_conditions` or
  `no_go`. A critical risk or any failed check forces `no_go`.
- **Post-cutover validation** (`validation.py`): eight checks → `passed`,
  `passed_with_warnings`, `failed` or `unverified`.
- **Backup alerts** (`backups.py`): missing / failed / unverified / restore-not-tested /
  stale alerts plus a per-resource verification summary.
- **Rollback readiness** (`rollback.py`): six items; `ready` only when all six are true.
- **Reporting** (`reporting.py`): dashboard aggregation and the executive report in JSON,
  CSV and PDF (reportlab).

## 5. Request path and guarantees

1. JWT bearer token → `get_current_user` (401 before 403).
2. Role guard (`EngineerUser` for writes) → 403.
3. Project access check via existing `projects` service → 404 for projects the caller
   cannot see (no existence leak); edit requires edit rights.
4. Validation → database transaction → audit row (`audit_logs`) → response.

## 6. Deliberate limits

- The new modules are API-first. The existing React UI was not extended with new pages in
  this iteration; the dashboard and reports are reachable through the API and Swagger
  (`/docs`). This is listed as not completed in the implementation report.
- No AI/ML prediction: risk and validation are rule tables, so every result can be traced
  to a rule code and the data it read.
- No real infrastructure is contacted; inventory and backups are records. `is_simulated`
  marks demonstration data.
