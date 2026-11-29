# Phase 10 — Migration Readiness Scoring (Complete Beginner Guide)

> Code blocks are copied from `backend/` as it runs today.

---

## 1. What is "readiness"?

Readiness is a single number that answers: *"May we proceed?"* — built from ten things we
already measured, so that the number can be explained.

The number is the easy part. The value of this phase is that **every point can be traced
back to a row**. If someone asks "why 68?", the answer is ten dimension scores, each with
a sentence saying where it came from.

**ಸರಳ ಕನ್ನಡ.** "ನಾವು ಮುಂದೆ ಹೋಗಬಹುದೇ?" ಎಂಬ ಪ್ರಶ್ನೆಗೆ ಒಂದು ಸಂಖ್ಯೆ. ಆದರೆ ಆ ಸಂಖ್ಯೆಯ ಪ್ರತಿ ಅಂಕವೂ
ಎಲ್ಲಿಂದ ಬಂತು ಎಂದು ಹೇಳಲು ಸಾಧ್ಯವಾಗಬೇಕು. ಇಲ್ಲದಿದ್ದರೆ ಅದು ಅಂದಾಜು, ಮಾಪನ ಅಲ್ಲ.

---

## 2. Weighted scoring, plainly

Ten dimensions, each scored **0–100**, each given a **weight**. The overall score is:

$$\text{overall} = \sum_{i=1}^{10} \text{weight}_i \times \frac{\text{score}_i}{100}$$

In the code:

```python
@property
def weighted_points(self) -> float:
    return round(self.weight * self.score / 100.0, 2)
```

Worked example — evidence dimension, weight 10, score 60:

$$10 \times \frac{60}{100} = 6.0 \text{ points out of a possible } 10$$

The weights must sum to exactly 100, so the maximum overall score is 100.

**Three numbers, not one.** A dimension has `weight` (how much it counts), `score` (how
well it did, 0–100), and `weighted_points` (weight × score / 100). Mixing these up is the
most common beginner bug. `weight` 15 with `score` 0 contributes **0**, not 15.

**ಕನ್ನಡ.** ಪ್ರತಿ ಭಾಗಕ್ಕೆ ತೂಕ (weight) ಮತ್ತು ಅಂಕ (score) ಇರುತ್ತದೆ. ತೂಕ 15, ಅಂಕ 0 ಆದರೆ ಕೊಡುಗೆ
**ಸೊನ್ನೆ**. ತೂಕವನ್ನೇ ಅಂಕ ಎಂದು ತಿಳಿಯಬಾರದು.

---

## 3. The ten dimensions and their weights

```python
DEFAULT_WEIGHTS: Final[dict[str, float]] = {
    EVIDENCE: 10.0,
    "infrastructure_verification": 10.0,
    "network_verification": 10.0,
    "security_verification": 15.0,
    "database_verification": 10.0,
    "application_verification": 10.0,
    "performance_verification": 10.0,
    "backup_and_recovery_verification": 10.0,
    DRIFT: 5.0,
    RISKS: 10.0,
}
```

They sum to exactly 100.0. Security gets 15 because a security gap can invalidate every
other green tick; drift gets 5 because drift is a *signal*, and the serious drifts already
become risks (scored in the 10-point risk dimension) — counting them heavily twice would
double-penalise one problem.

`VERIFICATION_DIMENSIONS` maps each dimension to the verification types that feed it.
Backup and recovery share one dimension deliberately: a backup nobody ever restored is not
recovery, so they are one capability.

### Validation

```python
def validate_weights(weights: dict[str, float]) -> dict[str, float]:
```

Four rejections: a **missing** dimension, an **unknown** dimension (typo guard), a
**negative** weight, and a total that is not 100 (tolerance 0.01 for float rounding).

Rejecting *unknown* keys matters: `{"security_verifcation": 15}` would silently zero the
real security weight. A typo must be an error, not a quiet scoring bug.

