# Phase 13 — Testing, Security Review and Dependency Hygiene

**Status:** complete. Every number below was produced by a command on this machine.
**Kannada summary in each section.**

---

## 1. What this phase is

Phase 13 is the phase where the project stops saying "it should work" and starts producing
evidence that it does — and where the things that were *found* while producing that evidence
get fixed rather than documented as future work.

Three activities:

1. **Regression:** run everything, count it, publish the count.
2. **Security review:** read the code for the classes of bug that matter here — path
   traversal, stored XSS, IDOR, header injection, secret leakage, open redirect.
3. **Dependency hygiene:** measure the third-party risk instead of assuming it is zero.

**Kannada.** ಈ ಹಂತದಲ್ಲಿ "ಕೆಲಸ ಮಾಡಬೇಕು" ಎನ್ನುವುದನ್ನು ನಿಲ್ಲಿಸಿ, "ಕೆಲಸ ಮಾಡುತ್ತದೆ ಎಂಬುದಕ್ಕೆ ಸಾಕ್ಷ್ಯ"
ಕೊಡುತ್ತೇವೆ. ಮತ್ತು ಸಿಕ್ಕ ತಪ್ಪುಗಳನ್ನು ಮುಂದಿನ ಕೆಲಸ ಎಂದು ಬರೆಯದೆ, ಈಗಲೇ ಸರಿಪಡಿಸುತ್ತೇವೆ.

---

## 2. Actual test results

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q --junitxml=../test-results.xml
```

```
329 passed in 686.31s (0:11:26)
```

```powershell
cd frontend
npm test
```

```
 Test Files  5 passed (5)
      Tests  44 passed (44)
