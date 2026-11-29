# Phase 7 — Verification Engine (Complete Beginner Guide)

> Read this with the code open in a second window. Every code block below is copied
> from `backend/` exactly as it runs today. If you change the code, change this guide.

---

## 1. What problem does this phase solve?

A migration is a claim: *"The new environment is safe."* Phase 6 gave you a place to
**store proof** (a PDF, a JSON export, a CSV report). Storing proof is not the same as
checking it.

Phase 7 is the checker. It takes one question ("Is TLS enabled?"), one file, and
produces one of six honest answers.

**Simple English.** A verification engine reads your evidence file, pulls out a value,
compares it to the requirement, and writes down what it found.

**ಸರಳ ಕನ್ನಡ.** ನೀವು upload ಮಾಡಿದ file ಓದಿ, ಅದರೊಳಗಿನ value ತೆಗೆದು, ನಮ್ಮ requirement ಜೊತೆ
ಹೋಲಿಸಿ, ಫಲಿತಾಂಶ ಬರೆಯುವ ಯಂತ್ರ ಇದು. ಫೈಲ್ ಇದ್ದರೆ ಸಾಕು ಎಂದು ಹೇಳುವುದಿಲ್ಲ — ಒಳಗೆ ಏನಿದೆ ಎಂದು ನೋಡುತ್ತದೆ.

---

## 2. The idea that makes the whole phase work

There are **three** honest outcomes, not two.

| What the engine saw | Status | Meaning |
|---|---|---|
| The value is there **and** matches | `PASSED` | We checked; it is correct. |
| The value is there **and** does not match | `FAILED` | We checked; it is wrong. |
| The file cannot answer this question | `NEEDS_REVIEW` | We could not tell. A human must look. |
| No evidence at all | `BLOCKED` | Nothing to check. Not a failure — an absence. |

A fourth case hides inside `NEEDS_REVIEW`: **the proof exists but it is the wrong kind
of proof.** A PNG screenshot of a console cannot prove `tls_enabled == true`. The engine
says `unsupported_format` instead of guessing.

**Why beginners get this wrong.** The tempting design is `boolean passed`. Then "we
could not read the file" becomes `passed = False`, which is a lie in the other
direction — the migration may be perfectly fine. Keep `None` as a third value all the
way through.

**ಕನ್ನಡ.** ಎರಡಲ್ಲ, **ಮೂರು** ಉತ್ತರಗಳಿವೆ: ಸರಿ (`PASSED`), ತಪ್ಪು (`FAILED`), ಮತ್ತು "ನನಗೆ ಗೊತ್ತಿಲ್ಲ"
(`NEEDS_REVIEW`). Screenshot ನೋಡಿ "ಹೌದು" ಎಂದು ಹೇಳುವುದು ಸುಳ್ಳು; "ಇಲ್ಲ" ಎಂದು ಹೇಳುವುದೂ ಸುಳ್ಳು.

---

## 3. Layering — why the engine has no database

```
HTTP request
   │
   ▼
app/api/v1/verifications.py      ← translate HTTP to Python. No business rules.
   │
   ▼
app/services/verification.py     ← permissions, transactions, history events.
   │
   ▼
app/verification/rules.py        ← PURE. No session, no HTTP, no clock, no disk.
```

`rules.py` imports nothing from `app.models` or `app.services`. That is deliberate:

- it can be unit-tested by calling a function with bytes;
- it produces the same answer every time, which is what "evidence-based" means;
- you can read 650 lines and know every rule, because nothing is hidden in a query.

**ಕನ್ನಡ.** ಯಂತ್ರದ ಭಾಗ (rules) ಗೆ database ಗೊತ್ತಿಲ್ಲ. ಅದಕ್ಕೆ ಕೇವಲ bytes ಕೊಟ್ಟರೆ ಉತ್ತರ ಸಿಕ್ಕುತ್ತದೆ.
ಹೀಗೆ ಮಾಡಿದರೆ test ಮಾಡುವುದು ಸುಲಭ, ಮತ್ತು ಉತ್ತರ ಯಾವಾಗಲೂ ಒಂದೇ ರೀತಿ ಬರುತ್ತದೆ.

