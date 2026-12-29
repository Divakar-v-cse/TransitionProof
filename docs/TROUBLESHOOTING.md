# Troubleshooting — Migration Assurance modules

## Setup

| Symptom | Cause | Fix |
|---|---|---|
| `no such table: infra_resources` | migration not applied | `cd backend && python -m alembic upgrade head` (latest `b7e3f1c9a2d4`) |
| `Target database is not up to date` | older database | same command; the revision only adds tables |
| `alembic check` reports `modify_default` on the new tables | migration edited without matching the models | models and `b7e3f1c9a2d4` must agree; the committed pair is clean |
| `ModuleNotFoundError: app` when running the seeder | ran from outside `backend/` | run `python scripts/seed_migration_demo.py` from the `backend` directory |
| `ImportError: reportlab` when requesting a PDF | runtime requirements not installed | `pip install -r requirements.txt` |

## Authentication and access

| Symptom | Cause | Fix |
|---|---|---|
| 401 on every call | missing/expired token | login again: `POST /api/v1/auth/login` |
| 403 `insufficient_role` | viewer calling a write endpoint | use an engineer/admin account |
| 404 on a project that exists | caller is not owner/member (by design), or wrong id | project owner adds membership or use the owner account |
| 409 `Resource '...' already exists` | `(side, name)` is unique per project | edit the existing record or choose another name |
| 409 `This dependency already exists` | duplicate edge | nothing to do |
| 422 `A resource cannot depend on itself` | self edge | remove it |

## CSV import

| Symptom | Cause | Fix |
|---|---|---|
| 422 `row 3: resource_type must be one of [...]` | enum value typo | use one of the listed values; booleans accept true/false/1/0/yes/no or blank |
| rows silently skipped | `(side, name)` already present | rename or delete the existing resource first; the response lists `skipped_duplicates` |
| `CSV is missing required column(s)` | header lacks name/resource_type/environment/side | add the columns |

## Decisions that surprise people

| Observation | Explanation |
|---|---|
| Pre-cutover says `go_with_conditions` | no check failed, but at least one is `warning` (e.g. 1–2 evidence items) or `unverified` (e.g. `network_verified` null, rollback not recorded) |
| Pre-cutover says `no_go` although 9 checks passed | one failed check is enough; a critical risk finding also forces NO-GO |
| Post-cutover says `unverified` even though nothing failed | target backups or health/network/encryption values are missing — the platform never converts unknown into passed |
| `backup_unverified` alert after recording a backup | checksum was supplied but `POST /backups/{id}/verify` was never called, or `restore_tested` is false, or the backup is older than 7 days |
| Risk `score` is 20 but severity is `high` | overall severity is at least the worst finding (a single high finding), not only the numeric band |

## Backups and checksums

| Symptom | Cause | Fix |
|---|---|---|
| 409 `Checksum mismatch` | the supplied digest differs from the recorded `checksum_sha256` | recompute `sha256sum` of the artifact; if the artifact is corrupt, take a new backup |
| 409 `no recorded checksum to verify against` | backup created without `checksum_sha256` | record a new backup with its checksum |
| 422 `checksum_sha256 must be a 64-character...` | not hex or wrong length | supply the full 64-character lowercase/uppercase hex digest |

## Database and demo data

- Reset only the SIMULATED projects: `python scripts/seed_migration_demo.py --reset`
  (deletes projects whose name starts with `[SIMULATED]` and their children, then re-seeds).
- Full local reset: delete the SQLite file (default `backend/transitionproof.db`, or your
  `DATABASE_URL`) and run `alembic upgrade head` again. Never do this to a database with
  real data.
- Seeder created a demo user only when no user existed; the generated password is printed
  once. Otherwise it reuses an existing engineer/admin account.

## Tests

| Symptom | Cause | Fix |
|---|---|---|
| `test_postgres_*` skipped | `TP_TEST_POSTGRES_URL` not set | optional; SQLite suite is self-contained |
| New migration tests fail with `no such table` | wrong virtualenv / old code | `pip install -r requirements-dev.txt`, re-run from `backend/` |
| `alembic check` fails in CI | a model changed without a migration | create the revision, re-run `alembic check` locally |

## Where things live

- Engines: `backend/app/migration/` · API router: `backend/app/api/v1/migration.py`
- Models: `backend/app/models/migration.py` · Enums: `backend/app/core/migration_enums.py`
- Migration: `backend/migrations/versions/b7e3f1c9a2d4_migration_assurance_tables.py`
- Seeder: `backend/scripts/seed_migration_demo.py` · Tests: `backend/tests/test_migration_assurance.py`
- Architecture / workflow / rules / security: `SYSTEM_ARCHITECTURE.md`, `MIGRATION_WORKFLOW.md`,
  `RISK_ENGINE.md`, `SECURITY.md`, `API_DOCUMENTATION.md`, `DEMO_GUIDE.md`
