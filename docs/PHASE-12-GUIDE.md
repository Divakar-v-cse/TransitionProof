# Phase 12 — Audit History and Reports

**Status:** complete. **Verified by:** 19 automated tests (`tests/test_reports.py` 12,
`tests/test_audit_coverage.py` 7) plus the full backend suite. **Kannada in every section.**

---

## 1. What this phase is

Two promises that a migration-verification product cannot ship without:

1. **A trail.** Every meaningful action leaves a row that nobody can edit or delete.
2. **A snapshot.** A report that says what was true at the moment it was generated, and
   proves it later even if the project has moved on.

Phase 12 adds both, and then expands the trail so it covers the activities that actually
happen (project, evidence, verification, configuration, drift, risk, remediation,
readiness) rather than only the two that were easy to wire first.

**Kannada.** ಎರಡು ಭರವಸೆ: (1) ಪ್ರತಿ ಕೆಲಸವೂ ದಾಖಲಾಗಬೇಕು, ಯಾರೂ ಬದಲಾಯಿಸಲಾಗದಂತೆ.
(2) Report ಒಮ್ಮೆ ತೆಗೆದರೆ ಅದು ಆ ಕ್ಷಣದ ಸತ್ಯ - ನಂತರ ಏನೇ ಬದಲಾದರೂ ಆ report ಬದಲಾಗದು.

---

## 2. Data model

```python
# app/models/audit.py
class AuditLog(Base):
    id          ── integer primary key
    user_id     ── FK users.id, ON DELETE SET NULL   (the actor may be removed; the act stays)
    username    ── denormalised copy, so the row still names a person after a user is gone
    project_id  ── FK projects.id, ON DELETE CASCADE  (a project's own history dies with it)
    action      ── "verification.executed", "risk.assessed", ...
    entity_type ── "verification", "risk", "configuration_snapshot", ...
    entity_id   ── the row it refers to
    description ── one human sentence
    payload     ── small JSON dict, scrubbed (named `payload`, not `metadata`:
                   `metadata` is reserved by SQLAlchemy's declarative base)
    timestamp   ── server default, indexed
```

```python
class Report(Base):
    id, project_id, format ("pdf" | "csv" | "json")
    file_name, content (LargeBinary), size_bytes
    checksum      ── SHA-256 of the bytes, hex
    generated_by, created_at
```

Both models set `relationship(..., viewonly=True)`. The reason is in the commit history: a
reverse relationship on `MigrationProject` could not be anchored reliably, and a
`viewonly` forward relationship gives the same read convenience without asking the parent
model to know about audit rows.

**Kannada.** `username` ಅನ್ನು ಪ್ರತ್ಯೇಕವಾಗಿ ಇಟ್ಟಿದ್ದೇವೆ - ಬಳಕೆದಾರನನ್ನು ಅಳಿಸಿದರೂ ದಾಖಲೆಯಲ್ಲಿ
ಹೆಸರು ಉಳಿಯುತ್ತದೆ. `payload` ಎಂದು ಹೆಸರಿಟ್ಟಿದ್ದೇವೆ ಏಕೆಂದರೆ `metadata` ಎಂಬ ಪದ SQLAlchemy ಗೆ
ಮೀಸಲು.

---

## 3. Recording (`app/services/audit.py`)

```python
def record(db, *, action, actor=None, project_id=None, entity_type=None,
           entity_id=None, description=None, payload=None, commit=False) -> AuditLog | None:
    """Write one audit row. Never raises: see the module docstring."""
```

Three rules, each with a reason:

| Rule | Reason |
|---|---|
| **Never raises.** On failure it logs and calls `db.rollback()`. | The upload already succeeded. Failing the request to punish bookkeeping is worse than a missing row. |
| **Scrub before insert.** `_FORBIDDEN_KEYS` drops keys containing `password, token, secret, authorization, api_key, content`. Only scalars and scalar lists survive. | A payload is metadata. If a caller ever passes a document body, it must not land in a table that is copied into reports. |
| **`commit=True` at every call site.** | `record()` otherwise only flushes. `get_db` closes the session without committing, so a flushed row is silently discarded at the end of the request. This was a real defect found while writing the coverage tests. |

**The commit detail is the one worth remembering.** Every hook sits *after* the business
`db.commit()`, so `commit=True` writes the audit row as its own durable transaction and
cannot resurrect or roll back the action it describes.

**Kannada.** `commit=True` ಇಲ್ಲದಿದ್ದರೆ ಸಾಲು ಬರೆದಂತೆ ಕಾಣುತ್ತದೆ, ಆದರೆ request ಮುಗಿದಾಗ
session ಮುಚ್ಚಿ ಸಾಲು ಹೋಗುತ್ತದೆ. ಇದು ನಿಜವಾದ ದೋಷ - ಪರೀಕ್ಷೆ ಹಿಡಿದಿತ್ತು.

---

## 4. What is audited (13 actions)

