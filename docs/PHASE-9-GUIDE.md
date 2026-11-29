# Phase 9 — Risk Detection & Remediation (Complete Beginner Guide)

> Code blocks are copied from `backend/` as it runs today.

---

## 1. What is risk assessment?

A **risk** is something that *might* go wrong, written down with a number so it can be
compared against other risks.

Two people, one sentence, two different meanings:

> "Encryption is off on the target volume."

- The **verification** answer (Phase 7) is a fact: `FAILED`.
- The **risk** answer (Phase 9) is a forecast: *how likely is this to hurt us, and how
  badly?* → probability 4, impact 5, score 20, **CRITICAL**, **P1**.

Facts belong to Phase 7. Judgements belong here.

**ಸರಳ ಕನ್ನಡ.** Verification ಹೇಳುವುದು "ಏನಾಯಿತು" ಎಂದು (ಸತ್ಯ). Risk ಹೇಳುವುದು "ಇದರಿಂದ ಎಷ್ಟು ಹಾನಿ
ಆಗಬಹುದು" ಎಂದು (ಅಂದಾಜು). ಸತ್ಯ ಮತ್ತು ಅಂದಾಜನ್ನು ಬೇರೆ ಬೇರೆ ಇಡಬೇಕು.

---

## 2. The nine categories

```
SECURITY_RISK      NETWORK_RISK        INFRASTRUCTURE_RISK
DATABASE_RISK      APPLICATION_RISK    PERFORMANCE_RISK
BACKUP_RISK        RECOVERY_RISK       COMPLIANCE_RISK
```

Each risk carries exactly one. The category decides the responsible role in the
remediation plan (security → security engineer, backup → platform engineer, …).

---

## 3. Where risks come from — and where they must not

The brief: *"Do not generate risks without an identifiable source or documented rule."*
And: *"Do not pretend to have machine-learning capabilities."*

So there are exactly **four** generators, and each one reads a row that already exists:

| Generator | Input row | Produces |
|---|---|---|
| `draft_from_failed_verification` | a `Verification` with status `FAILED` | one risk, category from the verification type |
| `draft_from_missing_evidence` | a `Verification` with status `BLOCKED` | one risk: "we cannot prove X" |
| `draft_from_needs_review` | a `Verification` with status `NEEDS_REVIEW` | one risk: the proof was unreadable |
| `draft_from_drift` | a `DriftRecord` at HIGH or CRITICAL | one risk per serious drift |

`drafts_for(verifications, drifts)` runs all four and returns a list.

Two consequences worth stating plainly:

- **A `PENDING` verification produces nothing.** It is a question, not a finding. (This
  cost 14 test failures to learn: a test registered checks without executing them and
  then expected risks. A risk engine that reacts to unasked questions is noise.)
- **MEDIUM and LOW drift produce no risk.** That threshold is a documented decision, not
  an oversight: if every cosmetic difference became a risk, the two CRITICAL ones would
  be invisible in the list. They still appear on the drift dashboard and still cost
  readiness points.

**ಕನ್ನಡ.** ಪ್ರತಿ risk ಗೂ ಒಂದು ಮೂಲ ಇರುತ್ತದೆ — ಒಂದು failed verification, ಕಾಣೆಯಾದ ಪುರಾವೆ, ಅಥವಾ
ದೊಡ್ಡ drift. ಮೂಲ ಇಲ್ಲದ risk ಸೃಷ್ಟಿಸುವುದಿಲ್ಲ. "AI ಹೇಳಿತು" ಎಂಬುದು ಇಲ್ಲಿ ಇಲ್ಲ.

---

## 4. Scoring: probability × impact

Both axes use **1–5**. The product is the score, 1–25.

```python
def score_of(probability: int, impact: int) -> int:
    ...
```

Bands, documented and asserted in tests:

| Score | Level |
|---|---|
| 1–4 | LOW |
| 5–9 | MEDIUM |
| 10–16 | HIGH |
| 17–25 | CRITICAL |

What the numbers mean:

| Value | Probability | Impact |
|---|---|---|
| 1 | very unlikely | negligible |
| 2 | unlikely | minor inconvenience |
| 3 | possible | degraded service |
| 4 | likely | major outage / data loss risk |
| 5 | almost certain | business-stopping / compliance breach |

