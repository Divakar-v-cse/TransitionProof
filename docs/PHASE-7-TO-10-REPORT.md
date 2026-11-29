# Phase 7–10 Report — Migration Intelligence Platform

**Repository:** <https://github.com/Divakar-v-cse/TransitionProof.git>
**Commit:** `77b281c` (code + guides), previous baseline `fe7c748`
**Schema head:** `7a92b97a3a54`
**Date:** 2026-11-29

---

## 1. What was built

Four modules that form one pipeline:

```
Migration project (Phase 5)
        │
        ▼
Evidence (Phase 6) ──────────────► Verification engine (Phase 7)
                                        │  deterministic rules over JSON/CSV
                                        ▼
Configuration snapshots ─────────► Drift detection (Phase 8)
                                        │  recursive JSON comparison
                                        ▼
                                   Risk assessment (Phase 9)
                                        │  probability × impact, named sources
                                        ▼
                                   Readiness scoring (Phase 10)
                                        │  weights + safety gates
                                        ▼
                                   Dashboards (API only — see §9)
```

Each module is callable on its own; nothing requires the next stage to have run.

---

## 2. Architecture

### Layering (unchanged from Phases 1–6, extended)

| Layer | Path | Rule |
|---|---|---|
| Pure engines | `app/verification/*.py` | no `Session`, no HTTP, no clock, no disk |
| Services | `app/services/{verification,configuration,risk,readiness}.py` | permissions + transactions + event history |
| Routers | `app/api/v1/{verifications,configurations,risks,readiness}.py` | translation only |
| Schemas | `app/schemas/*.py` | validation + serialisation |
| Models | `app/models/*.py` | SQLAlchemy |
| Vocabulary | `app/core/assessment_enums.py` | every enum + state machine + scale constants |

The engines being pure is what makes them testable without a database and reproducible:
same bytes in, same verdict out, forever.

### Dependency graph (no cycles)

```
assessment_enums ◄── models ◄── services ◄── routers
        ▲                            ▲
        └──── verification/* ────────┘
```

`app/verification/` imports only from `app.core` and `app.models` (types only). No
`verification/*` module imports a service. `app/services/readiness.py` reads the *tables*
written by the other three services rather than importing them, so the readiness service
cannot be dragged into a cycle.

---

## 3. Database changes

Five migrations, **all create-table except one additive column**. No existing table was
altered, so no pre-existing row was at risk.

| Revision | Down-revision | Contents |
|---|---|---|
| `5381015b0b19` | `dc4239208469` | `verifications`, `verification_events` |
| `d55526fc5d8e` | `5381015b0b19` | `configuration_snapshots`, `drift_records` |
| `d031ff0ca3db` | `d55526fc5d8e` | `risks`, `remediation_tasks` |
| `598ce1f8b855` | `d031ff0ca3db` | `readiness_assessments` |
| `7a92b97a3a54` | `598ce1f8b855` | `verifications.last_evidence_id` + index + FK |

### New tables

| Table | Purpose | Key constraints |
|---|---|---|
| `verifications` | one row per (project, rule) | `UNIQUE(project_id, rule_key)` |
| `verification_events` | append-only status history | FK CASCADE, no update/delete API |
| `configuration_snapshots` | expected and actual documents | `UNIQUE(project_id, configuration_name, side, version)` |
| `drift_records` | one row per difference | `run_id` groups a run |
| `risks` | one row per finding | `UNIQUE(project_id, dedupe_key)`, `CHECK probability/impact BETWEEN 1 AND 5` |
| `remediation_tasks` | the 8-element plan | FK to `risks` |
| `readiness_assessments` | append-only scores | `inputs_fingerprint` |

### Design notes worth defending in an interview

- **`native_enum=False`** everywhere. Native enums are painful to alter on PostgreSQL and
  unavailable on SQLite; a `VARCHAR` + application validation behaves identically on both.