| Action | Written by | Payload |
|---|---|---|
| `project.created` | `services/projects.py` | — |
| `project.updated` | `services/projects.py` | `{"fields": [...]}` |
| `evidence.uploaded` | `services/evidence.py` | `{"file_name", "size_bytes"}` |
| `evidence.updated` | `services/evidence.py` | `{"fields": [...]}` |
| `evidence.deleted` | `services/evidence.py` | — |
| `verification.executed` | `services/verification.py` | `{"rule_key", "status"}` |
| `configuration.snapshot_created` | `services/configuration.py` | `{"version"}` |
| `drift.detected` | `services/configuration.py` | `{"created", "reused"}` |
| `drift.status_changed` | `services/configuration.py` | `{"status"}` |
| `risk.assessed` | `services/risk.py` | `{"created", "updated"}` |
| `risk.updated` | `services/risk.py` | `{"fields": [...]}` |
| `remediation.created` | `services/risk.py` | `{"risk_id"}` |
| `readiness.assessed` | `services/readiness.py` | `{"score"}` |
| `report.generated`, `report.downloaded` | `api/v1/reports.py` | format / report id |

What is deliberately **not** audited: reads (except a report download), login attempts, and
anything inside a pure engine. Reads would multiply the table by the number of page views
and bury the signal; login auditing belongs with the auth module's own logging until it has
a retention policy.

**Kannada.** 13 ಕ್ರಿಯೆಗಳು ದಾಖಲಾಗುತ್ತವೆ. ಓದುವುದನ್ನು ದಾಖಲಿಸಿಲ್ಲ - ಇಲ್ಲದಿದ್ದರೆ ಪ್ರತಿ ಪುಟ
ತೆರೆಯುವಿಕೆಯೂ ಒಂದು ಸಾಲಾಗಿ ನಿಜವಾದ ಮಾಹಿತಿ ಮುಳುಗುತ್ತದೆ.

---

## 5. Reading the trail

```
GET /api/v1/projects/{project_id}/audit-logs?action=risk&limit=50&offset=0&since=…&until=…
```

- Requires project access. **Invisible project → 404**, never 403: a 403 would confirm the
  project exists.
- `action` is a **prefix** match (`risk` matches `risk.assessed` and `risk.updated`).
- Newest first, `ORDER BY timestamp DESC, id DESC`. The id tiebreak matters: SQLite's
  timestamp resolution is coarse enough that two rows in the same request can tie.
- Response: `{items, total, limit, offset}`.

There is **no** `PUT`/`DELETE` route for a log entry. An audit trail you can edit proves
nothing, so the absence is the feature.

**Kannada.** ಪ್ರಾಜೆಕ್ಟ್ ಕಾಣದಿದ್ದರೆ 404 (403 ಅಲ್ಲ) - 403 ಎಂದರೆ "ಇದೆ, ಆದರೆ ನಿಷೇಧ" ಎಂದು
ಹೇಳಿದಂತೆ. ದಾಖಲೆ ಬದಲಾಯಿಸುವ API ಇಲ್ಲವೇ ಇಲ್ಲ.

---

## 6. Reports: one snapshot, three formats

```
POST /api/v1/projects/{id}/reports/generate   {"format": "pdf" | "csv" | "json"}  -> 201
GET  /api/v1/projects/{id}/reports                                              -> page
GET  /api/v1/reports/{report_id}                                                -> metadata
GET  /api/v1/reports/{report_id}/download                                       -> bytes
```

Generation:

1. `build_snapshot(db, project)` reads the project **once**: counts, verification summary,
   open drifts, open risks, latest readiness assessment, evidence inventory.
2. `render(snapshot, format, title)` turns that dict into bytes.
3. The bytes are stored with `checksum = sha256(content).hexdigest()` and `size_bytes`.
4. A fresh row is inserted. **A second run never overwrites the first.**

| Format | Renderer | Shape |
|---|---|---|
| JSON | `_render_json` | the snapshot dict, indented, UTF-8 |
| CSV | `_render_csv` | `section,key,value` rows — flattens nested dicts, quotes every field |
| PDF | `_render_pdf` | reportlab, imported **inside** the function so the API starts without it |

Download sets:

```
Content-Type:        application/pdf | text/csv | application/json
Content-Disposition: attachment; filename="<report.file_name>"
X-Report-Checksum:   <sha-256 hex>
```

The header exists so a caller can prove the bytes they received are the bytes stored —
which is exactly what `test_download_checksum_matches_the_stored_hash` checks.

**Why store the bytes at all?** A "report" regenerated on download is a different document
each time: the project may have changed, and the reader has no way to know. Storing bytes
makes the report a fact rather than a view. The cost is disk; for a portfolio product that
is the right trade.

**Kannada.** Report ಒಮ್ಮೆ ಸೃಷ್ಟಿಸಿದ ಮೇಲೆ ಬದಲಾಗುವುದಿಲ್ಲ. ಎರಡನೇ ಸಲ ತೆಗೆದರೆ ಹೊಸ ಸಾಲು.
ಡೌನ್‌ಲೋಡ್‌ನಲ್ಲಿ `X-Report-Checksum` ಇರುತ್ತದೆ - ಸಿಕ್ಕ ಫೈಲ್ ನಿಜವೋ ಎಂದು ಪರೀಕ್ಷಿಸಲು.

