# Architecture Decision Log

Short records of decisions that are expensive to reverse. Format: context,
decision, consequence. Interviewers like this file because it shows judgement,
not just code.

---

## ADR-001 - Verify uploaded evidence instead of probing live infrastructure

**Context.** The product must answer "what evidence proves this migration is
ready?". A tempting shortcut is to call AWS APIs directly and check things live.

**Decision.** The core engine verifies *uploaded evidence*. Live collection is a
separate, explicitly configured, read-only capability added later.

**Consequences.**
- Results are reproducible and auditable: the same evidence always yields the
  same verdict, and a report from last month can be re-explained.
- No production credentials are needed to use the product, so onboarding is safe.
- The product is honest: it never implies live AWS verification it did not do.
- Cost: verification quality depends on the evidence the team uploads, which is
  why "missing evidence" is a first-class status rather than an error.

---

## ADR-002 - `NOT_VERIFIED` is excluded from the score denominator

**Context.** A score of `0/0` is undefined, and counting missing evidence as
failure would let a team improve its score by deleting evidence they cannot pass.

**Decision.** Exclude `NOT_VERIFIED` from the denominator; show the count
separately and permanently in the UI and in every report.

**Consequences.**
- The score describes the evidence that exists, honestly.
- A project cannot inflate its score by withholding evidence, because the
  unverified count is always displayed next to the percentage and the report
  lists each gap with remediation guidance.
- `0/0` is rendered as "No verifiable evidence yet", never as `100%` or `0%`.

---

## ADR-003 - Readiness is a gate, not only a number

**Context.** A migration can score 96% while the backup restore test failed.

**Decision.** `production_ready` requires score >= 90 **and** zero failed
checks of severity `CRITICAL`. The gate result is stored with the snapshot.

**Consequences.** A single critical failure cannot be averaged away. The UI must
always show the gate separately from the percentage, otherwise the number lies.

---

## ADR-004 - SQLite in development, PostgreSQL in production, one URL to switch

**Context.** A beginner should not need a database server to start, but the
project must be credible for production.

**Decision.** SQLAlchemy 2.0 models written dialect-neutral; `DATABASE_URL` is
the only difference. SQLite-specific behaviour is avoided (no SQLite-only
functions in queries, no reliance on loose typing).

**Consequences.** Zero-install onboarding; the PostgreSQL path is a config change
plus a migration run. Alembic migrations are introduced in Phase 3 rather than
`create_all()`, so the production path is exercised from the start.

---

## ADR-005 - Stateless JWT instead of server sessions

**Context.** The frontend is a separate origin and the backend will run behind a
load balancer on more than one instance.

**Decision.** HS256 JWT carrying `sub`, `role`, `jti`, `iat`, `exp`, `iss`, `aud`,
`type`. No server-side session store. Short expiry (60 minutes), re-login on expiry.

**Consequences.** Any instance can validate any request; horizontal scaling works
without sticky sessions. Trade-off: logout cannot delete a token, so
**ADR-008** adds a `jti` deny-list. Still true: "log out everywhere" is not
supported - that needs a per-user `token_version`.

---

## ADR-008 - Logout is a `jti` deny-list, not a client-side delete

**Context.** Phase 4 requires a logout strategy that actually works. ADR-005's
stateless token means there is nothing to delete on the server.

**Decision.** `POST /api/v1/auth/logout` writes the token's `jti` to `revoked_tokens`
with the token's own `expires_at`. `get_current_user` checks that table before loading
the user. `purge_expired` deletes rows once the token would have expired anyway.

**Consequences.** Logout takes effect on the very next request, on every instance,
because the check is a primary-key lookup on shared state we already have. Cost: one
extra indexed read per authenticated request, and a table bounded by "logouts inside
one token lifetime". Alternatives rejected: no revocation (a stolen laptop is a
60-minute incident, not a 0-minute one) and an allow-list (a session table in disguise,
which defeats the reason for JWTs).

---

## ADR-009 - Argon2id for passwords, with transparent rehash

**Context.** Phase 4 requires Argon2 explicitly; `passlib`+`bcrypt` was the earlier
plan.

**Decision.** `argon2-cffi` with library defaults (`m=65536`, `t=3`, `p=4`). The salt
and cost parameters live inside the hash string, so there is no `salt` column.
`needs_rehash` upgrades a stored hash during login, when the plaintext is available.

**Consequences.** Memory-hard hashing makes GPU cracking expensive; raising the cost
policy later does not force a password reset. Cost: ~50 ms per login, and the
`argon2-cffi` C extension must be installable on Windows (wheels exist). Verification
is constant-time via the library - comparing strings with `==` would be a subtle bug.