- **`last_evidence_id` exists because a test caught a bug.** Writing the auto-selected file
  into `evidence_id` pinned it permanently, so a corrected upload could never change a
  verdict. Pin = human decision; last = machine observation.
- **`dedupe_key` is a text column** because `UNIQUE` on a nullable `source_id` does not
  dedupe `NULL`s in SQL.
- **`severity_reason` stores the rule code** (`SEC-1: ...`), so "why critical?" is a lookup.
- **No `updated_at` on `readiness_assessments`** — the absence is the contract.

---

## 4. API surface

41 paths in the OpenAPI document (17 before this work). Phase 7–10 operations:

### Phase 7
| Method | Path |
|---|---|
| GET | `/api/v1/verification-rules` |
| POST | `/api/v1/projects/{project_id}/verifications` |
| GET | `/api/v1/projects/{project_id}/verifications` |
| GET | `/api/v1/projects/{project_id}/verification-summary` |
| GET | `/api/v1/verifications/{verification_id}` |
| GET | `/api/v1/verifications/{verification_id}/history` |
| PUT | `/api/v1/verifications/{verification_id}` |
| POST | `/api/v1/verifications/{verification_id}/execute` |

### Phase 8
| Method | Path |
|---|---|
| POST | `/api/v1/projects/{project_id}/configurations` |
| GET | `/api/v1/projects/{project_id}/configurations` |
| GET | `/api/v1/configurations/{configuration_id}` |
| POST | `/api/v1/projects/{project_id}/drift-detection` |
| GET | `/api/v1/projects/{project_id}/drifts` |
| GET | `/api/v1/drifts/{drift_id}` |
| PUT | `/api/v1/drifts/{drift_id}` |
| GET | `/api/v1/projects/{project_id}/drift-summary` |

### Phase 9
| Method | Path |
|---|---|
| POST | `/api/v1/projects/{project_id}/risk-assessment` |
| GET | `/api/v1/projects/{project_id}/risks` |
| GET | `/api/v1/projects/{project_id}/risk-summary` |
| GET | `/api/v1/projects/{project_id}/remediation-plans` |
| GET | `/api/v1/risks/{risk_id}` |
| PUT | `/api/v1/risks/{risk_id}` |
| POST | `/api/v1/risks/{risk_id}/remediation` |

### Phase 10
| Method | Path |
|---|---|
| GET | `/api/v1/readiness-weights` |
| POST | `/api/v1/projects/{project_id}/readiness-assessment` |
| GET | `/api/v1/projects/{project_id}/readiness` |
| GET | `/api/v1/projects/{project_id}/readiness-history` |
| GET | `/api/v1/projects/{project_id}/readiness-summary` |
| GET | `/api/v1/readiness/{assessment_id}` |

> The brief wrote `/api/projects/...`. All routes use the `/api/v1` prefix established in
> Phase 2; changing it would break Phases 1–6. Each router docstring records this.

---

## 5. Algorithms

### 5.1 Verification (Phase 7)

Rule = `key`, `type`, `severity`, `evidence_categories`, `predicate`, `remediation`.
12 rules in `DEFAULT_RULES`.

Outcome mapping, in this order:

```
parse fails / wrong document kind   → NEEDS_REVIEW   (reason codes recorded)
predicate.matched is None           → NEEDS_REVIEW
predicate.matched is True           → PASSED
predicate.matched is False          → FAILED
no evidence at all                  → BLOCKED
```

The `is None` test **must** precede the truth test, or "unanswerable" collapses into
"failed".

State machine: `PENDING → IN_PROGRESS → {PASSED, FAILED, NEEDS_REVIEW, BLOCKED}`;
`FAILED → IN_PROGRESS` for re-tries; never back to `PENDING`. A manual `PASSED` override
requires admin + remarks ≥ 10 chars and is recorded as `manual_override`.

### 5.2 Drift (Phase 8)