```

| Suite | Files | Tests | Passed | Failed | Skipped |
|---|---|---|---|---|---|
| Backend (`pytest`) | 21 | 329 | **329** | 0 | 0 |
| Frontend (`vitest`) | 5 | 44 | **44** | 0 | 0 |

Test isolation, restated because it is the part people get wrong: every backend test gets
its **own SQLite file** in a `tmp_path`, created from the models and discarded afterwards.
No test touches `transitionproof.db`, and no test depends on another test's rows.

**Kannada.** Backend 329, Frontend 44 - ಎಲ್ಲವೂ ಉತ್ತೀರ್ಣ, ಒಂದೂ fail ಇಲ್ಲ. ಪ್ರತಿ ಪರೀಕ್ಷೆಗೂ
ತನ್ನದೇ ಆದ ತಾತ್ಕಾಲಿಕ database - ಹಾಗಾಗಿ ಒಂದು ಪರೀಕ್ಷೆ ಇನ್ನೊಂದಕ್ಕೆ ಕಿರುಕುಳ ಕೊಡುವುದಿಲ್ಲ.

---

## 3. What the backend tests actually cover

| Area | Representative tests |
|---|---|
| Config and startup | `test_api_v1`, `test_db`, `test_probes`, `test_docs` |
| Auth and sessions | `test_auth` (register, login, refresh-less JWT, logout/deny-list, password policy) |
| RBAC and ownership | `test_rbac`, `test_project_ownership`, `test_users_admin` |
| Projects | `test_projects_api`, `test_project_status` |
| Evidence | `test_evidence` (magic bytes, traversal, archives, zip-bomb guard, download headers) |
| Verification engine | `test_verifications` (pure rules, PASSED/FAILED/BLOCKED/NEEDS_REVIEW, overrides) |
| Drift | `test_drift` (severity rules, list matching, status transitions) |
| Risk | `test_risks` (rule-driven assessment, scoring, remediation) |
| Readiness | `test_readiness` (weights, dimensions, gates, history) |
| Audit and reports | `test_reports`, `test_audit_coverage` |
| Seams | `test_intelligence_integration` (evidence → verification → drift → risk → readiness) |
| Error shape | `test_errors` |

**Kannada.** ಪ್ರತಿ module ಗೂ ಪ್ರತ್ಯೇಕ ಪರೀಕ್ಷೆ, ಜೊತೆಗೆ ಜೋಡಣೆಯ (seam) ಪರೀಕ್ಷೆ. ಒಂದೊಂದು
module ಸರಿಯಾಗಿದ್ದರೂ ಜೋಡಣೆಯಲ್ಲಿ ತಪ್ಪು ಬರುತ್ತದೆ - ಅದಕ್ಕೆ `test_intelligence_integration`.

---

## 4. Dependency security — measured, then fixed

### Python

```powershell
.\.venv\Scripts\python.exe -m pip_audit -r requirements.txt
```

```
No known vulnerabilities found
```

### npm, before

```
15 vulnerabilities (8 moderate, 5 high, 2 critical)
```

Full triage, because "15 vulnerabilities" tells you nothing actionable:

| Package | Severity | Production? | Advisory | Fix |
|---|---|---|---|---|
| `react-router`, `react-router-dom`, `@remix-run/router` | high | **yes** | XSS via open redirect / untrusted paths | 7.18.7 |
| `postcss` | high | build time | XSS via unescaped `</style>` in stringify | 8.5.34 |
| `vite` | high | dev server | dev server reachable cross-origin | 8.4.0 (major) |
| `vitest`, `tinypool` | critical | dev only | RCE when the Vitest API server is listening / prototype pollution gadget | 5.x (major) |
| `esbuild` | moderate | dev only | dev server request proxying | via vite |
| `@typescript-eslint/*`, `minimatch` | moderate | lint only | ReDoS in glob parts | 8.74.0 |
| `@vitest/mocker` | moderate | dev only | path traversal in redirect mock | via vitest |

### What was changed

```powershell
npm install --save-exact react-router-dom@7.18.7
npm install --save-exact vite@5.4.21 postcss@8.5.34
npm install --save-dev --save-exact @vitejs/plugin-react@4.7.0 `
    @typescript-eslint/eslint-plugin@8.74.0 @typescript-eslint/parser@8.74.0
```

`npm audit fix` alone changed **nothing**, and that is worth understanding: every dependency
in `package.json` is pinned **exactly** (`"vite": "5.4.8"`), so npm had no range to move
inside. The pins are deliberate — a build that silently drifts is how "works on my machine"
happens — but it means upgrades are an explicit decision, made above, not a side effect.

### Result

```
6 vulnerabilities (3 moderate, 1 high, 2 critical)
```

All six are **development-only**: `vite`, `vite-node`, `esbuild`, `vitest`, `tinypool`,
`@vitest/mocker`. Verified rather than assumed:

```powershell
npm ls react-router-dom --omit=dev --depth=0
# transitionproof-frontend@1.0.0
# `-- react-router-dom@7.18.7     <- the only runtime dependency left in the audit
```

**Production dependencies: 0 known vulnerabilities.**

### Why the remaining six are not fixed in this pass

| Item | Why not | Mitigation in this project |
|---|---|---|
| `vitest` / `tinypool` (critical) | fix is vitest 5.x, two majors beyond the runner this suite is written against; `npm audit fix --force` would install an untested major | tests run in CI and locally as `vitest run`; no Vitest API server is ever exposed on a network interface |
| `vite` / `esbuild` (high, moderate) | fix is vite 8.x, a build-toolchain migration with no functional gain here | the dev server binds to localhost and is never used in production; the container serves static files through nginx |
| `vite-node`, `@vitest/mocker` (moderate) | arrive with vitest | same as above |

That is a **judgement, written down**, not a claim that they are harmless. Anyone running a
Vitest watch server on a public interface is exposed and should upgrade.

**Kannada.** `npm audit fix` ಏನನ್ನೂ ಬದಲಿಸಲಿಲ್ಲ - ಏಕೆಂದರೆ ಪ್ರತಿ package ಸಹಿ (exact version)
ಮಾಡಲಾಗಿದೆ. ಆದ್ದರಿಂದ ನಾವೇ ಉದ್ದೇಶಪೂರ್ವಕವಾಗಿ upgrade ಮಾಡಿದೆವು. ಉಳಿದ 6 ದೋಷಗಳು dev-only.
Production ಅವಲಂಬನೆಗಳಲ್ಲಿ ಒಂದೂ ದೋಷ ಇಲ್ಲ - `npm ls --omit=dev` ಅದನ್ನು ಸಾಬೀತು ಮಾಡುತ್ತದೆ.

---

## 5. Security review — what was found by reading the code

### 5.1 Open redirect (found in Phase 13, fixed)

`Login` navigated to `location.state.from` after sign-in. React Router 6's advisories are
precisely about `navigate()` with an untrusted path: a `from` of `https://evil.example` or
`//evil.example` turns the login form into a redirector that carries our domain's trust.

```tsx
// src/pages/Login.tsx
export function safeRedirectTarget(candidate: string | undefined): string {
  if (!candidate || !candidate.startsWith("/") || candidate.startsWith("//")) return "/";
  return candidate;
}
```

Only a same-origin absolute path survives. `//evil.example` is rejected explicitly because
it starts with `/` but is still another host. Five tests pin the behaviour, including
`javascript:alert(1)` and the protocol-relative form.

**Upgrading React Router to 7.18.7 fixes the library; this guard fixes the *call site*.
Both are needed: a patched router still cannot know that a particular argument is hostile.**

**Kannada.** Library upgrade ಮಾಡಿದರೂ ಸಾಲದು - ನಮ್ಮ code ಕೂಡ ರಕ್ಷಿಸಬೇಕು. `//evil.example`
`/` ನಿಂದ ಶುರುವಾಗುತ್ತದೆ, ಆದರೆ ಅದು ಬೇರೆ site. ಅದಕ್ಕೆ ಪ್ರತ್ಯೇಕ ಪರಿಶೀಲನೆ.

### 5.2 XSS (reviewed, no finding)

- Grep for `dangerouslySetInnerHTML`, `innerHTML`, `window.location`, `location.href` →
  **no matches** in `src/`.
- Every server string is rendered as text through JSX, which escapes by default.
- Uploaded HTML/SVG is refused by extension and by archive member inspection (Phase 6), and
  every download is served as `attachment`, never inline.

### 5.3 The other classes, and where they were closed

| Risk | Control | Where |
|---|---|---|
| Path traversal on upload | filename reduced to its last path segment, printable-filtered, extension allow-list | `services/file_validation.py` |
| Stored XSS via uploaded HTML/SVG | blocked extensions; archive members inspected individually | same |
| Zip bomb | declared uncompressed total capped at 200 MB | same |
| MIME spoofing | magic bytes checked, not the client's content-type | same |
| IDOR | every id authorised against its project; invisible → 404 | `services/*` |
| Header injection | quotes stripped, RFC 5987 `filename*` | `api/v1/evidence.py` |
| Secrets in logs/audit | `_FORBIDDEN_KEYS` scrub; JWT never logged | `services/audit.py` |
| Brute force on login | constant-time-ish failure path (`simulate_verification`) so unknown email and bad password are indistinguishable | `services/users.py` |

### 5.4 What this is not

Not a penetration test, not a threat model, not a certification. No SAST beyond `ruff`, no
dynamic scanning, no dependency licence review.

**Kannada.** ಇದು penetration test ಅಲ್ಲ. ನಾವು ತಿಳಿದ ವರ್ಗಗಳನ್ನು ಪರಿಶೀಲಿಸಿ ಸರಿಪಡಿಸಿದ್ದೇವೆ;
ಉಳಿದ ಅಪಾಯಗಳನ್ನು ಮುಚ್ಚಿಡಲಿಲ್ಲ.

---

## 6. Two defects the tests caught (and why they count as Phase 13 work)

| Defect | Symptom | Fix |
|---|---|---|
| Audit rows only flushed, never committed | a row appeared in tests that shared a session, then vanished when the session closed — the trail would have been quietly empty in production | `commit=True` at every audit call site |
| 401 on `/auth/login` treated as session expiry | the sign-in form said "Your session expired" instead of "Email or password is incorrect." | the api client now exempts the credential endpoints |

Both were invisible to a passing suite until a test asked the right question. That is the
argument for request-level tests over unit tests of the same function.

**Kannada.** ಎರಡೂ ದೋಷಗಳು "ಎಲ್ಲಾ ಪರೀಕ್ಷೆ ಉತ್ತೀರ್ಣ" ಎಂದು ಕಾಣುತ್ತಿದ್ದಾಗಲೂ ಇದ್ದವು. ಸರಿಯಾದ
ಪ್ರಶ್ನೆ ಕೇಳಿದಾಗ ಮಾತ್ರ ಹೊರಬಂದವು.

---

## 7. Reproduce everything on this page

```powershell
# backend
cd backend
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\python.exe -m alembic check
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pip_audit -r requirements.txt

# frontend
cd ..\frontend
npm ci
npm run lint
npm test
npm run build
npm audit
```

| Command | Actual result |
|---|---|
| `ruff check .` | All checks passed! |
| `alembic check` | No new upgrade operations detected. |
| `alembic current` | `94f0ac658d5c (head)` |
| `pytest -q` | 329 passed in 686.31s |
| `pip-audit -r requirements.txt` | No known vulnerabilities found |
| `tsc --noEmit` | clean |
| `tsc --noEmit -p tsconfig.test.json` | clean |
| `npm test` | 44 passed (5 files) |
| `npm run build` | ✓ built (chunk-size warning only) |
| `npm audit` | 6 dev-only (3 moderate, 1 high, 2 critical) |

---

## 8. Known limitations carried forward

| Limitation | Impact | Next step |
|---|---|---|
| No integration test against PostgreSQL | SQLite differences (types, constraints) can hide | CI service container + the same suite |
| Remaining npm advisories are dev-only but real | a developer running a network-exposed Vitest server is exposed | plan the vitest 5 / vite 8 migration |
| No load or performance test | latency claims are limited to the rule thresholds | k6 or locust against the container |
| No coverage gate | untested paths can be added without anyone noticing | `pytest --cov` with a failing threshold |
| Frontend tests cover behaviour, not visuals | a broken layout passes | Playwright screenshot tests |

**Kannada.** ಉಳಿದ ಮಿತಿಗಳು: PostgreSQL ನಲ್ಲಿ ಪರೀಕ್ಷೆ ಇಲ್ಲ, load test ಇಲ್ಲ, coverage ಮಿತಿ ಇಲ್ಲ,
ದೃಶ್ಯ (visual) ಪರೀಕ್ಷೆ ಇಲ್ಲ. ಇವು ಮುಂದಿನ ಕೆಲಸ - ಮುಚ್ಚಿಡಲಿಲ್ಲ.

---

## 15. Update — 1 December 2026: zero advisories, and PostgreSQL proven

This section supersedes the counts in §4 and §5. Everything below was executed on this
machine; nothing is projected.

### 15.1 Every npm advisory is gone

The six development-only advisories listed in §4 needed major upgrades. They were taken,
because the React application itself does not depend on them - only the build and test
toolchain does, and a 44-test suite proves the toolchain still works.

| Package | Before | After | Why |
|---|---|---|---|
| `vite` | 5.4.21 | **8.4.0** | advisory fixed only in 8.x; requires Node `^20.19 || >=22.12` |
| `vitest` | 2.1.9 | **5.1.2** | the `tinypool` / API-server advisories are fixed from 5.x |
| `@vitejs/plugin-react` | 4.7.0 | **6.3.0** | 6.x is the release that supports Vite 8 |
| `postcss` | 8.4.47 | 8.5.34 | transitive fix, already non-major |

`node -v` → **v22.23.2**, which satisfies both engines constraints.

Verified after the upgrade:

```
$ npx tsc --noEmit            -> no output (clean)
$ npx vitest run              -> Test Files 5 passed (5) | Tests 44 passed (44)
$ npm run build               -> dist/assets/index-*.js 625.77 kB | built in 3.79s
$ npm audit                   -> found 0 vulnerabilities
$ npm audit --omit=dev        -> found 0 vulnerabilities
```

Vite 8 builds with Rolldown, so the chunk-size warning text differs from §5; the warning
itself (625.77 kB > 500 kB) is unchanged and still accepted.

**Kannada.** ಈಗ `npm audit` ಎರಡೂ ಸಂದರ್ಭದಲ್ಲಿ (ಎಲ್ಲಾ dependencies, ಮತ್ತು production ಮಾತ್ರ)
**0 vulnerabilities** ತೋರಿಸುತ್ತದೆ. Vite 8 ನಲ್ಲಿ build ಒಡೆದಿಲ್ಲ - 44 test ಗಳು ಚೆನ್ನಾಗಿ
ಓಡುತ್ತವೆ, TypeScript check ಶುದ್ಧ.

### 15.2 PostgreSQL integration tests — and a deploy blocker they caught

The suite had never run against PostgreSQL. Worse, it **could not**: `requirements.txt` had
no PostgreSQL driver at all, so the application could only ever talk to SQLite no matter
what `DATABASE_URL` said. `psycopg[binary]>=3.2,<4.0` is now a runtime dependency.

`tests/test_postgres_integration.py` adds **11 integration tests** that create a throw-away
database (`tp_it_<random>`), migrate it with Alembic, exercise it, and drop it. They are
opt-in:

```
$env:TP_TEST_POSTGRES_URL = "postgresql+psycopg://tp_test:tp_test_only_pw@127.0.0.1:55432/tp_test"
python -m pytest tests/test_postgres_integration.py -q
```

**Result: 11 passed** (15.83 s). What they cover, in order: connection and driver identity;
Alembic reaches the script head; every model table exists; **foreign keys enforced**;
**unique constraints enforced**; rollback discards an uncommitted row; project CRUD over
HTTP; evidence upload with checksum; audit rows read back; report bytes and SHA-256
round-trip; readiness assessment persisted with its dimension array.

**The first run failed, and that was the point.** Alembic aborted with:

```
sqlalchemy.exc.IdentifierError: Identifier
'uq_configuration_snapshots_project_id_configuration_name_side_version'
exceeds maximum length of 63 characters
```

PostgreSQL truncates identifiers at 63 bytes; SQLite has no limit. The schema simply could
not be created on the database the deployment targets. Renamed to
`uq_config_snapshots_project_name_side_version` (45 characters) in both the model and the
migration that creates it.

Two smaller lessons came out of the same run, both now encoded in the test file:

1. **Settings are a long-lived object.** Setting `DATABASE_URL` after import does not
   redirect `migrations/env.py`, which reads `settings.database_url`. The first attempt
   migrated the developer's SQLite file and every table was "missing" in PostgreSQL.
2. **JSON null is not SQL null.** `where payload is not null` matched rows whose JSON
   document was literally `null`. The test now pins the action it expects a payload on.

**Kannada.** PostgreSQL ನಲ್ಲಿ schema ಸೃಷ್ಟಿಯಾಗುತ್ತಿರಲಿಲ್ಲ - ಒಂದು constraint ಹೆಸರು 63 ಅಕ್ಷರಕ್ಕಿಂತ
ದೊಡ್ಡದಿತ್ತು. SQLite ಗೆ ಇದು ಸಮಸ್ಯೆ ಅಲ್ಲ, ಹಾಗಾಗಿ 329 test ಗಳು ಇದನ್ನು ಹಿಡಿಯಲಿಲ್ಲ. ಈಗ ಹೆಸರು ಚಿಕ್ಕದಾಗಿದೆ
ಮತ್ತು 11 PostgreSQL test ಗಳು pass ಆಗುತ್ತವೆ.

### 15.3 What the PostgreSQL suite deliberately does not do

- It does not run in the default suite; without `TP_TEST_POSTGRES_URL` the 11 tests are
  reported as **skipped**, so a laptop without Docker still gets a fast green run.
- It does not test concurrency (two sessions racing on the same row). That needs its own
  design, and pretending a single-threaded test proves it would be worse than saying so.
- It does not cover the S3/S3-compatible storage backend; storage is still filesystem-only.