---

## ADR-010 - Authorisation reads the role from the database, not from the token

**Context.** The `role` claim is a snapshot from login time.

**Decision.** `get_current_user` loads the user row on every request; `require_roles`
checks `user.role`. The claim is kept for diagnostics only.

**Consequences.** Demotion and deactivation are immediate, with no token rotation
needed - which matters for an audit product where "who could do what, when" must be
accurate. Cost: one indexed `SELECT` per request, which is also needed for `is_active`.
Also fixed by policy: **401 is checked before 403**, so an anonymous caller learns
nothing about which roles an endpoint expects.

---

## ADR-011 - Deactivate users, never delete them; the first user is an admin

**Decision.** No `DELETE /users/{id}`. `PATCH {"is_active": false}` blocks login and all
existing tokens. Guards prevent self-demotion, self-deactivation, and demoting the last
admin. The first registration in an empty installation becomes ADMIN, logged at WARNING.

**Consequences.** Evidence, verification runs and audit rows in later phases always
reference a real person, so history stays intact and access is reversible. The bootstrap
rule is what makes a fresh installation usable at all; on a public deployment it is
replaced by an out-of-band seeded admin, which is documented rather than assumed.

---

## ADR-012 - Two-dimensional authorisation: global role AND project access

**Context.** Phase 4 authorised by role alone. Every engineer could edit every project,
which is wrong for a multi-team organisation: the newest hire could change another
team's cutover plan.

**Decision.** Keep the global role as a **ceiling**, add per-project access as a **door**:

- `migration_projects.owner_id` (NOT NULL, FK RESTRICT) - one accountable person;
- `project_members(project_id, user_id)` with `UNIQUE(project_id, user_id)` - additional
  grants, managed by admins only;
- `can_view` / `can_edit` in the service, applied by every endpoint;
- visibility is a **SQL predicate** in both the page query and the `COUNT(*)`, so
  pagination and `total` stay truthful.

**Consequences.** Correct least-privilege with three roles and no per-project role
matrix (an over-engineered axis for a three-role product). Cost: an extra join on list
queries, and every new project-scoped endpoint must call the two helpers - the tests
enforce that. Alternative rejected: a per-project role enum (owner/editor/viewer per
project), which multiplies the permission surface by the number of projects.

---

## ADR-013 - An invisible project is a 404, not a 403

**Decision.** A project the caller cannot see returns `404 not_found`. A project the
caller can see but may not modify returns `403`.

**Consequences.** The API does not confirm the existence of other teams' migrations - no
existence oracle, no way to enumerate project ids. 403 stays meaningful: it only ever
means "you can see this and still may not". Same principle as Phase 4's indistinguishable
login failures.

---

## ADR-014 - Status is a state machine, and `completed` is an admin sign-off

**Decision.** Five statuses (`draft`, `in_progress`, `under_verification`, `completed`,
`blocked`) with transitions declared as one dict in `core/enums.py`. Illegal moves return
`409 invalid_status_transition` naming the allowed next statuses; `completed` is terminal;
only an admin may set `completed`. Every project response includes `allowed_transitions`.

**Consequences.** "Completed" cannot be claimed without passing verification, which is the
product's core promise; the UI cannot re-implement the graph differently because it reads
the graph from the API. Cost: a valid business need ("reopen a completed project") needs a
new explicit action with its own audit entry, which is the right price for immutable
history.

---

## ADR-015 - Changing the status vocabulary as a data migration

**Context.** Phase 5 replaced `planning`/`verification`/`ready_for_review`/`on_hold` with
`draft`/`under_verification`/`blocked`. Autogenerate diffs schema, not meaning.

**Decision.** Hand-write the migration: add columns nullable, `UPDATE` each old status to
its new value, backfill `owner_id` to the lowest user id (the bootstrap admin), then
tighten to NOT NULL, add the FK and indexes. Provide a real `downgrade()` and state which
parts are lossy. Test on a copy first (`Copy-Item transitionproof.db ...`), then apply.

**Consequences.** No table dropped, no data lost, and `alembic check` stays clean.
`application_name` and `migration_date` remain NULL for legacy rows instead of being
backfilled with invented values - in an evidence-based product, a fabricated value is
worse than a visible gap.

---

## ADR-006 - Uploaded files are stored under generated names, never executed

**Context.** Users upload JSON, logs, CSV, PDF and screenshots from a migrated
estate. That is untrusted input by definition.

