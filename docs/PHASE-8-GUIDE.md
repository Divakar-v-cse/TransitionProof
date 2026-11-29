# Phase 8 — Configuration Drift Detection (Complete Beginner Guide)

> Every code block is copied from `backend/` as it runs today.

---

## 1. What is "drift"?

You wrote down what the new environment **should** look like. You then exported what it
**actually** looks like. Drift is any difference between the two.

Real example from the brief:

```json
Expected: { "instance_type": "t3.medium", "disk_size": 100, "encryption": true }
Actual:   { "instance_type": "t3.small",  "disk_size": 50,  "encryption": false }
```

Three differences: the instance is smaller, the disk is half-sized, encryption is off.
Two of those are capacity problems. One is a security incident.

**ಸರಳ ಕನ್ನಡ.** "ಇರಬೇಕಾದ್ದು" ಮತ್ತು "ಇರುವುದು" — ಇವೆರಡರ ನಡುವಿನ ವ್ಯತ್ಯಾಸವೇ **drift**. ಮೂರು ವ್ಯತ್ಯಾಸ
ಕಂಡರೆ ಮೂರು ದಾಖಲೆ ಮಾಡುತ್ತೇವೆ. ಯಾವುದನ್ನೂ ಮರೆಮಾಡುವುದಿಲ್ಲ.

### Why not just `if expected != actual`?

Because that gives you **one** answer: "different". A human then has to diff two JSON
files by eye at 2 a.m. Drift detection answers *which* key, *what* was expected, *what*
was found, and *how bad* it is — separately, for each difference.

---

## 2. JSON in ninety seconds

JSON is text that describes nested data:

```json
{
  "compute": { "instance_type": "t3.medium" },
  "tags": ["web", "prod"]
}
```

Three shapes you must recognise:

| Shape | Python type | Example |
|---|---|---|
| object | `dict` | `{"a": 1}` |
| array | `list` | `[1, 2]` |
| scalar | `str` / `int` / `float` / `bool` / `None` | `"t3.medium"`, `100`, `true` |

`true` is a boolean, `"true"` is a string. `100` is a number, `"100"` is a string.
The engine distinguishes them: `100 != "100"`, and it compares *types* as well as values.

**ಕನ್ನಡ.** JSON ಎಂದರೆ ಒಳಗೆ ಒಳಗೆ ಜೋಡಿಸಿದ data. `true` ಮತ್ತು `"true"` ಬೇರೆ ಬೇರೆ. `100` ಮತ್ತು
`"100"` ಕೂಡ ಬೇರೆ. ನಮ್ಮ ಯಂತ್ರ ಇದನ್ನು ಗಮನಿಸುತ್ತದೆ.

---

## 3. Recursive comparison — the core algorithm

"Recursive" means: **the same function calls itself on smaller pieces.** To compare two
objects, compare every key; if a key's value is itself an object, compare *its* keys; and
so on until you hit scalars.

```python
def compare_configurations(expected: dict[str, Any], actual: dict[str, Any]) -> list[Drift]:
    """Compare two parsed JSON objects and return every difference, in document order."""
    found: list[Drift] = []
    _walk(expected, actual, path="", found=found, top_level=True)
    return found
```

`path` accumulates as we descend: `""` → `"compute"` → `"compute.instance_type"`. That
string is what appears in the drift record as `configuration_path`, and it is how a human
knows exactly where to look.

### The walker

```python
def _walk(expected, actual, *, path, found, top_level=False):
    if isinstance(expected, dict) and isinstance(actual, dict):
        for key in sorted(set(expected) | set(actual)):
            child_path = f"{path}.{key}" if path else key
            in_expected = key in expected
            in_actual = key in actual

            if in_expected and not in_actual:
                kind = DriftType.MISSING_RESOURCE if top_level else DriftType.REMOVED
                _record(found, drift_type=kind, path=child_path,
                        expected=expected[key], actual=None)
                continue

            if in_actual and not in_expected:
                kind = DriftType.UNEXPECTED_RESOURCE if top_level else DriftType.ADDED
                _record(found, drift_type=kind, path=child_path,
                        expected=None, actual=actual[key])
                continue

            _walk(expected[key], actual[key], path=child_path, found=found)
        return

    if isinstance(expected, list) and isinstance(actual, list):
        _walk_lists(expected, actual, path=path, found=found)
        return

    if expected == actual and type(expected) is type(actual):
        return

    _record(found, drift_type=DriftType.MODIFIED, path=path,
            expected=expected, actual=actual)
```