### How the axes are chosen (the part most systems get wrong)

A verification's severity is CRITICAL/HIGH/MEDIUM/LOW — four values. Probability and
impact are five values each. Something must map between them, and if that mapping is a
guess, the score is a guess.

So the mapping is a fixed table, written down:

| Source severity | probability | impact | score | level |
|---|---|---|---|---|
| CRITICAL | 5 | 5 | 25 | CRITICAL |
| HIGH | 4 | 4 | 16 | HIGH |
| MEDIUM | 3 | 3 | 9 | MEDIUM |
| LOW | 2 | 2 | 4 | LOW |

Read the reasoning: *a CRITICAL finding is both almost certain to matter and
business-stopping; a LOW finding is unlikely to matter much.* Because both axes move
together, the level always equals the source severity — no finding gets quietly promoted
or demoted in transit.

**A human may override.** `PUT /risks/{id}` accepts `probability` and `impact`, and the
score is recomputed. What it does **not** accept is `risk_score`:

```python
# app/schemas/risk.py — risk_score cannot be written; probability and impact can.
```

A score you can type is a score you can fake. A score derived from two bounded integers is
checkable.

### Priority

| Level | Priority |
|---|---|
| CRITICAL | P1 |
| HIGH | P2 |
| MEDIUM | P3 |
| LOW | P4 |

Priority is derived, not stored twice, so they can never disagree.

---

## 5. The database

### `risks`

| Column | Note |
|---|---|
| `project_id` | FK, CASCADE |
| `risk_name`, `risk_category`, `description` | |
| `source_type` | `verification` / `drift` / `evidence` |
| `source_id` | FK-ish pointer to the row that caused it |
| `rule_key` | which generator fired |
| `dedupe_key` | UNIQUE per project |
| `probability`, `impact` | **CHECK BETWEEN 1 AND 5** |
| `risk_score`, `risk_level`, `severity`, `priority` | derived, stored for query speed |
| `status` | OPEN / ASSIGNED / IN_PROGRESS / MITIGATED / CLOSED / ACCEPTED |
| `assigned_to`, `assigned_role` | FK to users, nullable |
| `mitigation_plan`, `business_impact`, `why_it_matters` | narrative |
| `detected_at`, `last_seen_at`, `created_at`, `updated_at` | |

Two constraints that matter:

```python
CheckConstraint("probability BETWEEN 1 AND 5")
CheckConstraint("impact BETWEEN 1 AND 5")
```

These live in the **database**, not only in Pydantic. Pydantic validates the API; the
constraint protects against a script, a migration, or a future endpoint that forgets.

### Why `dedupe_key` is a real column

You want "one risk per problem", re-running assessment should not multiply rows. The
obvious approach is `UNIQUE(project_id, source_type, source_id)`. It fails: in SQL,
`NULL` is never equal to `NULL`, so a unique index does not dedupe rows whose `source_id`
is `NULL` — and missing-evidence risks have no source row at all.

So a text key is built from the things that identify the finding (rule key, path, type)
and made `UNIQUE(project_id, dedupe_key)`. Non-null by construction, so the constraint
actually works.

**ಕನ್ನಡ.** `NULL = NULL` ಎಂಬುದು SQL ನಲ್ಲಿ ಸುಳ್ಳು. ಹಾಗಾಗಿ source ಇಲ್ಲದ risk ಗಳನ್ನು database
unique index ತಡೆಯುವುದಿಲ್ಲ. ಅದಕ್ಕೆ ನಾವೇ ಒಂದು text key (`dedupe_key`) ಕಟ್ಟಿ ಅದನ್ನು unique ಮಾಡಿದ್ದೇವೆ.

---

## 6. Upsert asymmetry — the most important rule in this phase

Re-running `assess_risks`:

| Existing status | What happens |
|---|---|
| *(no row)* | **insert** |
| `OPEN`, `ASSIGNED`, `IN_PROGRESS` | **refresh** — score, names and `last_seen_at` updated |
| `MITIGATED`, `CLOSED`, `ACCEPTED` | **leave completely alone** |

```python
SETTLED_RISK_STATUSES = {MITIGATED, CLOSED, ACCEPTED}
```

