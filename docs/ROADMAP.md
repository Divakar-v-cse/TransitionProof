# TransitionProof - Build Roadmap

Each phase ends with: run it, test it, fix it, explain it, interview questions,
then **stop for approval**. No phase starts before the previous one is approved.

| Phase | Name | Main deliverable | Status |
|-------|------|------------------|--------|
| 1 | Architecture and environment setup | Repo skeleton, config, logging, self-check | **Done** |
| 2 | Python backend and FastAPI | `main.py`, probes + v1 router, unified error envelope, OpenAPI docs, 24 tests | **Done** |
| 3 | Database and SQLAlchemy models | Engine, session, `migration_projects` + `users`, Alembic migration, project CRUD API, 55 tests | **Done** |
| 4 | Authentication and user management | Register, login, JWT + logout deny-list, Admin/Engineer/Viewer RBAC, 108 tests | **Done** |
| 5 | Migration project management | Ownership + `project_members`, 5-state lifecycle with validated transitions, access management, 148 tests | **Done** |
| 6 | Evidence upload and storage | 3-layer file validation, SHA-256 provenance, S3-ready storage abstraction, 6 endpoints, 61 evidence tests | **Done** |
| 7 | Verification engine | Check framework, 7 categories, 20+ checks, results persistence | Next |
| 8 | Configuration drift detection | Expected vs actual comparison, impact + remediation | Pending |
| 9 | Risk detection and remediation | Risk rules, severity, remediation tasks and resolution tracking | Pending |
| 10 | Readiness scoring | Score, four counts, critical gate, history | Pending |
| 11 | React frontend and dashboard | 13 pages, filters, charts, PASS/FAIL indicators | Pending |
| 12 | Reports and audit history | PDF + CSV export, audit log views | Pending |
| 13 | Testing and security | Pytest + HTTPX suite, frontend tests, security review | Pending |
| 14 | Docker and GitHub Actions | Dockerfiles, compose, CI pipeline | Pending |
| 15 | Terraform and AWS preparation | VPC/EC2/S3/IAM/CloudWatch modules, deployment guide | Pending |

## Phase 1 exit criteria (all satisfied)

- [x] Clean frontend/backend separation with documented responsibilities
- [x] Environment variables externalised; `.env.example` committed, `.env` ignored
- [x] Configuration validated at startup by Pydantic
- [x] Logging configured to console + rotating file
- [x] Database connection string centralised (SQLite now, PostgreSQL by one value)
- [x] README, architecture document, decision log
- [x] One command verifies the environment (`python check_setup.py`)
- [x] No secrets in the repository

## Known future work (tracked, not hidden)

- Alembic migrations are introduced in Phase 3 (before any table is renamed).
- PDF upload text extraction is metadata-only in Phase 6; full parsing is optional.
- AWS collector is design-only until Phase 15 and requires explicit approval.

## Phase 6 exit criteria (all satisfied)

- [x] `evidence` table: 12 fields, FKs to project (CASCADE) and user (RESTRICT), `UNIQUE(project_id, checksum)`, `UNIQUE(storage_key)`, 5 indexes
- [x] Alembic migration that only creates a table - no existing row could be lost
- [x] Extension allow-list, declared-MIME consistency, and real signature-byte checks; ZIP and JSON content checks
- [x] 10 MB limit enforced **while streaming**; every failure path deletes the partial file
- [x] SHA-256 computed in the same pass as the write; duplicate uploads return `409` with `evidence_id`
- [x] Storage behind a 4-method interface with no filesystem types; `get_storage()` is the only switch S3 needs
- [x] `storage_key` absent from every response schema; traversal impossible by construction
- [x] 6 endpoints reusing the Phase 5 permission functions (role ceiling + project door)
- [x] 61 evidence tests; full suite 209 passed; `ruff check` clean; `alembic check` clean
- [x] Two live runs recorded in `docs/PHASE-6-VERIFICATION.md`
- [ ] React evidence screens - deferred to Phase 11 (no fake UI was created)

## Known work carried forward (tracked, not hidden)

- Malware scanning (ClamAV or an S3 scan hook) is not implemented; validation is not antivirus.
- PDF text extraction does not exist yet; Phase 7 may need it for content checks.
- A reconciliation job for orphaned files (row deleted, byte delete failed) is designed but not built.
- S3 backend, presigned URLs and lifecycle rules belong to Phase 15 and need explicit approval.