Recursive walk over the union of keys, `sorted()` for determinism. Type-sensitive equality
(`type(a) is type(b)`) so `1` vs `True` and `100` vs `"100"` are not equal. Lists match by
`name` when every item is a named object, else by index.

Severity = **first match wins** over nine documented rows (`SEC-0`, `SEC-1`, `SEC-2`,
`RES-1`, `RES-2`, `CAP-1`, `CFG-1`, `CFG-2`, `CFG-3`, fallback `CFG-0`).

`SEC-0` exists because a test flipped `public_ingress_allowed: false → true` and the table
classified it merely HIGH: `SEC-1` only detected controls being switched **off**.

Idempotent: an equivalent OPEN record is reused; `RESOLVED`/`ACCEPTED_RISK` are never
touched; a reappearing difference creates a **new** row.

### 5.3 Risk (Phase 9)

`score = probability × impact`, both 1–5, `CHECK`ed in the database.
Bands: 1–4 LOW, 5–9 MEDIUM, 10–16 HIGH, 17–25 CRITICAL. Priority P1–P4 derived from level.

Source severity → axes (fixed, documented): CRITICAL (5,5)=25, HIGH (4,4)=16,
MEDIUM (3,3)=9, LOW (2,2)=4. Both axes move together, so no finding is silently promoted
or demoted.

Four generators only: failed verification, blocked verification (missing evidence),
`NEEDS_REVIEW` verification, HIGH/CRITICAL drift. `PENDING` verifications produce nothing.

Upsert: insert new, refresh `OPEN`/`ASSIGNED`/`IN_PROGRESS`, **never** reopen
`MITIGATED`/`CLOSED`/`ACCEPTED`.

No AWS SDK, no Terraform, no `subprocess`, no shell. Advice only.

### 5.4 Readiness (Phase 10)

`overall = Σ (weight_i × score_i / 100)`, weights summing to 100 (validated, configurable).

Per-dimension:
- evidence = present categories / total × 100
- verification dimension = passed / total × 100
- drift = `max(0, 100 − Σ penalty)`; CRITICAL 50, HIGH 25, MEDIUM 10, LOW 5
- risks = `max(0, 100 − Σ penalty)`; CRITICAL 50, HIGH 25, MEDIUM 10, LOW 5

**No data scores 0, never 100.** Six gates can only *lower* the level, capped at
`CONDITIONALLY_READY`: project `BLOCKED`, open CRITICAL security risk, failed mandatory
verification, `BLOCKED`/`NEEDS_REVIEW` mandatory evidence, drift never run, risk assessment
never run.

Staleness: SHA-256 `inputs_fingerprint` stored with each assessment; `GET` recomputes only
the fingerprint and reports `is_stale`. The stored score is never rewritten.

---

## 6. Permissions

Effective permission = **global role ∩ project access**.

| Action | ADMIN | ENGINEER | VIEWER |
|---|---|---|---|
| Read verifications / drifts / risks / readiness | yes | yes | yes |
| Create verification, execute it | yes | yes | 403 |
| Manual status override | yes | no | no |
| Upload configuration snapshot | yes | yes | 403 |
| Run drift detection | yes | yes | 403 |
| Acknowledge / resolve / accept drift | yes | yes | 403 |
| Run risk assessment | yes | yes | 403 |
| Update risk status, assign | yes | yes | 403 |
| Set risk `ACCEPTED` / `CLOSED` | yes (+note) | no | no |
| Run readiness assessment | yes | yes | 403 |

Invisible resource → **404**; visible but read-only → **403** `read_only_project`; wrong
role → **403** `insufficient_role`. The role gate answers before the project gate, matching
Phase 5's ordering. Every project id and resource id is authorised against the project the
row actually belongs to (no IDOR).

Audit: `verification_events` (append-only) and `remediation_tasks` record who did what.

---

## 7. Testing — actual results

All numbers below come from executed runs, not estimates.