---

## 4. File-by-file walkthrough

### 4.1 `app/core/assessment_enums.py` — the vocabulary

Everything in Phases 7–10 speaks one vocabulary, defined once:

```python
class VerificationStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    PASSED = "passed"
    FAILED = "failed"
    NEEDS_REVIEW = "needs_review"
    BLOCKED = "blocked"
```

The status machine is a plain dict of allowed moves:

```python
def verification_transition_allowed(from_status, to_status) -> bool:
    ...
```

Rules you will see in that function:

- `PENDING → IN_PROGRESS` — work has started.
- `IN_PROGRESS → PASSED / FAILED / NEEDS_REVIEW / BLOCKED` — the engine may always
  conclude.
- `FAILED → IN_PROGRESS` — you fixed the problem and re-ran.
- Nothing goes **back to** `PENDING`. History only moves forward.
- `PASSED` cannot be reached from `PENDING` directly — a verdict that skipped the work
  is not a verdict.

**`str, Enum`** means the Python object *is* a string. That is why the JSON response
shows `"status": "passed"` and not `"VerificationStatus.PASSED"`. In the database it is
stored as `VARCHAR` with `native_enum=False`, so SQLite and PostgreSQL behave the same.

**ಕನ್ನಡ.** ಒಂದು status ನಿಂದ ಇನ್ನೊಂದಕ್ಕೆ ಹೋಗಲು ಅನುಮತಿ ಇದೆಯೇ ಎಂದು ಪರೀಕ್ಷಿಸುತ್ತೇವೆ. `PENDING`
ಗೆ ಹಿಂತಿರುಗಿ ಹೋಗುವುದಿಲ್ಲ — ಇತಿಹಾಸ ಮುಂದಕ್ಕೆ ಮಾತ್ರ.

### 4.2 `app/models/verification.py` — two tables

```python
__table_args__ = (
    UniqueConstraint("project_id", "rule_key", name="uq_verifications_project_id_rule_key"),
)
```

**One question, one answer, per project.** If TLS is asked twice, you get a 409, not two
rows that disagree. This is enforced by the database, so two requests arriving at the
same millisecond still cannot both win.

Two evidence columns, and the difference matters:

| Column | Written by | Meaning |
|---|---|---|
| `evidence_id` | a human, in the create/update body | **Pinned.** "Always use this file." |
| `last_evidence_id` | the `execute` endpoint only | **Observed.** "This is what the last run read." |

This split exists because of a bug an integration test caught. The first version wrote
the auto-picked file into `evidence_id`, which quietly turned *"the newest suitable
document"* into *"the document that existed at 10:41"*. After that, uploading a corrected
file changed nothing — you could never get a new verdict. That is precisely the staleness
this product exists to expose, so the fix was structural, not cosmetic.

`VerificationEvent` is append-only: `from_status`, `to_status`, `reason`, `note`,
`actor_id`. There is no update or delete endpoint for it. A history you can edit is not a
history.

**ಕನ್ನಡ.** `evidence_id` ಎಂದರೆ "ಈ ಫೈಲ್ ಬಳಸು" ಎಂದು ಮನುಷ್ಯ ಆಯ್ಕೆ ಮಾಡಿದ್ದು. `last_evidence_id`
ಎಂದರೆ "ಕೊನೆಯ ಬಾರಿ ಓದಿದ್ದು ಈ ಫೈಲ್" ಎಂದು ಯಂತ್ರ ಬರೆದದ್ದು. ಇವೆರಡನ್ನು ಬೇರೆ ಇಟ್ಟಿದ್ದೇವೆ, ಏಕೆಂದರೆ
ಹೊಸ ಫೈಲ್ ಹಾಕಿದ ಮೇಲೂ ಹಳೆಯ ಫಲಿತಾಂಶ ತೋರಿಸುವುದು ತಪ್ಪು.

