# API Documentation — Migration Assurance endpoints

Base path `/api/v1`. Authentication: `Authorization: Bearer <access_token>` from
`POST /api/v1/auth/login`. Interactive Swagger UI: `/docs` (ReDoc at `/redoc`).

Authorisation shorthand: **read** = any authenticated member of the project (owner, member,
admin); **write** = `engineer` or `admin` with edit rights. Outsiders receive `404`, viewers
calling write endpoints receive `403`.

## Inventory (Module A)

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/projects/{id}/infrastructure` | read | filters: `resource_type`, `environment`, `side`; `limit`/`offset`; returns `{total, items}` |
| POST | `/projects/{id}/infrastructure` | write | 201; duplicate `(side, name)` → 409 |
| POST | `/projects/{id}/infrastructure/import` | write | body `{"csv": "..."}`; 201 `{imported, skipped_duplicates, total_rows}`; bad cell → 422 with row number |
| GET | `/projects/{id}/infrastructure/export` | read | `text/csv` attachment |
| GET | `/infrastructure/{resource_id}` | read | |
| PUT | `/infrastructure/{resource_id}` | write | partial update (`exclude_unset`) |
| DELETE | `/infrastructure/{resource_id}` | write | 204; removes dependencies and backup records of the resource |

CSV header (order not significant, `name,resource_type,environment,side` required):
`name,resource_type,environment,side,os_name,cpu_cores,ram_gb,storage_gb,ip_address,location,encryption_at_rest,network_verified,health_status,notes`

Allowed values — `resource_type`: server, vm, application, database, storage, network,
cloud_environment · `environment`: development, testing, staging, production · `side`:
source, target · booleans: `true/false` or empty · `health_status`: healthy, degraded,
down or empty.

## Dependencies (Module B)

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/projects/{id}/dependencies` | read | |
| POST | `/projects/{id}/dependencies` | write | `{source_id, target_id, dependency_type?, notes?}`; self-edge → 422; duplicate → 409 |
| DELETE | `/dependencies/{dependency_id}` | write | 204 |
| GET | `/projects/{id}/dependency-graph` | read | `nodes[]`, `edges`/`dependencies[]`, `cycles[][]`, `missing_dependencies[]`, `high_impact[]` |
| GET | `/infrastructure/{resource_id}/impact` | read | `depends_on[]` (upstream), `depended_on_by[]` (downstream), `failure_impact[]` |

## Risk (Module C)

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/projects/{id}/migration-risk` | read | `{score (0-100), severity, findings[], counts, rules_checked[], explanation}`; each finding: `code, title, severity, weight, explanation, remediation, evidence` |

## Cutover validation (Modules D, E)

| Method | Path | Access | Notes |
|---|---|---|---|
| POST | `/projects/{id}/pre-cutover-validation` | write | runs 10 checks, stores the run, returns `outcome` (`go` / `go_with_conditions` / `no_go`), `checks[]`, `summary`, `decision_reason`, `risk_severity`, `risk_score` |
| POST | `/projects/{id}/post-cutover-validation` | write | runs 8 checks; `outcome` in `passed`, `passed_with_warnings`, `failed`, `unverified` |
| GET | `/projects/{id}/validations` | read | newest first; optional `?phase=pre_cutover|post_cutover` |

Each check: `{code, title, status (passed|warning|failed|unverified), detail, evidence}`.

## Backups (Module F)

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/projects/{id}/backups` | read | |
| POST | `/projects/{id}/backups` | write | `{resource_id, backup_name, backup_type?, status?, size_bytes?, checksum_sha256?, taken_at?, restore_tested?, is_simulated?, notes?}`; bad checksum format → 422 |
| POST | `/backups/{backup_id}/verify` | write | `{checksum}`; recomputed SHA-256 must equal the recorded value; mismatch or missing checksum → 409; success sets `verified_at` |
| POST | `/backups/{backup_id}/restore-test` | write | records a restore test |
| GET | `/projects/{id}/backup-alerts` | read | alert codes: `missing_backup`, `backup_failed`, `backup_unverified`, `restore_not_tested`, `backup_stale` |

## Rollback readiness (Module G)

| Method | Path | Access | Notes |
|---|---|---|---|
| POST | `/projects/{id}/rollback-assessments` | write | six booleans + optional notes → `status` (`ready`/`not_ready`), `checks[]`, `missing[]` |
| GET | `/projects/{id}/rollback-assessment` | read | latest; 404 when none recorded |

## Dashboard and reports (Modules I, J)

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/migration-ops/dashboard` | read | metrics, project rows, recent incidents, recent audit; `?at_risk_only=true` filters the project list |
| GET | `/projects/{id}/executive-report` | read | `?format=json` (default), `csv`, or `pdf` |

Dashboard metrics: `total_projects`, `ready_migrations`, `at_risk_migrations`,
`critical_risks`, `passed_validation_checks`, `failed_validation_checks`,
`warning_validation_checks`, `unverified_validation_checks`, `backup_verification`
(`verified`/`unverified`/`missing_or_failed`/`total`), `rollback_readiness`
(`ready`/`not_ready`/`not_assessed`).

## Error format

```json
{"error": {"code": "insufficient_role", "message": "...", "details": null, "request_id": "…", "timestamp": "…"}}
```

| Status | Meaning in these endpoints |
|---|---|
| 401 | missing/expired/revoked token |
| 403 | authenticated but role cannot write |
| 404 | project/resource not found **or** not visible to the caller |
| 409 | duplicate resource/dependency; checksum mismatch; backup without checksum |
| 422 | schema validation, CSV cell invalid, self-dependency, foreign resource id |

## Worked example (curl)

```bash
TOKEN=...            # from POST /api/v1/auth/login
BASE=http://localhost:8000/api/v1
PID=$(curl -s -X POST $BASE/projects -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"project_name":"cutover-q1","source_environment":"On-Premises VMware","target_environment":"Hybrid Cloud","application_name":"portal.example.com","database_type":"PostgreSQL"}' | jq .id)

curl -s -X POST $BASE/projects/$PID/infrastructure -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"web-01","resource_type":"server","side":"source","environment":"production","os_name":"Ubuntu 22.04","cpu_cores":4,"ram_gb":16,"storage_gb":100}'

curl -s $BASE/projects/$PID/migration-risk -H "Authorization: Bearer $TOKEN" | jq '{score,severity,findings: [.findings[].code]}'
curl -s -X POST $BASE/projects/$PID/pre-cutover-validation -H "Authorization: Bearer $TOKEN" | jq '{outcome, summary}'
curl -s "$BASE/projects/$PID/executive-report?format=pdf" -H "Authorization: Bearer $TOKEN" -o report.pdf
```