**Decision.** Store as `<uuid4>.<safe_extension>` inside a storage root that is
outside any served static directory. Keep the original name only as database
metadata. Validate extension, declared MIME type, magic bytes and size. Never
`eval`, `exec`, `subprocess`, or import an uploaded file.

**Consequences.** Path traversal and malicious-name attacks are structurally
impossible, and a stored file cannot influence the running process beyond being
parsed as data.

---

## ADR-007 - Verification runs are immutable snapshots

**Decision.** A `VerificationRun` and its `CheckResult` rows are append-only.
Re-running a verification creates a new run.

**Consequences.** Audit history and reports stay truthful; a report can always be
reproduced from stored facts. Storage grows with run count, which is acceptable
and prunable by policy.

---

## ADR-016 - Storage sits behind a four-method interface with no filesystem types

**Context.** Phase 6 must store files now, on disk, and move to S3 later without rewriting the
evidence module. A `Path` is a filesystem concept; S3 has no paths.

**Decision.** `StorageBackend` (a `Protocol`) exposes exactly `save(stream, *, project_id,
extension, max_bytes) -> StoredObject`, `iter_chunks(key) -> Iterator[bytes]`, `exists(key)`,
`delete(key)`. No method returns or accepts a path. `get_storage()` is the only place that knows
which backend is in use, and it is intentionally **not** cached, so tests can redirect it.

**Consequences.** Adding S3 is one new class plus a branch in `get_storage()`; the service,
router and tests are untouched. Downloads stream either way, so a 10 MB file never sits in
memory. Cost: the local backend must open and close a file per chunk sequence rather than hand
back a path - a negligible overhead that buys portability.

---

## ADR-017 - Never trust the client's MIME type; three checks, and `octet-stream` means "unspecified"

**Context.** The filename and `Content-Type` of an upload are chosen by the client. A first
implementation compared the declared type against an allow-list computed from the extension.
A live run with PowerShell (`Invoke-WebRequest -Form`) and `curl -F` showed that both send
`application/octet-stream` for **every** file, so every legitimate upload was refused with
`422 mime_mismatch` while the unit tests were green (`TestClient` sends whatever type the test
declares).

**Decision.** Three independent checks in this order: extension allow-list (deny by default),
declared-MIME consistency, then the **actual leading bytes** against the file's real signature.
`application/octet-stream` is treated as "the client did not say" and is accepted for every
type; a *specific* wrong claim (`.pdf` sent as `text/html`) is still refused. For those
requests the signature check is the sole authority.

**Consequences.** Real clients work. Refusing `octet-stream` would have blocked legitimate
uploads while stopping no attacker, who can send any header they like. Two regression tests
pin both halves of the rule. The remaining honest gap: a client that sends the *correct* label
for the wrong bytes is caught by the signature check, not by the header - which is exactly the
division of responsibility intended.

---

## ADR-018 - Metadata in the database, bytes in storage, and `storage_key` never leaves the server

**Decision.** Each evidence row holds facts about the file (name, determined MIME type, size,
SHA-256, category, uploader, timestamps); the bytes live at an opaque key
`evidence/<project_id>/<uuid4><ext>`. `storage_key` is excluded from `EvidenceRead` by
construction (a response schema is a whitelist), and downloads always go through
`/evidence/{id}/download`, which re-authorises on every request.

**Consequences.** Backups stay small, `SELECT` never drags megabytes, and a client cannot learn
or guess the disk layout, so a storage path can never be used as a capability. Because the
pointer is opaque and server-side, moving to S3 changes no client behaviour.

---

## ADR-019 - Duplicate detection is per project, on SHA-256, backed by a unique constraint

**Context.** The same file uploaded twice would be counted twice by a future verification run,
so a readiness report could show the same proof twice.

**Decision.** `UNIQUE(project_id, checksum)` on the table, a friendly service pre-check that
returns `409 duplicate_evidence` with `details.evidence_id`, and deletion of the newly written
copy whenever the duplicate is detected.

**Consequences.** Two identical uploads racing cannot both commit - the constraint, not the
pre-check, is the guarantee. The same bytes may legitimately exist in two different projects,
so the uniqueness is scoped to the project. The pre-check exists only to give a better message
and to avoid a pointless insert; it is never relied on for correctness.

---

## ADR-020 - Two stores, no transaction: order every failure path, and delete row-first

**Context.** A database row and a file on disk cannot be committed atomically. Every failure
mode leaves them disagreeing unless the code says otherwise: file written then insert fails
(orphan file), row committed then write fails (row that 404s), duplicate detected after writing
(two files, one row), upload rejected mid-stream (half a file).

