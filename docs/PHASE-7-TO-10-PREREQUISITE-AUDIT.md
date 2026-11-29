# Prerequisite audit — before Phases 7–10

Audit date: 2026-11-29 · Repository: https://github.com/Divakar-v-cse/TransitionProof
Commit inspected: `fe7c748` (Phases 1–6 + documentation)

This audit was produced by reading the files on disk and by executing the commands shown.
Nothing here is inferred from the documentation alone.

---

## 1. What exists, verified

| Layer | Fact | How it was checked |
|---|---|---|
| Tests | 209 passed, 0 failed, 0 skipped | `python -m pytest -q` |
| Lint | clean | `python -m ruff check .` |
| Migrations | 4 revisions, head `dc4239208469`, no pending diff | `alembic current`, `alembic check` |
| API surface | 24 operations | `app.openapi()` enumerated |
| Models | `users`, `revoked_tokens`, `migration_projects`, `project_members`, `evidence` | `app/models/` |
| Database | SQLite file `backend/transitionproof.db`, FK pragma on every connection | `app/db/session.py` |
| Auth | JWT HS256 + `jti` deny-list, role read from the database | `app/core/security.py`, `app/core/deps.py` |
| Authorisation | global role ∩ project access; invisible project → 404 | `app/services/projects.py` |
| Evidence | 3-check file validation, storage protocol, SHA-256 dedupe | `app/services/evidence.py`, `storage.py`, `file_validation.py` |
| Frontend | **no React application exists** — only `frontend/README.md` | `git ls-files frontend` |
| CI / Docker / Terraform | none — only `infra/terraform/README.md` | `git ls-files` |

## 2. Prerequisite gaps for Phases 7–10

| # | Gap | Impact if not fixed | Decision |
|---|---|---|---|
| 1 | `app/verification/__init__.py` is a docstring with no code | Phases 7–10 have no engine | Fill it in this task |
| 2 | No JSON column type used anywhere yet | New models need structured payloads | Use `sa.JSON`; verified to work on SQLite and PostgreSQL |
| 3 | No shared `Severity` enum | Phases 7, 8 and 9 all need CRITICAL/HIGH/MEDIUM/LOW | Add one, in a new module |
| 4 | No audit table (`AuditLog`) | `docs/ARCHITECTURE.md` plans it for Phase 12 | Use per-module history tables instead (`verification_events`), so no Phase 12 work is pre-empted |
| 5 | `Evidence` has no "parsed content" concept | The engine must read bytes to verify | Engine reads through `StorageBackend.iter_chunks`; no schema change to `evidence` |
| 6 | `frontend/` has no application | Phase 9 UI work cannot be done here | Report as blocked on Phase 11; do not invent a frontend |
| 7 | Settings has no readiness weights | Phase 10 needs configurable weights | Weights live in `app/verification/readiness.py` with a validator; env override not required by the brief |

No gap requires changing an existing table, so **no existing record is at risk**.

## 3. Conventions this task must follow

1. Every business route lives under `/api/v1` (the brief writes `/api/projects/...`; the project's
   convention since Phase 2 is versioned — documented in `app/api/v1/evidence.py`).
2. Router = thin controller; all rules in a service; pure algorithms in `app/verification/`.
3. Error envelope from `app/core/errors.py`; no endpoint invents a response shape.
4. Enums are `str, Enum`, stored as VARCHAR with `native_enum=False` and `values_callable`.
5. Every new table: `created_at`, `updated_at`, `UTCDateTime`, named constraints via the shared
   naming convention.
6. Historical rows are append-only. Nothing in Phases 7–10 deletes history.
7. Tests: one fresh SQLite file per test, isolated storage, real Argon2 hashes.

## 4. Minimum prerequisites implemented (and why)

Only one thing had to be added before Phase 7 could exist: shared vocabulary + a place for the
pure engines. Both are additive files, no existing module was rewritten.