---

## 7. Tests

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest tests\test_reports.py tests\test_audit_coverage.py -q
```

**`tests/test_reports.py` — 12 tests, request level**

| Test | Requirement it covers |
|---|---|
| `test_executing_a_verification_writes_an_audit_row` | audit on action |
| `test_audit_rows_never_contain_secrets` | forbidden *keys* and value shapes (JWT prefix, 64-hex, length) |
| `test_audit_and_reports_for_an_invisible_project_return_404` | project-scoped 404 |
| `test_audit_history_can_be_filtered_and_paged` | retrieval, filter, paging |
| `test_each_format_produces_real_bytes[pdf,csv,json]` | PDF / CSV / JSON generation (3 cases) |
| `test_viewer_is_read_only_for_reports` | viewer 403 on generate |
| `test_download_checksum_matches_the_stored_hash` | checksum + headers |
| `test_a_report_is_immutable_and_a_second_run_creates_a_new_row` | snapshot semantics |
| `test_missing_report_is_a_clean_404` | error shape |
| `test_report_payload_reflects_stored_project_state` | the report says what the DB says |

**`tests/test_audit_coverage.py` — 7 tests, coverage level**

One realistic workflow (create → rename → upload → update metadata → execute a check →
two snapshots → detect drift → assess risk → resolve drift → update risk → add remediation →
assess readiness) then asserts the trail accounts for all of it:

| Test | Proves |
|---|---|
| `test_a_full_workflow_writes_one_row_per_action` | all 12 workflow actions appear; newest is `readiness.assessed` |
| `test_every_row_names_its_actor_and_target` | no orphan rows: every row has actor, project, timestamp |
| `test_the_trail_never_stores_file_content_or_credentials` | no forbidden key, payload < 500 chars, document body never present |
| `test_the_trail_survives_an_action_that_fails` | a 409 writes nothing |
| `test_a_non_member_cannot_read_the_trail_and_gets_404` | engineer outsider → 404 |
| `test_a_viewer_member_can_read_the_trail` | viewer member → 200 (read-only role may read) |
| `test_the_trail_can_be_narrowed_to_one_activity` | `?action=readiness` returns only that action |

**Actual result:**

```
12 passed        (test_reports.py)
 7 passed        (test_audit_coverage.py)
19 passed
```

Two test-design notes, because both cost real time and both were instructive:

1. **A fixture coupling trap.** `admin_client`, `engineer_client` and `viewer_client` all
   wrap the *same* `db_client`, so asking for two of them in one test overwrites the
   `Authorization` header. Every test here takes one client and switches identity with an
   explicit `headers=` argument.
2. **Gate order.** A viewer is rejected by the **role gate before the project gate**, so a
   viewer asking about an invisible project gets 403, not 404. That is correct product
   behaviour — the test asserted 404 first and was wrong — so the "outsider" in the 404 test
   is an engineer, while a separate assertion keeps the viewer's 403 pinned.

**Kannada.** ಎರಡು ಪಾಠ: ಒಂದೇ client fixture ಎರಡು ಸಲ ಬಳಸಿದರೆ header ಬದಲಾಗುತ್ತದೆ. ಮತ್ತು
viewer ಗೆ ಯಾವಾಗಲೂ 403 - ಏಕೆಂದರೆ role ಪರಿಶೀಲನೆ ಮೊದಲು ಬರುತ್ತದೆ. ಪರೀಕ್ಷೆಯೇ ತಪ್ಪಾಗಿತ್ತು,
code ಅಲ್ಲ.

---

## 8. Migration

```
backend/migrations/versions/94f0ac658d5c_audit_logs_and_reports.py
  upgrade():   create audit_logs, create reports, two composite indexes on (project_id, timestamp)
  downgrade(): drop both tables
```

Applied in order by `alembic upgrade head`; `alembic check` reports no drift between models
and migrations.

**Kannada.** ಒಂದೇ migration. `alembic check` ಹೇಳುತ್ತದೆ - model ಮತ್ತು migration ನಡುವೆ ವ್ಯತ್ಯಾಸ ಇಲ್ಲ.

---

## 9. Limits, stated honestly

| Limit | Consequence |
|---|---|
| No retention policy | `audit_logs` grows without bound; a real deployment needs a partition or archive job |
| No audit of reads | "who looked at this project" cannot be answered |
| Reports are never pruned | stored bytes accumulate per generation |
| `report.downloaded` is best-effort | a failed insert leaves a download with no row (logged) |
| No signature on reports | the checksum proves integrity on the wire, not authenticity |

**Kannada.** ಮಿತಿಗಳನ್ನು ಮುಚ್ಚಿಡಲಿಲ್ಲ: ಹಳೆಯ ದಾಖಲೆಗಳನ್ನು ಅಳಿಸುವ ವ್ಯವಸ್ಥೆ ಇಲ್ಲ, ಓದುವಿಕೆಯ
ದಾಖಲೆ ಇಲ್ಲ, report ಗೆ cryptograhic signature ಇಲ್ಲ.