### 4.3 `app/verification/rules.py` — the engine

A rule is data, not code:

```python
@dataclass(frozen=True)
class VerificationRule:
    key: str
    verification_type: VerificationType
    title: str
    description: str
    severity: Severity
    evidence_categories: tuple[EvidenceCategory, ...]
    predicate: Predicate
    remediation: str
    mandatory: bool = True
```

`frozen=True` = nobody can change a rule at runtime. The catalogue is a `Final` tuple of
12 rules; `RULES` is the same thing keyed by `key` for lookup.

One real rule, in full:

```python
VerificationRule(
    key="security.public_ingress_disabled",
    verification_type=VerificationType.SECURITY_VERIFICATION,
    title="No world-open ingress",
    description="The security configuration must not allow 0.0.0.0/0 ingress.",
    severity=Severity.CRITICAL,
    evidence_categories=(EvidenceCategory.SECURITY_CONFIGURATION,),
    predicate=JsonEquals("security.public_ingress_allowed", False),
    remediation="Restrict the security group to the corporate CIDR and re-upload.",
),
```

Read it as a sentence: *"For a security verification, look in a security-configuration
file at the JSON path `security.public_ingress_allowed`; the answer must be `false`; if it
is not, tell the user to restrict the security group."*

#### The predicates

| Class | Question it answers | Works on |
|---|---|---|
| `JsonEquals(path, value)` | Is this value exactly this? | JSON |
| `JsonPresent(path)` | Does this key exist at all? | JSON |
| `JsonNumberAtLeast(path, n)` | Is the number ≥ n? | JSON |
| `JsonNumberAtMost(path, n)` | Is the number ≤ n? | JSON |
| `CsvValuesIn(column, allowed)` | Is every row's value in this set? | CSV |
| `CsvRowCountAtLeast(n)` | Are there at least n rows? | CSV |

Every predicate returns the same small object:

```python
@dataclass(frozen=True)
class Check:
    matched: bool | None    # None = "the document does not answer this"
    actual: str             # the raw value, rendered for humans
    reason: str             # a machine code, e.g. "value_mismatch"
    detail: str             # the sentence a human reads
```

`matched=None` is the third value. `JsonEquals` returns it when the path is absent:

```python
found, value = resolve_path(payload, self.path)
if not found:
    return Check(None, "not present", "path_missing",
                 f"'{self.path}' is not present in the document.")
```

Distinguish two cases that feel similar and are not:

- **`path_missing`** → `NEEDS_REVIEW`. The document exists but does not discuss this
  setting. Maybe it is the wrong export.
- **no evidence file at all** → `BLOCKED`. Nothing was uploaded.

#### Parsing before comparing

```python
def parse_document(content: bytes, filename: str) -> tuple[str, Any]:
```

It decides `"json"` / `"csv"` / `"text"` from the filename and content, then decodes.
Non-UTF-8, malformed JSON and empty files raise `DocumentError` with a code, and the
caller turns that into `NEEDS_REVIEW` — never a 500. A bad evidence file must not break
the API.

#### The evaluation function

```python
def evaluate_document(rule: VerificationRule, content: bytes, filename: str) -> RuleOutcome:
    """Apply `rule` to one evidence file. Pure: no database, no clock, no I/O."""
    expected = rule.predicate.expected_text()
    base = {"rule_key": rule.key, "evidence_file": filename}

    try:
        kind, document = parse_document(content, filename)
    except DocumentError as exc:
        return RuleOutcome(status=VerificationStatus.NEEDS_REVIEW, ...)

    if kind != rule.predicate.applies_to():
        ...  # "This rule needs a JSON document; 'x.png' is text."

    check = rule.predicate.evaluate(document)

    if check.matched is None:
        status = VerificationStatus.NEEDS_REVIEW
    elif check.matched:
        status = VerificationStatus.PASSED
    else:
        status = VerificationStatus.FAILED
```