Why: a machine that reopens a risk a human closed will teach everyone to ignore the risk
list within a week. If the underlying problem genuinely returns, the *source* changes —
for example a resolved drift reappearing creates a new drift row, which creates a new
risk with a new dedupe key. History stays honest in both directions.

**ಕನ್ನಡ.** ಮನುಷ್ಯ "ಪರಿಹರಿಸಲಾಗಿದೆ" ಎಂದು ಮುಚ್ಚಿದ risk ಅನ್ನು ಯಂತ್ರ ಮತ್ತೆ ತೆರೆಯಬಾರದು. ಇಲ್ಲದಿದ್ದರೆ
ಯಾರೂ ಆ ಪಟ್ಟಿಯನ್ನು ನಂಬುವುದಿಲ್ಲ.

---

## 7. Remediation — eight required elements

Every risk must be able to answer eight questions. The plan is a real table
(`remediation_tasks`), not a text blob, so each element can be tracked:

| # | Element | Where |
|---|---|---|
| 1 | Risk description | `risks.description` |
| 2 | Source of risk | `source_type` + `source_id` + `rule_key` |
| 3 | Why it matters | `risks.why_it_matters` |
| 4 | Potential business impact | `risks.business_impact` |
| 5 | Recommended mitigation | `remediation_tasks.action` |
| 6 | Priority | `risks.priority` (P1–P4) |
| 7 | Responsible role | `remediation_tasks.responsible_role` |
| 8 | Verification requirement after remediation | `remediation_tasks.verification_requirement` |

The narratives come from a fixed table of nine `NARRATIVES` keyed by category — the same
text for the same kind of problem, every time. Deterministic and reviewable, unlike a
generated paragraph.

### Remediation statuses

```
OPEN → ASSIGNED → IN_PROGRESS → MITIGATED
   └──────────┴────────────┴──→ CLOSED
   └──────────┴────────────┴──→ ACCEPTED
```

`MITIGATED`, `CLOSED`, `ACCEPTED` are settled. `ACCEPTED` and `CLOSED` require the admin
role **and** a note — an accepted risk is a decision someone signs.

### The hard boundary

> *"The system must recommend remediation. It must NOT automatically change production
> infrastructure."*

There is no AWS SDK call, no Terraform invocation, no `subprocess`, no shell anywhere in
`app/verification/risks.py` or `app/services/risk.py`. The output of this phase is text a
human reads. That is a design decision, not a missing feature — the platform cannot break
production because it has no ability to reach it.

**ಕನ್ನಡ.** ಈ module ಸಲಹೆ ಕೊಡುತ್ತದೆ, ಏನನ್ನೂ ಬದಲಿಸುವುದಿಲ್ಲ. AWS, Terraform, shell — ಯಾವುದನ್ನೂ
ಕರೆಯುವುದಿಲ್ಲ. ಹಾಗಾಗಿ ಇದು production ಅನ್ನು ಒಡೆಯಲು ಸಾಧ್ಯವಿಲ್ಲ.

---

## 8. Endpoints

| Method | Path | Role |
|---|---|---|
| POST | `/api/v1/projects/{id}/risk-assessment` | admin, engineer |
| GET | `/api/v1/projects/{id}/risks` | member |
| GET | `/api/v1/projects/{id}/risk-summary` | member |
| GET | `/api/v1/projects/{id}/remediation-plans` | member |
| GET | `/api/v1/risks/{id}` | member |
| PUT | `/api/v1/risks/{id}` | admin, engineer |
| POST | `/api/v1/risks/{id}/remediation` | admin, engineer |

Filters on `GET /risks`: `status`, `category`, `level`, `assigned_to`, `limit`, `offset`.

---

## 9. PowerShell runbook

```powershell
Set-Location "C:\path\to\TransitionProof\backend"
.\.venv\Scripts\python.exe -m pytest tests\test_risks.py -q
```

Expected:

```
27 passed
```