| Suite | Result |
|---|---|
| `tests/test_verifications.py` | **25 passed** in 13.63 s |
| `tests/test_drift.py` | **20 passed** in 9.43 s |
| `tests/test_risks.py` | **27 passed** |
| `tests/test_readiness.py` | **24 passed** in 10.56 s |
| `tests/test_intelligence_integration.py` | **5 passed** (30 passed together with Phase 7 in 19.21 s) |
| **Full suite (Phases 1–10 + integration)** | **310 passed in 186.20 s** |
| Phase 1–6 baseline before this work | 209 passed — no regressions |
| `ruff check .` | `All checks passed!` |
| `alembic check` | `No new upgrade operations detected.` |
| `alembic current` | `7a92b97a3a54 (head)` |

101 new tests (25 + 20 + 27 + 24 + 5). Every test uses a fresh SQLite file via `tmp_path`
and an autouse `isolated_storage` fixture; `TestClient` is used as a context manager so the
lifespan runs.

### Tests that found real defects (not written to pass)

| Test | Defect it found | Fix |
|---|---|---|
| `test_public_ingress_turned_on_is_critical` | severity table only detected controls switched *off* | added `SEC-0` with `EXPOSURE_KEYWORDS`, evaluated first |
| `test_full_migration_intelligence_workflow` | auto-picked evidence was written into `evidence_id`, permanently pinning it | added `last_evidence_id`; migration `7a92b97a3a54` |
| `test_resolution_requires_a_note` | `new → resolved` was illegal, so the note check was unreachable | allowed `NEW → RESOLVED/ACCEPTED_RISK` directly, still note-gated |
| 14 failures in `test_risks.py` | tests registered verifications without executing them | a `PENDING` check is not a finding — corrected the tests, kept the rule |

### Values asserted by hand, not echoed from the code

`10.5` (weighted score), `66.67 %` (pass rate), `50.0` (drift dimension), risk scores
`25 / 16 / 20`, and a **100.0 score that is still `conditionally_ready`** because a
critical gate fired.

---

## 8. Known limitations

1. **No frontend.** The repository contains only `frontend/README.md`; there is no React
   application to integrate into. All six dashboards exist as REST endpoints with loading,
   error and empty states expressed in the response shapes, but no UI was built. This is
   reported honestly rather than claimed as done.
2. **Rules are fixed at import time.** `DEFAULT_RULES` is a `frozen` tuple. Adding a rule
   is a code change plus a test, not a database row. Deliberate for Phase 7 — a rule that
   can be edited in production without review is how "verified" loses meaning — but a
   future phase should add a curated, admin-approvable rule table.
3. **Evidence parsing is shallow.** Only JSON, CSV and UTF-8 text can prove a value. A PDF
   or PNG report yields `unsupported_format` → `NEEDS_REVIEW`. No OCR, no PDF table
   extraction.
4. **No secret scanning in evidence.** Uploading a file that contains credentials is not
   detected or warned about.
5. **Recursion depth.** The JSON walker relies on Python's recursion limit rather than an
   explicit depth cap; pathological nesting becomes a caught error, not a controlled
   message.
6. **Drift compares documents, not cloud APIs.** No AWS/Terraform discovery — input is JSON
   supplied by a user. Live discovery needs credentials and is out of scope.
7. **Readiness weights are per-request, not persisted per project.** A project has no
   "agreed weighting" record; each assessment stores the weights it used, so history is
   exact, but there is no single source of truth for "our weights".
8. **No scheduled re-assessment.** Staleness is reported, not acted on — no background job
   recomputes. That is a deliberate Phase 10 boundary; a job that rewrites scores without
   a human would undermine the append-only design.
9. **Single-node SQLite in dev.** PostgreSQL is supported by the models (JSON columns,
   `native_enum=False`, named constraints) but was not exercised against a live PostgreSQL
   instance in this environment.

---