Line by line:

1. `expected_text()` — the human wording of the requirement, e.g. `"false"`.
2. `parse_document` — bytes to Python objects. Failure ⇒ `NEEDS_REVIEW`, with the reason
   stored.
3. `kind != applies_to()` — a CSV rule pointed at JSON. This is the "wrong kind of
   proof" guard, and it is the reason a screenshot cannot become `PASSED`.
4. `check.matched is None` first — **this ordering is the whole phase.** Test for "no
   answer" before testing for "wrong answer", or `None` silently becomes `False`.

**ಕನ್ನಡ.** ಮೊದಲು "ಉತ್ತರ ಸಿಕ್ಕಿತೇ?" ಎಂದು ನೋಡಬೇಕು, ನಂತರ "ಸರಿಯೇ?" ಎಂದು. ಕ್ರಮ ಬದಲಿಸಿದರೆ
"ಗೊತ್ತಿಲ್ಲ" ಎಂಬುದು "ತಪ್ಪು" ಆಗಿ ಬದಲಾಗುತ್ತದೆ.

#### Missing evidence

```python
def missing_evidence_outcome(rule: VerificationRule) -> RuleOutcome:
    """No usable evidence at all -> BLOCKED, with the remediation text attached."""
```

`BLOCKED` is not a failure verdict — nothing was compared. It still blocks READY, because
"we have no proof" is exactly what this product is for. The remediation text goes into
`details["explanation"]`, so the UI can say what to upload.

### 4.4 `app/services/verification.py` — permissions and transactions

Seven responsibilities, in order of first appearance:

| Function | What it does |
|---|---|
| `resolve_rule(key)` | 422 if the key is unknown. Never a silent skip. |
| `create_verification` | 409 if `(project_id, rule_key)` already exists. |
| `get_verification` | Authorises against the **project**, then loads the row. |
| `update_verification` | Metadata only; status changes go through the state machine. |
| `execute_verification` | Selects evidence, runs the rule, records two events. |
| `verification_summary` | Counts, pass rate, failed list. |
| `rules_catalogue` | The list the frontend uses to build the create form. |

#### The execute flow, in order

```python
def execute_verification(db: Session, verification_id: int, actor: User) -> Verification:
    verification = _verification_for_edit(db, verification_id, actor)   # 1. permission
    rule = resolve_rule(verification.rule_key)                          # 2. rule
    evidence = _select_evidence(db, verification, rule)                 # 3. which file?
    if evidence is None:
        outcome = missing_evidence_outcome(rule)                        #    nothing -> BLOCKED
    else:
        outcome = _evaluate_evidence(evidence, rule)                    # 4. read + evaluate
    ...
    verification.status = outcome.status
    verification.last_evidence_id = evidence.id
    _record_event(... from IN_PROGRESS to outcome.status, reason=outcome.reason ...)
```

Two events, not one. The row passes through `IN_PROGRESS` and the history shows:
`pending → in_progress (execution_started)` then `in_progress → failed (value_mismatch)`.
That is what makes "when did this change and why" answerable months later.

#### Evidence selection

`_select_evidence` respects three things in this order:

1. If `verification.evidence_id` is set → use that file. A human decision wins.
2. Otherwise pick the newest evidence in one of the rule's `evidence_categories`.
3. If nothing matches → `None` → `BLOCKED`.

#### Reading with a limit

```python
MAX_PARSE_BYTES = ...
for chunk in storage.iter_chunks(evidence.storage_key):
    buffer.extend(chunk)
    if len(buffer) > MAX_PARSE_BYTES:
        return RuleOutcome(status=VerificationStatus.NEEDS_REVIEW, ...)
```

Phase 6 allows a 10 MB upload. Parsing is capped much lower: a rule needs one value, not
a data warehouse. The check happens *while reading*, so a 10 MB file cannot be fully
loaded before being rejected.