Read it as four questions, in order:

1. **Both objects?** Walk every key in the union. `set(expected) | set(actual)` is the
   union — keys present on either side. `sorted(...)` makes the output deterministic, so
   two runs never disagree about ordering.
2. **Both lists?** Delegate to `_walk_lists`.
3. **Equal *and* same type?** Nothing to report. The `type(...) is type(...)` guard is what
   catches `100` vs `"100"` and `1` vs `True` (in Python `1 == True` is `True`!).
4. **Otherwise** → one `MODIFIED` record.

**Cancellation warning.** A recursive walker over user-supplied JSON has no built-in
depth limit. Python's recursion limit (~1000) turns pathological input into a caught
exception rather than a crash, and the snapshot endpoint validates a maximum size first.
Stated as a known limitation in the report.

### Missing resource vs removed property

The same "key vanished" event gets a different type at top level:

- top-level block disappeared → `MISSING_RESOURCE` (a whole server is gone — **HIGH**)
- nested key disappeared → `REMOVED` (a setting was dropped — **MEDIUM**)

**ಕನ್ನಡ.** ಮೇಲ್ಮಟ್ಟದಲ್ಲಿ ಒಂದು ಇಡೀ ಭಾಗ (server) ಮಾಯವಾದರೆ ಅದು ದೊಡ್ಡ ಸಮಸ್ಯೆ. ಒಳಗಿನ ಒಂದು setting
ಹೋದರೆ ಅದು ಚಿಕ್ಕದು. ಎರಡೂ ದಾಖಲಾಗುತ್ತವೆ, ಆದರೆ ತೀವ್ರತೆ ಬೇರೆ.

### Lists: name first, index second

```python
both_named = all(
    isinstance(item, dict) and "name" in item for item in [*expected, *actual]
) and bool(expected or actual)
```

If **every** item on both sides is an object with `"name"`, match by name:

```
expected: [{name: "web", size: 2}, {name: "db", size: 1}]
actual:   [{name: "db", size: 1}, {name: "web", size: 4}]
```

By index this reports two changes (2→1 and 1→4). By name it reports **one** —
`web.size 2 → 4`. Order is not a difference.

Otherwise fall back to index: `path[0]`, `path[1]`, … and a shorter list produces
`REMOVED` / `ADDED` entries.

**ಕನ್ನಡ.** ಒಂದೊಂದು ವಸ್ತುವಿಗೂ `name` ಇದ್ದರೆ ಹೆಸರಿನಿಂದ ಜೋಡಿಸುತ್ತೇವೆ — ಕ್ರಮ ಬದಲಾದರೆ ತಪ್ಪು
ಎನ್ನುವುದಿಲ್ಲ. ಹೆಸರು ಇಲ್ಲದಿದ್ದರೆ ಸ್ಥಾನದಿಂದ (index) ಹೋಲಿಸುತ್ತೇವೆ.

---

## 4. Severity — a documented table, not a vibe

The brief says: *"Do not hardcode arbitrary severity decisions without documenting the
rule."* So severity is a **first-match-wins table**, and every record stores the code that
fired.

```python
@dataclass(frozen=True)
class SeverityRule:
    code: str
    reason: str
    keywords: tuple[str, ...] = ()
    applies_to: frozenset[DriftType] = frozenset()
    disabling_only: bool = False
    enabled_only: bool = False
    severity: Severity = Severity.MEDIUM
```

The table, in evaluation order:

| Code | Fires when | Severity |
|---|---|---|
| `SEC-0` | a path containing `public_ingress`, `public_access`, `publicly_accessible`, `open_world`, `allow_all` **becomes true** | CRITICAL |
| `SEC-1` | a path containing `encryption`, `tls`, `password`, `secret`, `kms`, `acl`, `iam`, `policy`, `auth`, `public` is **removed or switched off** | CRITICAL |
| `SEC-2` | a security-related path differs but is not switched off | HIGH |
| `RES-1` | an expected resource is missing | HIGH |
| `RES-2` | an unexpected resource exists | MEDIUM |
| `CAP-1` | `instance_type`, `instance_class`, `disk`, `size`, `capacity`, `iops`, `throughput`, `replica` changed | HIGH |
| `CFG-1` | a property was removed | MEDIUM |
| `CFG-2` | a value differs | MEDIUM |
| `CFG-3` | a property was added | LOW |
| `CFG-0` | nothing matched (fallback) | MEDIUM |

```python
def classify(path: str, drift_type: DriftType, actual: Any) -> SeverityRule:
    """Return the first rule that matches. Pure, so it is trivially testable."""
    lowered = path.lower()
    for rule in SEVERITY_RULES:
        if rule.applies_to and drift_type not in rule.applies_to:
            continue
        if rule.keywords and not any(word in lowered for word in rule.keywords):
            continue
        if rule.disabling_only and not _is_disabling(actual):
            continue
        if rule.enabled_only and not _is_enabling(actual):
            continue
        return rule
    return DEFAULT_RULE
```

Four filters, then return. `continue` means "this row does not apply, try the next".

### The bug the tests found

The first version had `SEC-1` (`disabling_only`) and nothing else. A test flipped
`public_ingress_allowed: false → true` — a security group opening to the world — and the
engine classified it **HIGH** through `SEC-2`, because "switched on" is not "switched
off". Direction matters. `SEC-0` was added with `enabled_only=True` and `EXPOSURE_KEYWORDS`,
and it runs first. The test file records this: *"Found by this test."*

**This is the value of the exercise.** A plausible-looking table had a hole that only a
concrete adversarial example exposed. Write the example first.

**ಕನ್ನಡ.** ಮೊದಲ ಆವೃತ್ತಿಯಲ್ಲಿ "ಆಫ್ ಆದಾಗ" ಎಂದು ಮಾತ್ರ ನೋಡುತ್ತಿತ್ತು. "ಆನ್ ಆದಾಗ" (ಜಗತ್ತಿಗೆ ತೆರೆದುಕೊಂಡಾಗ)
ಎಂಬುದು ಹೆಚ್ಚು ಅಪಾಯಕಾರಿ, ಆದರೆ ಅದು HIGH ಎಂದು ದಾಖಲಾಗುತ್ತಿತ್ತು. ಒಂದು test ಅದನ್ನು ಹಿಡಿಯಿತು,
`SEC-0` ಸೇರಿಸಿದೆವು.

### The brief's example, traced through the table

| Path | Drift type | Actual | Matching row | Severity |
|---|---|---|---|---|
| `instance_type` | MODIFIED | `"t3.small"` | `CAP-1` (`instance_type`) | **HIGH** |
| `disk_size` | MODIFIED | `50` | `CAP-1` (`disk`) | **HIGH** |
| `encryption` | MODIFIED | `false` | `SEC-1` (`encryption`, disabling) | **CRITICAL** |

Three records. This is asserted by
`test_the_brief_example_produces_three_drifts_with_the_right_severity`.

---

## 5. Database: two tables

### `configuration_snapshots`

| Column | Note |
|---|---|
| `project_id` | FK, CASCADE |
| `configuration_name` | e.g. `"web-tier"` |
| `configuration_type` | COMPUTE / STORAGE / NETWORK / DATABASE / SECURITY / IAM / APPLICATION / BACKUP |
| `side` | **`expected` or `actual`** — added beyond the brief |
| `environment` | e.g. `production` |
| `version` | auto-incremented per (project, name, side) |
| `configuration_data` | JSON |
| `checksum` | SHA-256 of the canonical JSON |
| `uploaded_by` | FK, RESTRICT |
| `created_at` | |

