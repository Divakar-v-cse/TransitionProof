# TransitionProof - Architecture

This document explains **what the system is made of, and why**. It is written so
that you can defend every choice in an interview.

---

## 1. The problem, stated precisely

A migration from on-premises infrastructure to AWS is declared "done" long
before it is *proven* done. Teams end up with:

- screenshots in chat threads,
- `terraform plan` output in someone's terminal,
- a database connectivity test that passed last Tuesday,
- a backup job that nobody has actually restored.

TransitionProof treats migration readiness as an **evidence problem**, not an
opinion problem. Every claim ("the database is reachable", "the app health
endpoint returns 200") must be backed by an uploaded artefact, and every check
records what was expected, what was observed, and what to do about it.

Two rules shape the entire design:

1. **Missing evidence must never become a PASS.** Absence of judgement must not
   look like a good judgement. It becomes `NOT VERIFIED` and stays visible.
2. **A high score cannot hide a critical failure.** Readiness is a percentage,
   but production readiness is a *gate*. One failed critical check blocks it.

---

## 2. Component view

```
+-----------------------------------------------------------------------+
|  Presentation          React 18 + TypeScript + Vite + Tailwind        |
|                        Recharts for readiness/risk visualisation       |
|                        Talks only to /api/v1 over JSON                 |
+----------------------------------+------------------------------------+
                                   | HTTPS, JWT bearer token
+----------------------------------v------------------------------------+
|  API layer             FastAPI routers (api/v1/*.py)                  |
|                        - request validation (Pydantic schemas)        |
|                        - authentication dependency + RBAC dependency  |
|                        - no business logic; delegates to services      |
+----------------------------------+------------------------------------+
|  Service layer         services/*.py                                  |
|                        projects, evidence, users, risks, remediation   |
|                        evidence.py -> permissions + upload pipeline    |
|                        file_validation.py -> what may be stored        |
|                        storage.py -> where bytes live (local now, S3)  |
|                        owns transactions, permissions, audit records    |
+----------------------------------+------------------------------------+
|  Domain engines        verification/*.py   reports/*.py               |
|                        pure functions: results in, results out         |
|                        no FastAPI, no HTTP - easy to unit test         |
+----------------------------------+------------------------------------+
|  Persistence           SQLAlchemy 2.0 models + session management     |
|                        SQLite (dev) -> PostgreSQL (production)         |
+----------------------------------+------------------------------------+
|  Storage               storage/*.py  (local folder now, S3 in AWS)     |
|                        evidence files, UUID names, never executed      |
+-----------------------------------------------------------------------+
```

### Why these layers exist

| Layer | Rule | Benefit |
|-------|------|---------|
| Router | May import schemas + services. Never imports models directly for logic. | Changing an ORM detail does not break the HTTP contract. |
| Service | May import models, storage, engines. Never imports FastAPI. | Testable without a web server; reusable from a CLI or a scheduled job. |
| Engine | Pure functions over plain data structures. | Deterministic, trivially testable, the part interviewers ask about. |
| Model | Table definitions and relationships only. | One obvious place for schema changes. |

The dependency direction is strictly **inward**: routers -> services -> engines
-> models. Nothing points back outward. That is what "layered architecture"
means in practice, and it is the first thing a reviewer checks.

---

## 3. Data model (built so far, planned rest)

```
users ──1:1 connected by FK── revoked_tokens (jti PK, expires_at)
  id, username, email, password_hash (argon2id), role, is_active, created_at

users 1───* migration_projects 1───* project_members *───1 users
              owner_id (FK, RESTRICT)        project_id (FK, CASCADE)
                                             user_id    (FK, CASCADE)
                                             added_by_id(FK, SET NULL)
```

**Built and migrated (Phases 3-6):** `users`, `migration_projects`, `revoked_tokens`,
`project_members`, `evidence`.

```
evidence
  id, project_id -> migration_projects.id  ON DELETE CASCADE
  uploaded_by    -> users.id               ON DELETE RESTRICT
  file_name, storage_key (UNIQUE), file_type, file_size, category, description,
  checksum (SHA-256), created_at, updated_at
  UNIQUE (project_id, checksum)        -- duplicate uploads, per project
  INDEX  (project_id, created_at)      -- the list endpoint's only query
```

The bytes are **not** in this table. `storage_key` is an opaque pointer
(`evidence/<project_id>/<uuid4><ext>`) into the storage backend, never returned by the API.

**Planned (Phases 7-12):**

```
User 1---* ProjectMember *---1 Project 1---* Evidence
                                  |               |
                                  |               +-- see above (Phase 6)
                                  |
                                  +---* VerificationRun 1---* CheckResult
                                  |                              |
                                  |                              +-- check_key, category,
                                  |                                  status, actual, expected,
                                  |                                  explanation, remediation
                                  |
                                  +---* DriftFinding
                                  +---* Risk 1---* RemediationTask
                                  +---* ReadinessSnapshot
                                  +---* AuditLog
```

Key choices:

- **ProjectMember** is a join table with a role. A user can be an Engineer on
  one project and a Viewer on another. Global roles exist too, but project
  membership is the real authorisation boundary.
- **VerificationRun** is immutable history. Each run stores its own results, so
  a report from last month still reproduces what was seen last month.
- **CheckResult** stores `expected` and `actual` as text plus a machine-readable
  `details` JSON column. Reports never recompute; they render stored facts.
- **Evidence checksum** (SHA-256) lets the platform detect re-uploaded or
  tampered files and de-duplicate identical evidence.

---

## 4. The verification engine

### 4.1 Execution model

```
Project + Evidence
        |
        v
  EvidenceCollector      parses JSON/TXT/CSV/PDF metadata into a normalised
        |                EvidenceBundle (type, parsed payload, timestamps)
        v
  CheckRegistry          category -> ordered list of check classes
        |
        v
  run_checks(bundle)     each check returns exactly one CheckResult
        |
        v
  [CheckResult...]  --->  DriftDetector   -> DriftFinding[]
        |             --->  RiskEngine      -> Risk[]
        |             --->  ReadinessScorer -> ReadinessSnapshot
        v
  persisted VerificationRun (immutable) + AuditLog entry
```

A check is a small class with one job:

```python
class ApplicationHealthCheck(Check):
    key = "app.health_endpoint"
    category = Category.APPLICATION
    title = "Application health endpoint returns HTTP 200"
    severity = Severity.CRITICAL

    def evaluate(self, bundle: EvidenceBundle) -> CheckResult:
        evidence = bundle.find(category=Category.APPLICATION)
        if evidence is None:
            return CheckResult.not_verified(
                reason="No application health evidence uploaded for this project.",
                remediation="Upload the health check response or the ALB target "
                            "group health screenshot.",
            )
        ...
```

Checking is **data-driven, not network-driven**, in the default configuration.
The platform verifies the evidence you upload. It does not silently probe your
production account - that would be a security and audit problem, and it would
make results non-reproducible. (Phase 15 documents an optional, explicitly
configured AWS read-only collector; until it is integrated and executed, the
product makes no claim of live AWS verification.)

### 4.2 Status semantics

| Status | Meaning | Counts in score |
|--------|---------|-----------------|
| `PASS` | Evidence present and the observation meets the expectation | Numerator and denominator |
| `FAIL` | Evidence present and the observation violates the expectation | Denominator only |
| `WARNING` | Evidence present, acceptable but degraded / near threshold | Denominator only |
| `NOT_VERIFIED` | Evidence missing, stale, unparseable, or contradicting itself | **Excluded from both** |

### 4.3 Readiness

```
readiness = passed / (passed + failed + warning) * 100
```

`NOT_VERIFIED` is excluded from the denominator, exactly as specified, and is
reported separately so gaps stay visible:

```
90 - 100  Ready for Review
70 - 89   Needs Attention
< 70      Not Ready
```

Then the gate is applied on top of the number:

```
production_ready = (readiness >= 90) and (no FAILED check with severity CRITICAL)
```

This is why the UI always shows four counts plus a separate gate badge. A
project can display `96%` and still read **Blocked by 1 critical failure** -
that combination is the whole point of the product.

Every report carries the disclaimer: *internal readiness assessment, not a
certification of production safety.*

---

## 5. Security model

| Concern | Decision |
|---------|----------|
| Password storage | Argon2id hash (`argon2-cffi`); salt and cost parameters inside the hash string. Plaintext never stored, never logged |
| Session | Stateless JWT (HS256) with `sub`, `role`, `jti`, `iat`, `exp`, `iss`, `aud`, `type`; 60-minute default; algorithm allow-list on decode |
| Logout / revocation | `jti` deny-list in `revoked_tokens`, checked on every authenticated request, purged once the token expires |
| Authorisation | Dependency checks the role **re-read from the database** on every route; 401 before 403; RBAC enforced in the backend only |
| Project access | Global role is a ceiling, `owner_id` + `project_members` is the door; invisible project returns 404, not 403 |
| Status integrity | Five-state lifecycle with validated transitions; `completed` is admin-only and terminal; `allowed_transitions` derived, never stored |
| Referential integrity | Foreign keys enforced on SQLite via `PRAGMA foreign_keys=ON`, so dev matches PostgreSQL behaviour |
| Uploads | Extension allow-list + declared-MIME consistency + magic-byte signature; ZIP member/expansion checks; JSON must parse; 10 MB enforced while streaming |
| Upload storage | `StorageBackend` interface (`save`/`iter_chunks`/`exists`/`delete`), local backend under `backend/storage/evidence/<project_id>/<uuid><ext>`; S3 implementable without touching the service |
| Upload provenance | SHA-256 of the stored bytes, computed in the same pass as the write; `UNIQUE(project_id, checksum)` refuses duplicates |
| Upload visibility | `storage_key` absent from every response schema; downloads pass through `/evidence/{id}/download` and re-authorise; `attachment` + `nosniff` + RFC 5987 filename |
| Two-store consistency | Upload: file deleted on every failure path (including client disconnect). Delete: row first, then bytes (invisible orphan over a broken promise). Download: `exists()` checked before the stream starts |
| File execution | Never. Files are read as bytes/text only. No `eval`, no shell, no `subprocess` on user input |
| Path traversal | Upload names are reduced to their last component and never used as a path; stored names are UUIDs; `_resolve` rejects absolute keys and `..`, and verifies containment |
| Secrets | Only from environment variables; `.env` is git-ignored |
| Audit | Login, upload, delete, verification run, role change, report generation are all appended to `AuditLog` |
| Logging | Structured lines; tokens and passwords redacted |

---

## 6. Why these technologies

| Choice | Reason | Alternative rejected because |
|--------|--------|------------------------------|
| FastAPI | Automatic OpenAPI docs, native Pydantic validation, dependency injection for auth | Flask has no built-in validation; Django is heavier than needed |
| Pydantic v2 | One schema definition serves validation + serialisation + docs | Hand-written validation duplicates rules |
| SQLAlchemy 2.0 | Same code on SQLite and PostgreSQL; real migrations path via Alembic | Raw SQL locks you to one dialect |
| SQLite (dev) | Zero installation, single file, instant test database | Requires a running server for a beginner |
| React + TS + Vite | Type safety catches contract errors at compile time; Vite start-up is instant | CRA is deprecated; plain JS loses the contract |
| Tailwind | Consistent enterprise styling without a bespoke CSS system | Hand-written CSS rots quickly |
| Recharts | Composable React charts, no imperative canvas code | Chart.js needs manual React bridging |
| Pytest + HTTPX | Async-capable test client, fixtures, readable assertions | unittest is verbose |
| Docker Compose | One command reproduces the whole stack | Manual setup differs per machine |
| Terraform | Declarative, reviewable, diffable AWS infrastructure | Clicking in the console is not auditable |

---

## 7. What this project deliberately does NOT do

Stated up front, because honesty is part of the product:

- It does **not** certify that infrastructure is safe for production.
- It does **not** replace a penetration test, a load test, or a DR drill.
- It does **not** execute or interpret uploaded files as code.
- It does **not** claim live AWS verification until a read-only AWS collector
  is actually configured, integrated, and executed.
- It does **not** scan uploaded evidence for malware or for embedded secrets. The
  validator rejects executables, mislabelled files and unsafe archives - it is a
  format check, not antivirus and not a secret scanner. A production deployment
  would add ClamAV or an S3 scanning hook in front of `storage.save()`.
- It does **not** store the file bytes in the database, and it does **not** expose
  the storage location to any client: `storage_key` appears in no response schema.

---

## 8. Deployment topology (target, Phase 14-15)

```
Internet
   |
   v
[ Route 53 / DNS ] -> [ ALB (HTTPS, ACM cert) ]
                          |                    \
                          v                     v
                 [ EC2: frontend ]      [ EC2: FastAPI ]
                   nginx + static         gunicorn/uvicorn
                                                |
                            +-------------------+-------------------+
                            v                                       v
                   [ RDS PostgreSQL ]                     [ S3: evidence bucket ]
                     private subnet                         SSE-KMS, versioned,
                     no public access                       block-public-access

  [ IAM role on EC2 ]      least privilege: s3:GetObject/PutObject on one prefix
  [ CloudWatch ]           application logs, 5xx alarm, CPU alarm, readiness run metrics
```

Everything in that diagram is delivered as Terraform in Phase 15, and nothing is
applied to a paid AWS account without your explicit approval.

---

## Phase 7-10 layer map

```
app/core/assessment_enums.py     every enum, four state machines, scale constants
        |
app/models/*.py                  verification, configuration, risk, readiness
        |
app/verification/*.py            PURE engines: rules, drift, risks, readiness
        |                        (no Session, no HTTP, no clock, no disk)
app/services/*.py                permissions, transactions, event history
        |
app/api/v1/*.py                  translation only
```

### Data flow

```
project -> evidence -> verification -> drift -> risk -> readiness
```

Each arrow is a *read*, not a chain of calls: `app/services/readiness.py` loads the tables
the other services wrote instead of importing them. That is what keeps the graph acyclic -
no `verification/*` module imports a service, and no service imports a router.

### Why the engines are pure

Same bytes in, same verdict out, with no database to stub and no clock to freeze. It also
means every rule can be read in one file and reviewed by someone who is not a Python
developer.

### Staleness contract

A stored readiness score is never recomputed on read. `GET` recomputes only the SHA-256
`inputs_fingerprint` of current inputs and reports `is_stale`. One id, one truth.

---

## 12. Layers, in one table (verified against the code)

| Layer | Location | May do | May not do |
|---|---|---|---|
| Engine | `app/verification/*.py`, `app/core/enums.py` | pure computation | open a Session, read a clock, call HTTP |
| Service | `app/services/*.py` | authorise, transact, audit | speak HTTP, build a response |
| Router | `app/api/v1/*.py` | translate HTTP ↔ service calls | contain business rules |
| Schema | `app/schemas/*.py` | validate and shape JSON | reach the database |
| Model | `app/models/*.py` | describe tables and relations | know about requests |

The rule that keeps this honest: an engine function that needs the current time receives it
as an argument. That is why `readiness.assess()` can be tested without a database and why a
drift report is reproducible.

### Request flow for `POST /api/v1/projects/{id}/readiness-assessment`

```
HTTP -> router.readiness
      -> deps: current_user (JWT), get_db (session)
      -> service.readiness.assess_and_store
           -> permission check (global role ∩ project access)
           -> load evidence / verifications / drifts / risks  (one snapshot each)
           -> verification.readiness.assess(inputs)           (pure)
           -> persist readiness_assessments row (append-only)
           -> audit.record(action="readiness.assessed", commit=True)
      -> schema.ReadinessRead -> JSON
```

### Database relationships

```
users 1---* projects (owner_id, ON DELETE CASCADE)
users *---* projects (project_members: role per project)
projects 1---* evidence            (project_id CASCADE)
projects 1---* verifications 1---* verification_events (append-only)
projects 1---* configuration_snapshots 1---* drifts
projects 1---* risks 1---* remediation_plans
projects 1---* readiness_assessments (append-only)
projects 1---* audit_logs (CASCADE)     users 1---* audit_logs (SET NULL)
projects 1---* reports (immutable bytes + SHA-256)
```

Two choices carry the design: **append-only** tables (`verification_events`,
`readiness_assessments`, `audit_logs`) so history cannot be rewritten, and **SET NULL** on
`audit_logs.user_id` so removing a user does not erase what they did.

**Kannada.** ಪ್ರತಿ ಪದರಕ್ಕೂ ಮಿತಿ ಇದೆ. Engine ಗೆ clock ಇಲ್ಲ - ಸಮಯವನ್ನು ಹೊರಗಿನಿಂದ ಕೊಡುತ್ತೇವೆ.
ಆದ್ದರಿಂದಲೇ ಒಂದೇ ರೀತಿಯ ಫಲಿತಾಂಶ ಸಿಗುತ್ತದೆ. ಇತಿಹಾಸದ ಪಟ್ಟಿಗಳನ್ನು (audit, events, assessments)
ಬದಲಾಯಿಸಲಾಗದು - ಅದೇ ನಮ್ಮ ಭರವಸೆ.

---

## 13. Persistence: one schema, two databases (updated 1 December 2026)

The schema is written once, in `app/models/*.py`, and Alembic derives DDL from it. SQLite is
the development and unit-test database; PostgreSQL is what `docker-compose`, Terraform (RDS)
and `DATABASE_URL` actually deploy. That difference is now proven rather than assumed.

**Driver.** `psycopg[binary]>=3.2,<4.0` is a runtime dependency. It was missing until
1 December 2026, which meant the application could not open a PostgreSQL connection at all -
a deployment blocker hidden by a green SQLite suite.

**Three things SQLite cannot prove, and PostgreSQL does**

| Behaviour | SQLite | PostgreSQL | Where it is asserted |
|---|---|---|---|
| Foreign keys | off unless `PRAGMA foreign_keys=ON` per connection | always enforced | `test_foreign_keys_are_enforced_by_the_database` |
| Identifier length | no limit | 63 bytes, then `IdentifierError` | the bug below, plus `test_migrations_created_every_model_table` |
| JSON columns | stored as TEXT | native `json`, returned as objects | `test_audit_rows_are_written_and_readable_on_postgres` |

**The 63-byte rule bit once.** The unique constraint on
`configuration_snapshots (project_id, configuration_name, side, version)` was named
`uq_configuration_snapshots_project_id_configuration_name_side_version` - 72 characters.
Alembic aborted before creating a single table on PostgreSQL, while 329 SQLite tests stayed
green. Renamed to `uq_config_snapshots_project_name_side_version` (45) in the model and in
the migration.

**Alembic parity.** Migrations run in batch mode on SQLite (`render_as_batch=settings.is_sqlite`)
because SQLite cannot `ALTER` most things; on PostgreSQL they run as written. The integration
suite therefore executes the *real* migration path with a temporary `DATABASE_URL`, not
`Base.metadata.create_all`, so a migration that only works under batch mode fails the tests.

**How to run it**

```
docker run -d --name tp-pg -e POSTGRES_PASSWORD=... -e POSTGRES_USER=tp_test \
  -e POSTGRES_DB=tp_test -p 55432:5432 postgres:16-alpine
$env:TP_TEST_POSTGRES_URL = "postgresql+psycopg://tp_test:...@127.0.0.1:55432/tp_test"
python -m pytest tests/test_postgres_integration.py -q
```

Each run creates `tp_it_<random>`, migrates it, and drops it with `WITH (FORCE)`. The
application database is never touched; without the environment variable the 11 tests report
as skipped.

**Kannada.** schema ಒಂದೇ, ಆದರೆ database ಎರಡು. SQLite ನಲ್ಲಿ ಕಾಣದ ಮೂರು ವಿಷಯಗಳನ್ನು (foreign key,
identifier ಉದ್ದ, JSON ಪ್ರಕಾರ) ಈಗ PostgreSQL test ಗಳು ಪರಿಶೀಲಿಸುತ್ತವೆ. 63 ಅಕ್ಷರ ಮೀರಿದ constraint
ಹೆಸರಿನಿಂದ PostgreSQL ನಲ್ಲಿ schema ಸೃಷ್ಟಿಯೇ ಆಗುತ್ತಿರಲಿಲ್ಲ - ಈಗ ಸರಿಪಡಿಸಲಾಗಿದೆ.