#### The manual override, and why it is fenced

An admin may set a status by hand. Two conditions:

```python
if target is VerificationStatus.PASSED:
    justification = remarks or verification.remarks
    if not justification or len(justification.strip()) < 10:
        raise ConflictError(
            "Overriding to PASSED requires remarks explaining what was checked "
            "outside the engine (at least 10 characters).",
            code="override_requires_justification",
            status_code=422,
        )
```

And every override writes `reason="manual_override"` with the actor's id. So the answer
to "how did this get marked passed when the engine said blocked?" is one row, not a
rumour.

### 4.5 `app/api/v1/verifications.py` — seven endpoints

| Method | Path | Who can |
|---|---|---|
| GET | `/api/v1/verification-rules` | any authenticated user |
| POST | `/api/v1/projects/{id}/verifications` | admin, engineer |
| GET | `/api/v1/projects/{id}/verifications` | any project member |
| GET | `/api/v1/projects/{id}/verification-summary` | any project member |
| GET | `/api/v1/verifications/{id}` | any project member |
| GET | `/api/v1/verifications/{id}/history` | any project member |
| PUT | `/api/v1/verifications/{id}` | admin, engineer |
| POST | `/api/v1/verifications/{id}/execute` | admin, engineer |

> The brief writes `/api/projects/...`. Every route in this repository is `/api/v1/...`
> — that convention has held since Phase 2, and changing it now would break Phases 1–6.
> The router docstring says so explicitly.

The routers translate only. Example:

```python
@router.post("/{verification_id}/execute", response_model=VerificationRead)
def execute(verification_id: int, db: Session = Depends(get_db), actor: User = Depends(...)):
    verification = verification_service.execute_verification(db, verification_id, actor)
    return VerificationRead.from_model(verification)
```

No rules, no `if role == ...`, no queries. If you find business logic in a router, it is
in the wrong file.

---

## 5. The request flow, end to end

`POST /api/v1/verifications/1/execute` by an engineer:

1. **Middleware** assigns a `request_id` and logs the path.
2. **`current_user`** decodes the JWT → a `User` row. Failure ⇒ 401.
3. **Role dependency** runs *before* any project lookup. A viewer gets
   `insufficient_role` (403), not 404. Order matters: the role gate answers first.
4. **`_verification_for_edit`** loads the row. If it belongs to a project the user cannot
   see ⇒ **404** (invisible, not forbidden — otherwise IDs leak existence). If the
   project is visible but read-only for this user ⇒ **403** `read_only_project`.
5. **`execute_verification`** runs the engine and commits.
6. **`VerificationRead`** serialises, adding two derived fields:
   - `explanation` — the human sentence from `details["explanation"]`;
   - `allowed_transitions` — so the UI shows only legal buttons.

**ಕನ್ನಡ.** ಮೊದಲು "ನೀವು ಯಾರು?" (JWT), ನಂತರ "ನಿಮ್ಮ role ಏನು?", ನಂತರ "ಈ project ನೋಡಲು ಅನುಮತಿ ಇದೆಯೇ?".
ಕ್ರಮ ಬದಲಿಸಿದರೆ ಬೇರೆಯವರ project ಇದೆ ಎಂದು ಗೊತ್ತಾಗಿಬಿಡುತ್ತದೆ.

---

## 6. Database

Table `verifications`:

| Column | Type | Note |
|---|---|---|
| `id` | INTEGER PK | |
| `project_id` | FK → `migration_projects.id`, `ON DELETE CASCADE` | evidence of a deleted project is meaningless |
| `evidence_id` | FK → `evidence.id`, `ON DELETE SET NULL`, nullable | a verdict outlives the file |
| `last_evidence_id` | FK → `evidence.id`, `ON DELETE SET NULL`, nullable | what the last run read |
| `verification_type` | VARCHAR(40) + validation | no native enum, so SQLite ≈ PostgreSQL |
| `rule_key` | VARCHAR(80) NOT NULL | indexed |
| `verification_name`, `description`, `expected_result`, `actual_result`, `remarks` | text | |
| `status` | VARCHAR(20), default `pending` | |
| `severity` | VARCHAR(12), default `medium` | |
| `verified_by` | FK → `users.id`, `ON DELETE RESTRICT` | the audit trail always names a real user |
| `verification_date` | datetime (UTC) | |
| `details` | JSON | reason, actual, explanation |
| `created_at`, `updated_at` | datetime (UTC) | |