Unique: `(project_id, configuration_name, side, version)`.

**Why `side` was added.** The brief lists one `ConfigurationSnapshot` with a single
`configuration_data`. But drift is *a comparison*: you need two documents. Either you add
`side`, or you store both blobs in one row — and then "which version of expected did this
drift come from?" becomes unanswerable. `side` keeps each document independently
versioned, which is what makes the comparison reproducible.

**Why a checksum.** It is the file's fingerprint. Upload the same JSON twice and the
checksum is identical — a cheap duplicate guard, and a fast way to prove later that a
snapshot was not edited after the fact.

```python
def canonical_checksum(data: dict) -> str:
    ...
```

Canonical means `json.dumps(..., sort_keys=True, separators=(",", ":"))` before hashing.
Key order must not change the checksum, or two identical documents look different.

### `drift_records`

| Column | Note |
|---|---|
| `project_id`, `snapshot_id` | `snapshot_id` points at the **expected** side |
| `run_id` | groups all records from one detection run |
| `drift_type` | MODIFIED / ADDED / REMOVED / MISSING_RESOURCE / UNEXPECTED_RESOURCE |
| `resource_name` | first path segment |
| `configuration_path` | full dotted path |
| `expected_value`, `actual_value` | rendered text, `NULL` when absent |
| `severity` | CRITICAL / HIGH / MEDIUM / LOW |
| `severity_reason` | `"SEC-1: A security control is removed or switched off."` |
| `status` | NEW / ACKNOWLEDGED / IN_PROGRESS / RESOLVED / ACCEPTED_RISK |
| `detected_at`, `resolved_at`, `resolved_by`, `resolution_note` | |

`severity_reason` is the answer to "why is this critical?" — a lookup, not an opinion.

---

## 6. The service layer

| Function | Job |
|---|---|
| `create_snapshot` | validate, canonicalise, assign version, store |
| `detect_drift` | load both sides, compare, upsert records |
| `_open_twin` | find an equivalent open record |
| `list_drifts` / `get_drift` | filtered reads |
| `update_drift` | acknowledge / resolve / accept, with a note |
| `drift_summary` | counts by severity and status |

### Idempotence — running detection twice is safe

```text
run 1 -> 3 records, status NEW
run 2 -> 3 records, still 3 rows (same path, same type, same values)
```

Before inserting, `detect_drift` looks for an **open twin**: same path, same type, same
expected and actual values, status in `{NEW, ACKNOWLEDGED, IN_PROGRESS}`. If found, it is
left alone. Nobody's acknowledgement is wiped by a re-run.

Two rules that must not be broken:

- `RESOLVED` and `ACCEPTED_RISK` are **never** touched by detection. A human decision
  outranks a machine.
- If a resolved difference **comes back**, a **new** record is created. The old one stays
  resolved, with its original timestamp. *"Never silently remove historical drift
  records"* — and never rewrite them either.

**ಕನ್ನಡ.** ಅದೇ ತಪ್ಪು ಎರಡನೇ ಬಾರಿ ಕಂಡರೆ ಹೊಸ ಸಾಲು ಸೇರಿಸುವುದಿಲ್ಲ. ಆದರೆ ಒಮ್ಮೆ "ಪರಿಹರಿಸಲಾಗಿದೆ" ಎಂದು
ಮುಚ್ಚಿದ ತಪ್ಪು ಮತ್ತೆ ಕಂಡರೆ **ಹೊಸ** ದಾಖಲೆ ಬರುತ್ತದೆ — ಹಳೆಯದನ್ನು ಬದಲಿಸುವುದಿಲ್ಲ.

### Status machine

```
NEW → ACKNOWLEDGED → IN_PROGRESS → RESOLVED
  └──────────┴──────────────┴────→ ACCEPTED_RISK
```