**Decision.** The upload pipeline is ordered so nothing is written until every cheap check has
passed, and **every failure path deletes the file it just wrote** - including
`BaseException`, which covers a client disconnect. Delete does the opposite: remove the row and
commit first, then remove the bytes, logging a storage failure instead of raising it.
`download` checks `exists()` before starting a `StreamingResponse`, so a missing file is a clean
`404 storage_missing`, not a truncated `200`.

**Consequences.** The worst outcome of a failed delete is an unreachable file that a
reconciliation job can find; the worst outcome of the alternative ordering would be an API that
advertises evidence nobody can download. That is a deliberate preference for the invisible
failure over the visible lie.

---

## Phase 7-10 decisions

### ADR-021 - Drift severity is a first-match-wins table, and the code is stored on every row

**Decision.** pp/verification/drift.py holds nine ordered SeverityRule rows (SEC-0,
SEC-1, SEC-2, RES-1, RES-2, CAP-1, CFG-1, CFG-2, CFG-3) plus a CFG-0 fallback. The first
matching row decides the severity, and its code plus reason text is persisted in
drift_records.severity_reason.

**Why.** The brief forbids arbitrary severity without a documented rule. A table is
reviewable by a non-programmer, testable one row at a time, and answerable after the fact:
"why is this critical?" is a lookup on the row, not an investigation.

**Consequence.** Adding a severity class is a table edit plus a test. SEC-0 exists because
a test flipped public_ingress_allowed false to true and the original table - which only
detected controls being switched off - called it merely HIGH.

### ADR-022 - No measurement scores 0, never 100

**Decision.** Every readiness dimension with no underlying data scores 0 with an
explanatory detail string, and never-run drift or risk assessment produces a blocking
reason.

**Why.** "We found no problems" and "we never looked" are opposite claims. The default
100 - 0 findings = 100 asserts the first when the truth is the second. A project that has
uploaded nothing must score near zero.

**Consequence.** A brand-new project legitimately scores 0. That is the honest answer and
is documented in the guide so it is not mistaken for a bug.

### ADR-023 - Safety gates can only lower a verdict, and stop at CONDITIONALLY_READY

**Decision.** Six gate conditions cap the level at CONDITIONALLY_READY; they never raise
a level, and they never force NOT_READY.

**Why.** A weighted average of 90 can hide a single 0 that means "encryption is off". The
cap prevents the word READY from being printed while a named blocker is open. Stopping at
CONDITIONALLY_READY rather than NOT_READY avoids overstating what is known: the
project may be fine, but it cannot be declared ready.

**Consequence.** A 100.0 score with a failed mandatory check returns conditionally_ready.
This is asserted by a test, because the behaviour is easy to regress.

### ADR-024 - Staleness is a fingerprint compared on read, never a recomputation

**Decision.** Each readiness assessment stores a SHA-256 inputs_fingerprint. GET
recomputes only the fingerprint of current inputs and sets is_stale. The stored score is
never rewritten and never recomputed on read.

**Why.** Recomputing on read would make a stored snapshot and a fresh number disagree under
the same id. Two truths sharing one identifier is worse than a stale number that admits it
is stale. A hash also avoids false alarms: a re-upload that changes no value produces the
same fingerprint.

**Consequence.** History is append-only and each row remains a faithful record of what was
true when it was written.

### ADR-025 - Risk upsert never reopens a human decision

**Decision.** Re-running assessment inserts new risks and refreshes
OPEN/ASSIGNED/IN_PROGRESS. MITIGATED, CLOSED and ACCEPTED are never modified.

**Why.** A machine that reopens a risk a human closed teaches everyone to ignore the risk
list within a week. If the problem genuinely returns, the source changes first (a resolved
drift reappearing creates a new drift row), so a new risk appears naturally.

**Consequence.** Dismissing a risk is durable. Reversing it requires the underlying evidence
to change, which is exactly the audit trail you want.

### ADR-026 - Risk identity is a text dedupe_key column, not a unique index on source_id

**Decision.** isks carries dedupe_key (text, UNIQUE(project_id, dedupe_key)) built
from the identifying fields of the finding.

**Why.** In SQL, NULL is never equal to NULL, so a unique index over
(project_id, source_type, source_id) does not dedupe rows whose source is NULL - and
missing-evidence risks have no source row at all. A non-null text key makes the constraint
actually work.

**Consequence.** Re-running assessment is idempotent for every risk, including those with no
source row.
