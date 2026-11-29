# Prerequisite Audit — Phases 1 to 9 (before Phase 10–15 work)

**Inspected:** working tree, git history, test suites, migrations, frontend folder,
toolchain. Commands below were executed, not assumed.

```
git branch --show-current            -> main
git remote -v                        -> origin https://github.com/Divakar-v-cse/TransitionProof.git
git log --oneline -5                 -> c837df8, 77b281c, fe7c748, 2677c0d
git status --porcelain               -> 0 entries (clean)
```

| Tool | Version found |
|---|---|
| Python (backend venv) | 3.12.2 |
| Node | 22.23.2 |
| npm | 10.9.8 |
| terraform | `C:\ProgramData\chocolatey\bin\terraform.exe` |
| docker | `C:\Program Files\Docker\Docker\resources\bin\docker.exe` |

`backend/tests` contains **17** test modules. `backend/migrations/versions` contains **9**
revisions; head is `7a92b97a3a54`.

---

## Per-phase status

| Phase | Status | Evidence |
|---|---|---|
| 1 — Architecture and setup | **COMPLETED AND VERIFIED** | app package layout, `requirements-dev.txt`, `check_setup.py`, `pyproject`/ruff config, README |
| 2 — FastAPI backend | **COMPLETED AND VERIFIED** | routers under `app/api/v1`, `app/main.py` lifespan, OpenAPI builds with 41 paths |
| 3 — Database and SQLAlchemy | **COMPLETED AND VERIFIED** | 9 Alembic revisions, `alembic check` reports no pending operations |
| 4 — Authentication and users | **COMPLETED AND VERIFIED** | Argon2 hashes, JWT access/refresh, `users` table, auth tests |
| 5 — Migration projects | **COMPLETED AND VERIFIED** | project CRUD, ownership, status machine, membership checks |
| 6 — Evidence upload/storage | **COMPLETED AND VERIFIED** | `evidence` table, checksums, magic-byte validation, zip guards, download |
| 7 — Verification engine | **COMPLETED AND VERIFIED** | `tests/test_verifications.py` 25 passed |
| 8 — Configuration drift | **COMPLETED AND VERIFIED** | `tests/test_drift.py` 20 passed |
| 9 — Risk and remediation | **COMPLETED AND VERIFIED** | `tests/test_risks.py` 27 passed |
| 10 — Readiness scoring | **COMPLETED AND VERIFIED** | `tests/test_readiness.py` 24 passed, `tests/test_intelligence_integration.py` 5 passed |
| 11 — React frontend | **NOT IMPLEMENTED** | `frontend/` contains **only `README.md`**. No `package.json`, no `src/`, no build |
| 12 — Reports and audit history | **NOT IMPLEMENTED** | no `audit_logs` or `reports` table, no `/audit-logs` or `/reports` route |
| 13 — Full testing and security review | **PARTIALLY IMPLEMENTED** | backend suites exist and pass (310 tests); no security review, no CORS review, no dependency audit recorded |
| 14 — Docker and CI/CD | **NOT IMPLEMENTED** | no Dockerfile, no docker-compose.yml, no `.github/workflows` |
| 15 — Terraform and AWS preparation | **NOT IMPLEMENTED** | no `terraform/` directory |

Last recorded full-suite result: **310 passed in 186.20 s**, `ruff` clean,
`alembic check` clean. That result is re-verified in Phase 13 of this work rather than
taken on trust.

---

## Gaps and what will be done about them

| Gap | Decision |
|---|---|
| No React application at all | Phase 11 builds one with Vite + TypeScript + Tailwind, reusing the existing API contract. Nothing is rebuilt because nothing exists. |
| No audit trail table | Phase 12 adds `audit_logs`, append-only by API design. |
| No report generation | Phase 12 adds `reports` with PDF/CSV/JSON output. |
| No container images | Phase 14 adds multi-stage Dockerfiles, compose, health checks, non-root user. |
| No CI | Phase 14 adds `.github/workflows/ci.yml` running lint, tests, frontend build. |
| No infrastructure as code | Phase 15 adds modular Terraform, validated with `fmt`/`validate`/`plan` locally only. |

## Constraints carried forward

1. Existing tables are never altered destructively; new phases only add tables or nullable
   columns.
2. Existing endpoints keep their paths and response shapes.
3. No Phase 1–10 database record is deleted.
4. AWS is **not** touched. Terraform is validated locally, never applied.
5. Every reported test number comes from a command that was actually run.