Weights are configurable per request: `POST /readiness-assessment` accepts
`{"weights": {...}}`, validated server-side, and the weights actually applied are stored
in the assessment's `weights` JSON — so a past score can always be recomputed exactly.

---

## 4. How each dimension scores

| Dimension | How the 0–100 score is computed |
|---|---|
| **Evidence completeness** | `categories_present / total_categories × 100` |
| **7 verification dimensions** | `passed / total × 100` over that dimension's verification types |
| **Configuration drift** | `100 − Σ penalty(open drift)`; CRITICAL 50, HIGH 25, MEDIUM 10, LOW 5 |
| **Risk assessment** | `100 − Σ penalty(open risk)`; same penalty table by level |

Floors at 0 — five CRITICAL drifts (250 points of penalty) cannot produce −150.

### The anti-inflation rule

> *"Do not award full points when required verification data is missing."*

```python
if not inputs.has_any_risk_assessment:
    return DimensionScore(
        RISKS, DEFAULT_WEIGHTS[RISKS], 0.0,
        "No risk assessment has been run, so residual risk is unknown.",
    )
```

**No data scores 0, never 100.** This is the single most important line in the phase.

The tempting default is `100 − 0 findings = 100`, which asserts *"we found no problems"*
when the truth is *"we never looked"*. Those are opposite claims. A project that has
uploaded nothing and run nothing must score near zero, not near perfect.

The same logic applies to a verification dimension with zero executions: 0 of 0 is 0, with
a detail line saying nothing has been run.

**ಕನ್ನಡ.** "ನಾವು ನೋಡಲಿಲ್ಲ" ಮತ್ತು "ಸಮಸ್ಯೆ ಇಲ್ಲ" ಒಂದೇ ಅಲ್ಲ. ನೋಡದಿದ್ದರೆ ಅಂಕ **0**, 100 ಅಲ್ಲ.

### Why MEDIUM drift still costs points

MEDIUM/LOW drift does not create a risk (Phase 9 threshold), but it **does** reduce this
dimension. So a cosmetic problem is never free — it just cannot dominate the score.

---

## 5. Levels

```python
def level_for(score: float) -> ReadinessLevel:
    if score >= 90: return ReadinessLevel.READY
    if score >= 75: return ReadinessLevel.CONDITIONALLY_READY
    if score >= 50: return ReadinessLevel.NEEDS_IMPROVEMENT
    return ReadinessLevel.NOT_READY
```

| Score | Level |
|---|---|
| 90–100 | `READY` |
| 75–89 | `CONDITIONALLY_READY` |
| 50–74 | `NEEDS_IMPROVEMENT` |
| 0–49 | `NOT_READY` |

These are **project rules, not industry standards**, and the API documentation says so.
Another organisation would choose different bands — and probably different weights.

Note the order of the `if`s. Testing `>= 90` first means a 95 never falls through to the
`>= 75` branch. Ordering comparisons from highest to lowest is a habit worth building.

---

## 6. Safety gates — the part that makes the score trustworthy

A weighted average has a fatal property: **it can hide a catastrophe.** Nine dimensions at
100 and one at 0 still averages 90. If the zero is "encryption is off", `READY` is a lie.

So six conditions block `READY` regardless of the number:

```python
def blocking_reasons(inputs: ReadinessInputs) -> list[str]:
    reasons: list[str] = []

    if inputs.project_status is ProjectStatus.BLOCKED:
        reasons.append("The project status is BLOCKED.")

    for risk in inputs.open_risks:
        if (risk.risk_category is RiskCategory.SECURITY_RISK
                and risk.risk_level is RiskLevel.CRITICAL
                and risk.status in OPEN_RISK_STATUSES):
            reasons.append(f"Unresolved CRITICAL security risk: '{risk.risk_name}'.")

    failed = [row for row in inputs.verifications
              if row.status is VerificationStatus.FAILED and getattr(row, "mandatory", True)]
    for row in failed:
        reasons.append(f"Mandatory verification failed: '{row.rule_key}'.")

    unresolved = [row for row in inputs.verifications
                  if row.status in {VerificationStatus.BLOCKED, VerificationStatus.NEEDS_REVIEW}]
    for row in unresolved:
        reasons.append(f"Mandatory evidence missing or unusable for '{row.rule_key}' ({row.status.value}).")

    if not inputs.has_any_drift:
        reasons.append("Configuration drift has never been checked.")
    if not inputs.has_any_risk_assessment:
        reasons.append("Risk assessment has never been run.")

    return reasons
```