Unique: `(project_id, rule_key)`. Indexes: `project_id`, `rule_key`, `status`,
`verification_type`, `verified_by`, `(project_id, verification_type)`.

Table `verification_events` (append-only): `verification_id`, `from_status`, `to_status`,
`reason`, `note`, `actor_id`, `created_at`.

`verified_by` is `RESTRICT` on purpose: an admin who approved something cannot be deleted
while that approval stands. `SET NULL` would leave a verdict with no author, which is
worse than refusing the delete.

**`rule_key` is NOT NULL.** A verification that cannot name the rule it executes is an
opinion, not a check.

---

## 7. Windows PowerShell runbook

From `transitionproof\backend`:

```powershell
# 1. Confirm the schema is current
.\.venv\Scripts\python.exe -m alembic current
```

Expected:

```
7a92b97a3a54 (head)
```

```powershell
# 2. Run only Phase 7 tests
.\.venv\Scripts\python.exe -m pytest tests\test_verifications.py -q
```

Expected:

```
25 passed in 13.63s
```

```powershell
# 3. Start the API
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Then open <http://127.0.0.1:8000/docs>. You should see the five Phase 7 operations under
their tags. Nothing else in the app changes.

### Try it by hand

```powershell
$base = "http://127.0.0.1:8000/api/v1"

# Log in (use your own credentials; never paste real passwords into chat)
$login = Invoke-RestMethod -Method Post "$base/auth/login" `
  -ContentType "application/json" `
  -Body '{"email":"admin@example.com","password":"..."}'
$h = @{ Authorization = "Bearer $($login.access_token)" }

# What can we ask?
Invoke-RestMethod "$base/verification-rules" -Headers $h |
  Select-Object -ExpandProperty rules |
  Select-Object key, severity, mandatory | Format-Table

# Register a check on project 1
$body = '{"rule_key":"security.tls_enabled"}'
Invoke-RestMethod -Method Post "$base/projects/1/verifications" `
  -Headers $h -ContentType "application/json" -Body $body

# Execute it
Invoke-RestMethod -Method Post "$base/verifications/1/execute" -Headers $h |
  Select-Object status, expected_result, actual_result, explanation
```

If no security-configuration evidence exists, the last command prints
`status : blocked` and an explanation telling you what to upload. That is the correct
answer, not a bug.

---

## 8. Common errors and fixes

| Symptom | Cause | Fix |
|---|---|---|
| `404` on a verification you just created | The id belongs to another project's row, or you are not a member | Check the project id; membership is checked per project |
| `403 insufficient_role` as a viewer | The role gate runs before the project gate | Expected. Viewers read; they never execute |
| `409 duplicate_verification` | `(project_id, rule_key)` already exists | `PUT` the existing row instead of creating a second |
| `422 unknown_rule_key` | Typo in `rule_key` | `GET /verification-rules` and copy the exact key |
| Always `blocked` | No evidence in the required category | Upload a file with the right category (e.g. `security_configuration`) |
| Always `needs_review` with `wrong_document_kind` | You uploaded a PDF/PNG to a JSON rule | Upload the JSON or CSV export the rule expects |
| `needs_review` with `path_missing` | The JSON is valid but does not contain that key | Fix the export, or pick the right file |
| `Caused by: sqlalchemy.exc.OperationalError: no such column: verifications.last_evidence_id` | Migration not applied | `.\.venv\Scripts\python.exe -m alembic upgrade head` |
| `407 Proxy Authentication Required` in tests | Corporate proxy interfering with `httpx` | Tests already use an isolated `TestClient`; do not add a real network call |