```powershell
$base = "http://127.0.0.1:8000/api/v1"
$h = @{ Authorization = "Bearer $token" }

# Run the assessment (reads verifications + drift; writes nothing it cannot source)
Invoke-RestMethod -Method Post "$base/projects/1/risk-assessment" -Headers $h |
  Select-Object created, refreshed, unchanged, by_level

# Ranked list
Invoke-RestMethod "$base/projects/1/risks?status=open" -Headers $h |
  Select-Object -ExpandProperty items |
  Sort-Object risk_score -Descending |
  Select-Object risk_name, risk_category, probability, impact, risk_score, risk_level, priority |
  Format-Table -AutoSize

# Assign it
Invoke-RestMethod -Method Put "$base/risks/1" -Headers $h -ContentType "application/json" `
  -Body '{"status":"assigned","assigned_to":2}'

# Ask for the remediation plan
Invoke-RestMethod "$base/projects/1/remediation-plans" -Headers $h |
  Select-Object -ExpandProperty items |
  Select-Object risk_name, priority, responsible_role, action, verification_requirement |
  Format-Table -Wrap
```

---

## 10. Common errors and fixes

| Symptom | Cause | Fix |
|---|---|---|
| Assessment reports `created: 0` | No failed/blocked verifications and no HIGH+ drift | Execute verifications first; a PENDING check is not a finding |
| Same risk appears twice | Different `dedupe_key` (e.g. path changed) | Check the key; if the source genuinely differs, two records are correct |
| `422 probability must be between 1 and 5` | Out-of-range axis | Use 1–5 only |
| `risk_score` will not change | It is derived | Send `probability` and `impact` |
| `403` changing to `accepted` | Requires admin | Use an admin account; acceptance is a signed decision |
| `409 invalid_risk_transition` | e.g. `closed → open` | Settled risks stay settled; raise a new risk instead |
| Risk disappeared after re-run | It should not | Verify it was `OPEN`; settled risks are never touched |
| `CHECK constraint failed` | A raw SQL insert bypassed Pydantic | The DB is doing its job |

---

## 11. Exercises

1. **Hand-compute.** A verification is `HIGH`. Write down probability, impact, score,
   level and priority before looking at the code. Then confirm with
   `PUT /risks/{id}` unchanged and inspect the response.

2. **Prove no-risk-without-source.** Create a `PENDING` verification, run assessment,
   count risks. Then execute it so it fails, run again, count. Explain the difference.

3. **Prove the settled rule.** Take an `OPEN` risk, set it to `MITIGATED` with a note,
   re-run assessment, and confirm it is still `MITIGATED` with the original timestamp.

4. **Find the missing three.** A `MEDIUM` drift exists but no risk was created. Explain
   why, and where that drift is still visible.

5. **Boundary hunt.** Score 4 → LOW, 5 → MEDIUM, 9 → MEDIUM, 10 → HIGH, 16 → HIGH,
   17 → CRITICAL, 25 → CRITICAL. Verify each with two integers whose product is that value.

6. **Grep for danger.** Run
   `Select-String -Path app\verification\*.py,app\services\risk.py -Pattern "boto3|subprocess|os.system|terraform"`
   and confirm zero matches. That is the guarantee, in one command.

7. **Read the plan as a stranger.** Open a remediation plan and check it answers all eight
   required questions without you needing the risk row open beside it.

---

## 12. Kannada summary

- **Risk** = "ಆಗಬಹುದು" ಎಂಬ ಅಂದಾಜು, ಸಂಖ್ಯೆಯೊಂದಿಗೆ.
- **Score = probability × impact**, ಎರಡೂ 1–5. ಒಟ್ಟು 1–25.
- **Band**: 1–4 LOW, 5–9 MEDIUM, 10–16 HIGH, 17–25 CRITICAL.
- **ಮೂಲ ಇಲ್ಲದ risk ಇಲ್ಲ** — failed verification, ಕಾಣೆಯಾದ ಪುರಾವೆ, ಅಥವಾ ದೊಡ್ಡ drift.
- **ಮನುಷ್ಯನ ನಿರ್ಣಯ ಮೇಲು** — ಮುಚ್ಚಿದ risk ಅನ್ನು ಯಂತ್ರ ಮತ್ತೆ ತೆರೆಯುವುದಿಲ್ಲ.
- **ಸಲಹೆ ಮಾತ್ರ** — production ಗೆ ಏನನ್ನೂ ಮಾಡುವುದಿಲ್ಲ.