| # | Gate | Why it exists |
|---|---|---|
| 1 | Project status `BLOCKED` | Someone with authority already said stop |
| 2 | Open CRITICAL **security** risk | The one category where "average" is meaningless |
| 3 | Mandatory verification `FAILED` | A check we said mattered, failed |
| 4 | Mandatory evidence `BLOCKED` / `NEEDS_REVIEW` | We cannot prove it either way |
| 5 | Drift never checked | Absence of evidence is not evidence of absence |
| 6 | Risk assessment never run | Same |

Gates 5 and 6 are the same principle as the zero-score rule, applied to the verdict.

### Gates can only lower

```python
reasons = blocking_reasons(inputs)
if reasons and level is ReadinessLevel.READY:
    # A gate can only ever lower the verdict. Never raise it.
    level = ReadinessLevel.CONDITIONALLY_READY
```

The cap is `CONDITIONALLY_READY`, not `NOT_READY`. That is a deliberate middle position:
the project may well be fine, but it cannot be *declared* ready while a named blocker is
open. Escalating straight to `NOT_READY` would overstate what we know.

A gate never *raises* a level. A 40-point project with no blockers stays
`NOT_READY` — gates are subtracted from trust, never added to it.

**ಕನ್ನಡ.** ಸರಾಸರಿ ಅಂಕ ಎಷ್ಟೇ ಇರಲಿ, ಒಂದು ಪ್ರಮುಖ ತಪ್ಪು ಇದ್ದರೆ `READY` ಎಂದು ಹೇಳುವುದಿಲ್ಲ. ಆದರೆ
ಅದನ್ನು `NOT_READY` ಎಂದೂ ಹೇಳುವುದಿಲ್ಲ — `CONDITIONALLY_READY` ಎನ್ನುತ್ತೇವೆ, ಏಕೆಂದರೆ
ನಮಗೆ ಖಚಿತವಾಗಿ ಗೊತ್ತಿರುವುದು "ಇನ್ನೂ ಸಿದ್ಧವಲ್ಲ", "ಸಂಪೂರ್ಣ ಕೆಟ್ಟದು" ಅಲ್ಲ.

This is enforced by a test that asserts a **100.0 score** still comes back
`conditionally_ready` when a critical check failed. If that test ever passes trivially,
the gate has been broken.

---

## 7. History: append-only, and honest about staleness

### The model

```python
# app/models/readiness.py — append-only: no updated_at, no update endpoint.
```

| Column | Note |
|---|---|
| `project_id` | FK, CASCADE |
| `overall_score` | 2 decimals |
| `readiness_level` | |
| `dimension_scores` | JSON array: dimension, weight, score, detail |
| `blocking_reasons` | JSON array of strings |
| `counts` | JSON: evidence %, verification pass/fail/blocked, open critical drifts, open critical risks |
| `weights` | JSON: the weights actually applied |
| `inputs_fingerprint` | SHA-256 of the inputs |
| `assessed_by`, `created_at` | |

*"Do not overwrite earlier assessment records."* There is no `PUT` and no `PATCH` for an
assessment. A score from last Tuesday must remain last Tuesday's score — otherwise you
cannot show improvement, and you cannot audit a go/no-go decision.

### Staleness — the subtraction problem

The scenario: you assess on Monday (score 45), upload the missing security evidence on
Tuesday, open the dashboard. Should it say 45?