## 9. Setup and verification

### From a clean clone

```powershell
git clone https://github.com/Divakar-v-cse/TransitionProof.git
cd TransitionProof\backend

python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

Expected final line resembles `Successfully installed fastapi-... sqlalchemy-... alembic-...`

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
```

Expected: five `Running upgrade ...` lines, ending
`Running upgrade 598ce1f8b855 -> 7a92b97a3a54, verification last_evidence_id`.

```powershell
.\.venv\Scripts\python.exe check_setup.py
```

Expected: `No blocking problems. 0 warning(s).`

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Expected: `310 passed` (allow ~3 minutes; the run takes longer than the default 150 s
foreground timeout, so prefer `run_in_background`).

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m alembic check
```

Expected: `All checks passed!` and `No new upgrade operations detected.`

### Run the API

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000/docs> — 41 paths, 8 Phase 7 operations, 8 Phase 8, 7 Phase 9,
6 Phase 10.

### Rolling back (dev only)

```powershell
.\.venv\Scripts\python.exe -m alembic downgrade -1
```

Safe in the narrow sense that it removes only the newest column. Each earlier `downgrade()`
drops tables and therefore destroys history — never run it against data you cannot lose,
and never "recreate" a database holding real records.

### Database safety

Before the first migration the dev database was copied to
`backend/transitionproof.db.bak-before-phase7` (118,784 bytes). `.gitignore` now contains
`*.db`, `*.sqlite3` and `*.db.bak*`, so neither the live database nor its backup can be
committed.

---

## 10. Files

**Created — engines (pure):** `app/verification/rules.py`, `drift.py`, `risks.py`,
`readiness.py`, plus `app/verification/__init__.py` if absent.

**Created — models:** `app/models/verification.py`, `configuration.py`, `risk.py`,
`readiness.py`.

**Created — schemas:** `app/schemas/verification.py`, `configuration.py`, `risk.py`,
`readiness.py`.

**Created — services:** `app/services/verification.py`, `configuration.py`, `risk.py`,
`readiness.py`.

**Created — routers:** `app/api/v1/verifications.py`, `configurations.py`, `risks.py`,
`readiness.py`.

**Created — core:** `app/core/assessment_enums.py` (all enums, four state machines, scale
constants).

**Created — migrations:** the five revisions in §3.

**Created — tests:** `tests/test_verifications.py`, `test_drift.py`, `test_risks.py`,
`test_readiness.py`, `test_intelligence_integration.py`.

**Created — docs:** `docs/PHASE-7-TO-10-PREREQUISITE-AUDIT.md`, `PHASE-7-GUIDE.md`,
`PHASE-8-GUIDE.md`, `PHASE-9-GUIDE.md`, `PHASE-10-GUIDE.md`, this report.

**Modified:** `app/models/__init__.py` (7 new models + `__all__`), `app/models/project.py`
(5 relationships + TYPE_CHECKING imports), `app/api/v1/router.py` (4 new routers),
`.gitignore` (`*.db.bak*`).

No Phase 1–6 file lost behaviour. No existing table was altered. No existing record was
deleted.

---

## 11. Integration guarantees

| Guarantee | Mechanism |
|---|---|
| A new evidence upload makes a blocked check runnable | `_select_evidence` picks the newest suitable file unless one is pinned; `last_evidence_id` is only an observation |
| A corrected upload can change a verdict | nothing is auto-pinned (the bug this replaced) |
| Re-running drift is safe | equivalent open records are reused; settled records untouched |
| A mitigated risk is not reopened | `SETTLED_RISK_STATUSES` are never refreshed |
| Stale readiness is visible | `inputs_fingerprint` + `is_stale` on every read |
| History is never rewritten | append-only `verification_events` and `readiness_assessments` |
| Modules run independently | four separate services and 32 endpoints; no mega-endpoint |
| No circular imports | engines import only `app.core`; readiness reads tables, not services |