`RESOLVED` and `ACCEPTED_RISK` are terminal. Both require a note of at least 10
characters — `test_resolution_requires_a_note` enforces it. `NEW → RESOLVED` directly is
allowed: forcing an acknowledgement click first would add a step that proves nothing.

---

## 7. Endpoints

| Method | Path | Role |
|---|---|---|
| POST | `/api/v1/projects/{id}/configurations` | admin, engineer |
| GET | `/api/v1/projects/{id}/configurations` | member |
| GET | `/api/v1/configurations/{id}` | member |
| POST | `/api/v1/projects/{id}/drift-detection` | admin, engineer |
| GET | `/api/v1/projects/{id}/drifts` | member |
| GET | `/api/v1/drifts/{id}` | member |
| PUT | `/api/v1/drifts/{id}` | admin, engineer |
| GET | `/api/v1/projects/{id}/drift-summary` | member |

### Empty configuration is rejected

```python
# app/schemas/configuration.py
# "an empty document would report zero drift, which is indistinguishable from a perfect match"
```

`{}` compared against `{}` yields **no findings** — which the dashboard happily renders as
"all good". That is the most dangerous possible lie. The schema refuses an empty object at
the door.

---

## 8. PowerShell runbook

```powershell
Set-Location "C:\path\to\TransitionProof\backend"

.\.venv\Scripts\python.exe -m pytest tests\test_drift.py -q
```

Expected:

```
20 passed in 9.43s
```

```powershell
$base = "http://127.0.0.1:8000/api/v1"
$h = @{ Authorization = "Bearer $token" }

# Expected side
$expected = @'
{
  "compute": { "instance_type": "t3.medium" },
  "storage": { "disk_size": 100, "encryption": true }
}
'@
Invoke-RestMethod -Method Post "$base/projects/1/configurations" -Headers $h `
  -ContentType "application/json" -Body (@{
      configuration_name = "web-tier"; configuration_type = "compute"
      side = "expected"; environment = "production"
      configuration_data = ($expected | ConvertFrom-Json)
  } | ConvertTo-Json -Depth 6)

# Actual side (a smaller instance, half the disk, encryption off)
$actual = $expected.Replace("t3.medium", "t3.small").Replace("100", "50").Replace("true", "false")
Invoke-RestMethod -Method Post "$base/projects/1/configurations" -Headers $h `
  -ContentType "application/json" -Body (@{
      configuration_name = "web-tier"; configuration_type = "compute"
      side = "actual"; environment = "production"
      configuration_data = ($actual | ConvertFrom-Json)
  } | ConvertTo-Json -Depth 6)

# Detect. No body at all = compare every configuration type that has both sides,
# using the newest snapshot on each side. Sending {"configuration_type":"compute"}
# restricts the run; sending expected_snapshot_id / actual_snapshot_id pins an exact pair.
Invoke-RestMethod -Method Post "$base/projects/1/drift-detection" -Headers $h `
  -ContentType "application/json" -Body "{}" |
  Select-Object run_id, compared_pairs, created, reused

Invoke-RestMethod "$base/projects/1/drifts" -Headers $h |
  Select-Object -ExpandProperty items |
  Select-Object configuration_path, drift_type, severity, severity_reason |
  Format-Table -AutoSize