No. But recomputing on `GET` is also wrong: then the number changes under a fixed id, the
history says 45 while the page says 78, and nobody can tell whether the migration improved
or the formula changed.

The solution is a **fingerprint**:

```python
def _fingerprint(...) -> str:
    """SHA-256 over the sorted identifying fields of every input."""
```

1. `POST` computes the assessment, stores the score **and** the fingerprint of the inputs
   it used.
2. `GET` recomputes only the *fingerprint* of today's inputs and compares.
3. Equal → `is_stale: false`. Different → `is_stale: true`, with a hint to re-assess.

The stored score never changes. The response tells you whether it still describes reality.

**Why a hash rather than a timestamp?** A timestamp says "something happened". A hash says
"these exact inputs". A re-upload that changes nothing produces the same fingerprint — no
false alarm. One that changes a value produces a different hash even if it happened in the
same second.

**ಕನ್ನಡ.** ಹಳೆಯ ಅಂಕವನ್ನು ಬದಲಿಸುವುದಿಲ್ಲ. ಬದಲಿಗೆ "ಈ ಅಂಕ ಇನ್ನೂ ಸರಿಯೇ?" ಎಂದು fingerprint ಮೂಲಕ
ಹೇಳುತ್ತೇವೆ. ಬದಲಾವಣೆ ಇದ್ದರೆ `is_stale: true` ಬರುತ್ತದೆ, ಹೊಸ assessment ಓಡಿಸಲು.

### Why not recompute on read

Recomputing on `GET` would make a stored snapshot and a fresh number disagree **under the
same id**. Two different truths sharing one identifier is worse than a stale number that
admits it is stale.

---

## 8. Endpoints

| Method | Path | Role |
|---|---|---|
| GET | `/api/v1/readiness-weights` | any authenticated user |
| POST | `/api/v1/projects/{id}/readiness-assessment` | admin, engineer |
| GET | `/api/v1/projects/{id}/readiness` | member — latest, with `is_stale` |
| GET | `/api/v1/projects/{id}/readiness-history` | member |
| GET | `/api/v1/projects/{id}/readiness-summary` | member |
| GET | `/api/v1/readiness/{assessment_id}` | member |

`GET /readiness` with **no assessment yet** returns an empty-shaped answer with
`dimension_scores: []` — not a 404 and not a fake 0. "Not assessed" is a state, not an
error.

---

## 9. PowerShell runbook

```powershell
Set-Location "C:\path\to\TransitionProof\backend"
.\.venv\Scripts\python.exe -m pytest tests\test_readiness.py -q
```

Expected:

```
24 passed in 10.56s
```

```powershell
$base = "http://127.0.0.1:8000/api/v1"
$h = @{ Authorization = "Bearer $token" }

# What are the weights, and do they sum to 100?
Invoke-RestMethod "$base/readiness-weights" -Headers $h |
  Select-Object -ExpandProperty weights

# Assess
$r = Invoke-RestMethod -Method Post "$base/projects/1/readiness-assessment" -Headers $h `
  -ContentType "application/json" -Body "{}"
$r | Select-Object overall_score, readiness_level
$r | Select-Object -ExpandProperty blocking_reasons

# The breakdown - every point explained
$r.dimension_scores | Select-Object dimension, weight, score, weighted_points, detail |
  Format-Table -Wrap

# Is the stored score still describing reality?
Invoke-RestMethod "$base/projects/1/readiness" -Headers $h |
  Select-Object overall_score, readiness_level, is_stale, assessed_at
```

Custom weights (must sum to 100):

```powershell
Invoke-RestMethod -Method Post "$base/projects/1/readiness-assessment" -Headers $h `
  -ContentType "application/json" -Body (@{
      weights = @{
          evidence_completeness = 20.0
          infrastructure_verification = 5.0
          network_verification = 5.0
          security_verification = 20.0
          database_verification = 10.0
          application_verification = 10.0
          performance_verification = 10.0
          backup_and_recovery_verification = 10.0
          configuration_drift = 5.0
          risk_assessment = 5.0
      }
  } | ConvertTo-Json -Depth 3)
```