---

## 9. What this phase deliberately does **not** do

- It does **not** mark a migration `PASSED` because a file exists. The file must contain
  a value that matches.
- It does **not** treat a screenshot as proof of a boolean. `unsupported_format` is the
  honest answer.
- It does **not** re-execute silently in the background. A human presses Execute; the
  timestamp is recorded.
- It does **not** let anyone edit history. `verification_events` has no write endpoint.
- It does **not** sniff for secrets in evidence. Out of scope for Phase 7 and stated as a
  known limitation.

---

## 10. Exercises

1. **Read a rule aloud.** Open `app/verification/rules.py`, pick
   `performance.p95_latency_ms`, and write one English sentence describing what it
   checks. Then find the JSON file shape that makes it pass.

2. **Trace a `None`.** Add `print(check.matched)` inside `evaluate_document`, execute a
   verification whose JSON lacks the key, and confirm you see `None` — not `False`. Then
   remove the print.

3. **Break it on purpose.** Create a verification with `rule_key="security.tls_enabled"`,
   upload `{"security": {"tls_enabled": "yes"}}` (a string, not a boolean), and execute.
   Explain why the verdict is `FAILED` and not `PASSED`.

4. **Prove the unique constraint.** Create the same verification twice. Note the 409 and
   its `code`. Then run `PUT` and confirm it succeeds.

5. **Check the history.** Execute one verification three times (change the file between
   runs). `GET /api/v1/verifications/{id}/history` must show at least four events, each
   with a `from_status` and `to_status`.

6. **Re-derive the pass rate.** Create three verifications, make two pass and one fail,
   then compute the expected `pass_rate_pct` with paper. Compare with
   `GET /verification-summary`. (Two of three is `66.67`, not `67`.)

7. **Find the fence.** As an admin, `PUT {"status": "passed"}` with `remarks: "ok"`.
   Confirm the 422 and the exact message. Then use a 10+ character remark and confirm the
   history records `manual_override`.

---

## 11. Kannada summary of the whole phase

- **ಯಂತ್ರ (engine)**: ಫೈಲ್ ಓದಿ, value ತೆಗೆದು, requirement ಜೊತೆ ಹೋಲಿಸುತ್ತದೆ.
- **ಮೂರು ಉತ್ತರ**: ಸರಿ, ತಪ್ಪು, ಗೊತ್ತಿಲ್ಲ. ಎರಡೇ ಉತ್ತರ ಇಟ್ಟರೆ ನಾವು ಸುಳ್ಳು ಹೇಳುತ್ತೇವೆ.
- **BLOCKED**: ಪುರಾವೆ ಇಲ್ಲ. ಇದು ತಪ್ಪಲ್ಲ, ಆದರೆ READY ಆಗಲು ಬಿಡುವುದಿಲ್ಲ.
- **`evidence_id` vs `last_evidence_id`**: ಮನುಷ್ಯನ ಆಯ್ಕೆ ಮತ್ತು ಯಂತ್ರದ ವೀಕ್ಷಣೆ ಬೇರೆ ಬೇರೆ.
- **`rule_key`**: ಯಾವ ನಿಯಮ ಓಡಿತು ಎಂದು ಯಾವಾಗಲೂ ತಿಳಿಯುತ್ತದೆ. ಇಲ್ಲದಿದ್ದರೆ ಅದು ಅಭಿಪ್ರಾಯ, ಪರಿಶೀಲನೆ ಅಲ್ಲ.
- **history**: ಪ್ರತಿ ಬದಲಾವಣೆಯೂ ದಾಖಲಾಗುತ್ತದೆ, ಮತ್ತು ಅದನ್ನು ತಿದ್ದಲು ದಾರಿ ಇಲ್ಲ.