```

Expected:

```
configuration_path          drift_type  severity  severity_reason
------------------          ----------  --------  ---------------
compute.instance_type       modified    high      CAP-1: A capacity-related value changed...
storage.disk_size           modified    high      CAP-1: A capacity-related value changed...
storage.encryption          modified    critical  SEC-1: A security control is removed...
```

> `ConvertTo-Json` in PowerShell collapses `true` to `"true"` in some versions when the
> input came from a string. If `encryption` is classified `SEC-2` (HIGH) instead of
> `SEC-1` (CRITICAL), your JSON contains the **string** `"false"`, not the boolean.
> Check with `ConvertFrom-Json` and `$x.GetType()`.

---

## 9. Common errors and fixes

| Symptom | Cause | Fix |
|---|---|---|
| `422 configuration_data must not be empty` | `{}` uploaded | Upload the real document; empty means "no drift", which is a lie |
| `409 duplicate_snapshot` | Same (name, side, version) | Version is auto-assigned; do not send it |
| `409 detection_needs_both_sides` | Only expected, or only actual | Upload both sides for that configuration name |
| `422 snapshot_side_mismatch` | Pinned a `side="actual"` snapshot as expected | Pin the right side |
| Every drift is `CFG-2` MEDIUM | Your keys do not contain any keyword | Either the paths genuinely are unclassified (correct!) or your key names are unusual — extend the table and document it |
| Re-running detection keeps creating rows | Values differ slightly between runs (timestamps, hostnames) | Exclude volatile fields from the export |
| `new → resolved` fails | Illegal transition | Allowed; check you sent a 10+ character note |
| Drift counts differ from CI | List order compared by index | Add `"name"` to list items so they match by name |

---

## 10. What this phase deliberately does not do

- It does **not** read Terraform state or call AWS APIs. Input is JSON you provide. Live
  discovery is a Phase 11+ concern and would require credentials.
- It does **not** auto-fix anything. It records the difference; a human decides.
- It does **not** delete old drift records, ever.
- It does **not** guess severity by AI. Every severity traces to a named code in a table
  you can read and change.

---

## 11. Exercises

1. **Run the brief's example** through `compare_configurations` in a Python shell and
   print `[(d.configuration_path, d.severity.value) for d in result]`. Confirm the three
   rows above.

2. **Break the type guard.** Compare `{"a": 1}` with `{"a": True}`. Explain why
   `expected == actual` is `True` in Python and why the engine still reports a difference.

3. **Reorder a list.** Two lists of named objects in different orders. Confirm **zero**
   drifts. Then remove the `"name"` keys and confirm the count jumps.

4. **A missing server.** Expected has `{"web": {...}, "db": {...}}`, actual has only
   `{"web": {...}}`. What `drift_type` and severity do you get, and why does nesting depth
   change it?

5. **Prove idempotence.** Run detection three times without changing anything. Count the
   rows via `GET /projects/1/drifts`. Then change one value and re-run; there must be
   exactly one **new** row.

6. **Resolve, then reintroduce.** Resolve `storage.encryption`. Change `encryption` to
   `true`, re-run (nothing — correct), then back to `false`, re-run. You must now have two
   encryption records: one RESOLVED, one NEW.

7. **Add a rule.** Add `backup` to `CAPACITY_KEYWORDS` and predict which of your drifts
   change severity. Verify. Then decide honestly whether that was a good change.

---

## 12. Kannada summary

- **Drift** = "ಇರಬೇಕಾದ್ದು" ಮತ್ತು "ಇರುವುದು" ನಡುವಿನ ವ್ಯತ್ಯಾಸ.
- **Recursive comparison** = ಒಂದೇ function ತನ್ನನ್ನು ಚಿಕ್ಕ ಚಿಕ್ಕ ಭಾಗಗಳ ಮೇಲೆ ಕರೆದುಕೊಳ್ಳುತ್ತದೆ.
- **Snapshot** = ಒಂದು ಸಮಯದ config ನ ಪ್ರತಿ. **Checksum** = ಆ ಪ್ರತಿಯ ಬೆರಳಚ್ಚು.
- **Severity table** = ಮೊದಲು ಹೊಂದುವ ಸಾಲು ಗೆಲ್ಲುತ್ತದೆ. ಪ್ರತಿ ದಾಖಲೆಯಲ್ಲಿ ಕಾರಣದ code ಇರುತ್ತದೆ.
- **Idempotent** = ಅದೇ detection ಎರಡು ಬಾರಿ ಓಡಿಸಿದರೂ ಹೊಸ ಸಾಲು ಸೇರುವುದಿಲ್ಲ.
- **History** = ಎಂದಿಗೂ ಅಳಿಸುವುದಿಲ್ಲ, ಎಂದಿಗೂ ಬದಲಿಸುವುದಿಲ್ಲ.