---

## 10. Common errors and fixes

| Symptom | Cause | Fix |
|---|---|---|
| `422 weights must sum to 100, got 99.0` | Arithmetic | Fix the numbers; the tolerance is 0.01 |
| `422 weights are missing dimensions: ...` | One key omitted | All ten are required |
| `422 weights contain unknown dimensions: security_verifcation` | Typo | Copy keys from `GET /readiness-weights` |
| Score is 0 on a brand-new project | Correct | Nothing measured yet. Zero is the honest answer |
| Score is 100 but level is `conditionally_ready` | A gate fired | Read `blocking_reasons`; the score is an average, the gates are facts |
| `is_stale: true` right after assessing | Inputs changed between the two calls | Expected; re-assess |
| `GET /readiness` returns empty arrays | Never assessed | `POST /readiness-assessment` first |
| History shows identical scores | The same inputs | Correct; the fingerprint is identical |
| Candidate `scoring weights` 1000×? | Not a thing — weights are 0–100 each, total 100 | see above |

---

## 11. Exercises

1. **Hand-compute a score.** Take the ten dimensions, assign each a score, and compute the
   total on paper. Then send those same inputs through `POST` with default weights and
   compare. (The test suite does this for 10.5 — reproduce it.)

2. **Break the average.** Make nine dimensions 100 and one 0, with a CRITICAL security risk
   open. Predict score and level before running. Score will be 90; level must not be
   `READY`. Explain the difference between the two outputs.

3. **Prove no-data = 0.** On a project with no drift run, read the drift dimension's
   `score` and `detail`. Confirm the number is 0 and the sentence says why.

4. **Fingerprint experiment.** Assess. `GET` → `is_stale: false`. Upload a new evidence
   file. `GET` again → `true`. Re-assess → `false`. Explain what changed in the hash.

5. **Weight sensitivity.** Same project, assess with security at 15 and at 30 (rebalancing
   elsewhere). Which dimension moved most, and does the level change?

6. **Read a gate.** Set a project status to `BLOCKED`, assess, and confirm the first
   blocking reason is the project status. Then unblock and re-assess.

7. **Prove append-only.** Assess three times. `GET /readiness-history` must return three
   rows with different `created_at` and no update timestamps anywhere.

---

## 12. Kannada summary

- **Readiness** = "ಮುಂದೆ ಹೋಗಬಹುದೇ?" ಎಂಬ ಪ್ರಶ್ನೆಗೆ ಒಂದು ಸಂಖ್ಯೆ, ಮತ್ತು ಆ ಸಂಖ್ಯೆಯ ವಿವರಣೆ.
- **Weighted score** = ಪ್ರತಿ ಭಾಗದ ಅಂಕ × ಅದರ ತೂಕ. ತೂಕಗಳ ಮೊತ್ತ 100.
- **ಡೇಟಾ ಇಲ್ಲದಿದ್ದರೆ ಅಂಕ 0** — "ನೋಡಲಿಲ್ಲ" ಎಂಬುದು "ಸಮಸ್ಯೆ ಇಲ್ಲ" ಅಲ್ಲ.
- **Safety gates** = ಸರಾಸರಿ ಎಷ್ಟೇ ಇರಲಿ, ಗಂಭೀರ ತಪ್ಪು ಇದ್ದರೆ `READY` ಇಲ್ಲ.
- **Append-only** = ಹಳೆಯ assessment ಬದಲಾಗುವುದಿಲ್ಲ.
- **Fingerprint** = ಹಳೆಯ ಅಂಕ ಇನ್ನೂ ಸರಿಯೇ ಎಂದು ಹೇಳುವ ಬೆರಳಚ್ಚು.
