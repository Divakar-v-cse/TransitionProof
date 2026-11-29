# Phase 11 — React Frontend

**Status:** complete. **Verified by:** `npm run build` (tsc + vite) and 39 automated frontend
tests. **Kannada summary at the end of every section.**

---

## 1. What this phase is

Phase 11 turns the JSON API into something a person can use: a React single-page app that
signs in, lists projects, and walks one migration through evidence → verification →
drift → risk → remediation → readiness → audit → reports.

**Nothing in this phase changes the backend.** The frontend is a client of the endpoints
that already exist. If a screen needs data the API does not return, the fix belongs in
the API, not in a hard-coded array in the browser.

**What existed before this phase:** `frontend/README.md` and nothing else. The
prerequisite audit (`docs/PHASE-10-TO-15-PREREQUISITE-AUDIT.md`) recorded that, which is
why building the UI was not "replacing working code".

**Kannada.** ಈ ಹಂತದಲ್ಲಿ backend ಬದಲಾಗಿಲ್ಲ. ಬ್ರೌಸರ್‌ನಲ್ಲಿ ಕಾಣುವ ಪ್ರತಿಯೊಂದು ಸಂಖ್ಯೆಯೂ API
ನಿಂದ ಬರುತ್ತದೆ. ಹಿಂದೆ `frontend/README.md` ಮಾತ್ರ ಇತ್ತು - ಹಾಗಾಗಿ ಹೊಸದಾಗಿ ಬರೆದದ್ದು ಸರಿ.

---

## 2. The files that exist

```
frontend/
  package.json            React 18.3, react-router-dom 6.26, recharts 2.12, Vite 5.4, TS 5.6
  vite.config.ts          dev server on 5173, /api proxied to 127.0.0.1:8000
  vitest.config.ts        test runner: jsdom, globals, tests/ folder
  tsconfig.json           strict mode, includes src only (the build never compiles tests)
  tsconfig.test.json      same settings + test globals, includes src + tests
  tailwind.config.js      brand / surface / ink colour tokens
  nginx.conf              SPA fallback + /api proxy for the container image (Phase 14)
  src/main.tsx            BrowserRouter + AuthProvider + ToastProvider
  src/App.tsx             every route, plus the Protected wrapper
  src/lib/api.ts          the ONLY place that calls fetch
  src/lib/auth.tsx        session state: login, register, logout, reload, canWrite, isAdmin
  src/lib/format.ts       badgeClass, humanise, formatDate(Time), formatBytes, scoreTone
  src/components/ui.tsx   Card, Stat, Badge, Table, Pagination, Modal, Toast, Field, ...
  src/components/Layout.tsx      sidebar, mobile header, sign-out
  src/components/ProjectNav.tsx  the ten project tabs
  src/pages/*.tsx         18 pages (list below)
  tests/*.test.ts(x)      39 tests: api, auth, routes, login, projects
```

The 18 pages: `Login, Register, Dashboard, Projects, ProjectForm, ProjectDetail, Evidence,
Verifications, Configurations, Drifts, Risks, Remediation, Readiness, Audit, Reports,
Profile, Users, NotFound`.

**Kannada.** `src/lib/api.ts` ಒಂದೇ ಕಡೆ HTTP. `src/pages` ನಲ್ಲಿ 18 ಪುಟಗಳು. `tests/` ನಲ್ಲಿ
39 ಪರೀಕ್ಷೆಗಳು. Build ಗೆ test ಫೈಲ್‌ಗಳು ಸೇರುವುದಿಲ್ಲ (`tsconfig.json` ನಲ್ಲಿ `include: ["src"]`).

---

## 3. The HTTP contract (`src/lib/api.ts`)

Every page imports `api<T>()`. No component builds a URL by hand, so moving an endpoint is
a one-file change and the TypeScript compiler finds every caller.

```ts
const BASE = import.meta.env.VITE_API_BASE ?? "/api/v1";
const TOKEN_KEY = "tp.access_token";

export async function api<T>(path: string, options: RequestOptions = {}): Promise<T>
```

What it does, in order:

| Step | Behaviour | Why it matters |
|---|---|---|
| Auth header | `Authorization: Bearer <token>` when one is stored | One place knows the header name |
| FormData | never sets `Content-Type` | The browser must add the multipart boundary |
| JSON body | sets `Content-Type: application/json` and stringifies | Callers pass objects, not strings |
| Network failure | `ApiError(0, "network_error", ...)` | A dead backend is a message, not a white screen |
| Abort | rethrows the `AbortError` untouched | Cancelling a request is not an error to display |
| **401** | clears the token, dispatches `tp:unauthorized`, throws | One expiry rule for the whole app |
| **401 on `/auth/login`** | throws with the server's message, no token clearing | A wrong password is not an expired session |
| 204 | returns `undefined` | `DELETE` has no body to parse |
| Error body | reads `detail` (string, object, or validation array) | FastAPI has three error shapes |

The login exception was found by a test, not by reading the code: the 401 branch used to
replace *"Email or password is incorrect."* with *"Your session expired. Please sign in
again."* on the sign-in form itself. `tests/api.test.ts` and `tests/Login.test.tsx` now pin
both halves of that rule.

**Kannada.** ಒಂದೇ ಕಡೆ HTTP ಕರೆ. ಒಂದು ವಿಶೇಷ ನಿಯಮ: login ನಲ್ಲಿ 401 ಬಂದರೆ ಅದು "ತಪ್ಪು ಪಾಸ್‌ವರ್ಡ್",
"session ಮುಗಿಯಿತು" ಅಲ್ಲ. ಈ ತಪ್ಪನ್ನು ಪರೀಕ್ಷೆಯೇ ಹಿಡಿದಿತ್ತು.

---

## 4. Session state (`src/lib/auth.tsx`)

```ts
interface AuthState {
  user: User | null;
  loading: boolean;
  login(email, password): Promise<void>;
  register(payload): Promise<void>;
  logout(): Promise<void>;
  reload(): Promise<void>;
  canWrite: boolean;   // admin or engineer
  isAdmin: boolean;    // admin only
}
```

- On mount, `reload()` reads the token. **No token → no request at all**, so an anonymous
  visitor never triggers a pointless `/auth/me`.
- A 401 during reload is already handled by `api.ts`; anything else (a 500, a dead server)
  also leaves the user signed out but is *not* reported as success.
- The provider listens for `tp:unauthorized` and drops the user, so a token that expires
  mid-session sends every route back to `/login` without each page writing its own logic.
- `useAuth()` **throws** outside the provider. A silent `null` would make every page render
  as "logged out" and hide a wiring mistake.

**Kannada.** Token ಇಲ್ಲದಿದ್ದರೆ ಯಾವ ಕರೆಯೂ ಆಗುವುದಿಲ್ಲ. Token ಮುಗಿದರೆ ಎಲ್ಲಾ ಪುಟಗಳೂ ತಾನಾಗಿಯೇ
login ಗೆ ಹೋಗುತ್ತವೆ. Provider ಹೊರಗೆ `useAuth()` ಬಳಸಿದರೆ ನೇರವಾಗಿ error - ಮೌನವಾಗಿ fail ಆಗುವುದಿಲ್ಲ.

---

## 5. Routing and protection (`src/App.tsx`)

```tsx
function Protected({ children, adminOnly = false }) {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <Spinner label="Checking your session..." />;
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  if (adminOnly && user.role !== "admin") return <Navigate to="/" replace />;
  return <Layout>{children}</Layout>;
}
```

| Route | Page |
|---|---|
| `/login`, `/register` | public; a signed-in user is redirected to `/` |
| `/` | Dashboard |
| `/projects`, `/projects/new`, `/projects/:id`, `/projects/:id/edit` | list, create, overview, edit |
| `/projects/:id/evidence` … `/reports` | the ten project tabs |
| `/profile` | Profile |
| `/admin/users` | Users — `adminOnly` |
| `*` | NotFound |

Two details that are easy to get wrong:

1. `state={{ from: location.pathname }}` is what makes "sign in, then go where I was
   going" work. `Login` reads it and navigates back.
2. `adminOnly` **redirects**, it does not render a "forbidden" page. Hiding the link is a
   courtesy; the server still decides. A viewer who types `/admin/users` lands on `/`.

**Kannada.** `state.from` ಇಲ್ಲದಿದ್ದರೆ login ಆದ ಮೇಲೆ ಬೇರೆ ಪುಟಕ್ಕೆ ಹೋಗುತ್ತದೆ. `adminOnly`
ಇದ್ದರೆ ಆ ಪುಟವೇ ತೆರೆಯುವುದಿಲ್ಲ. ಆದರೂ ನಿರ್ಧಾರ ಮಾಡುವುದು backend ಮಾತ್ರ.

---

## 6. Roles in the UI

`canWrite` and `isAdmin` only decide **what is shown**:

| Element | Rule | Where |
|---|---|---|
| "New project" / "Create project" | `canWrite` | `Projects.tsx` |
| Evidence upload form | `canWrite` | `Evidence.tsx` |
| Delete evidence | `isAdmin` | `Evidence.tsx` |
| Run detection / assessment / execute | `canWrite` | `Drifts`, `Risks`, `Readiness`, `Verifications` |
| Delete project, edit link | `isAdmin`, `canWrite` | `ProjectDetail.tsx` |
| Users menu item | `isAdmin` | `Layout.tsx` |

A viewer who bypasses the UI with `curl` still gets 403 from the API. Two layers, one
authority.

**Kannada.** UI ನಲ್ಲಿ ಬಟನ್ ಮರೆಮಾಡುವುದು ಸೌಜನ್ಯ. ಅಧಿಕಾರ ನಿರ್ಧರಿಸುವುದು server. `curl`
ಬಳಸಿದರೂ viewer ಗೆ 403 ಬರುತ್ತದೆ.

---

## 7. What each screen actually reads

| Page | Endpoints used |
|---|---|
| Dashboard | `GET /projects` + per-project `evidence`, `verification-summary`, `drift-summary`, `risk-summary`, `readiness` |
| Projects | `GET /projects?limit&offset&status` |
| ProjectDetail | `GET /projects/{id}`, summaries, members |
| Evidence | `GET/POST /projects/{id}/evidence`, `PUT/DELETE /evidence/{id}`, download |
| Verifications | list, `POST /verifications/{id}/execute`, history |
| Configurations | list snapshots, `POST /projects/{id}/configurations`, `POST …/drift-detection` |
| Drifts | `GET /projects/{id}/drifts`, `PUT /drifts/{id}` |
| Risks | `POST /projects/{id}/risk-assessment`, `PUT /risks/{id}`, remediation |
| Remediation | `GET /projects/{id}/remediation-plans` |
| Readiness | `POST /projects/{id}/readiness-assessment`, history, weights |
| Audit | `GET /projects/{id}/audit-logs?action=&limit=&offset=` |
| Reports | `POST /projects/{id}/reports/generate`, `GET /reports/{id}/download` |

**The dashboard does not invent numbers.** Detail is loaded for the eight most recent
projects and the page says so (`MAX_DETAIL = 8`). Each per-project call is wrapped in
`Promise.allSettled`, so one failing summary renders `-` for that cell instead of a
confident zero. A zero would be a claim; a dash is honest.

**Kannada.** Dashboard ನಲ್ಲಿ ಒಂದು ಕರೆ fail ಆದರೆ ಆ ಜಾಗದಲ್ಲಿ `-` ಕಾಣುತ್ತದೆ, `0` ಅಲ್ಲ. ಕಾರಣ:
`0` ಎಂದರೆ "ಶೂನ್ಯ" ಎಂದು ಹೇಳುವುದು; `-` ಎಂದರೆ "ನನಗೆ ಗೊತ್ತಿಲ್ಲ".

---

## 8. Tests (39, and what each file proves)

Runner: **Vitest** (it reuses the Vite transform, so no second build toolchain) with
**jsdom** and **React Testing Library**. Configuration: `vitest.config.ts`, setup in
`tests/setup.ts`.

```powershell
cd frontend
npm test                 # vitest run
npm run test:watch       # interactive
npm run test:types       # tsc -p tsconfig.test.json, type-checks the tests too
```

| File | Tests | Proves |
|---|---|---|
| `tests/api.test.ts` | 13 | token header, query building, JSON vs FormData, 204, 401 expiry vs login 401, error shapes, network error, abort |
| `tests/auth.test.tsx` | 7 | anonymous with no network call, session restore, viewer read-only, admin flags, 401 drops the user, global event, provider guard |
| `tests/App.test.tsx` | 8 | anonymous redirect, `from` preserved, dashboard, Users link admin-only, viewer bounced from `/admin/users`, 404, sign-out |
| `tests/Login.test.tsx` | 5 | success stores token and navigates, trimmed email, server message on bad credentials, busy state disabled, register link |
| `tests/projects.test.tsx` | 6 | list rendering, create link by role, viewer sees no create control, 503 surfaces, create posts the right body, 409 stays on the form |

`tests/helpers.tsx` supplies `mockApi(...)`, which **throws on any request it was not told
about**. A page that starts calling a new endpoint fails loudly instead of quietly
rendering an empty state.

**Actual result:**

```
 Test Files  5 passed (5)
      Tests  39 passed (39)
```

**Kannada.** 39 ಪರೀಕ್ಷೆಗಳು, ಎಲ್ಲವೂ ಉತ್ತೀರ್ಣ. `mockApi` ತಿಳಿಯದ ಕರೆ ಬಂದರೆ ನೇರವಾಗಿ fail
ಮಾಡುತ್ತದೆ - ಹಾಗಾಗಿ ಹೊಸ endpoint ಸೇರಿಸಿದಾಗ ಮರೆತುಹೋಗುವುದಿಲ್ಲ.

---

## 9. One accessibility fix this phase forced

`Field` used to render `<label>` with no `htmlFor` and no wrapping element, so the label
was decoration: clicking it did not focus the input, and a screen reader announced an
unnamed field. The tests could only query fields by guessing DOM order, which is exactly
the sign that a real user cannot query them at all.

```tsx
const id = useId();
const control = isValidElement(children)
  ? cloneElement(children as ReactElement<{ id?: string }>, { id })
  : children;
```

Now every `Field` label is associated with its control, and tests say
`getByLabelText("Project name")` — the same thing a person reads.

**Kannada.** Label ಒತ್ತಿದರೆ ಈಗ input ಗೆ focus ಹೋಗುತ್ತದೆ. Screen reader ಗೂ ಹೆಸರು ಸಿಗುತ್ತದೆ.
ಪರೀಕ್ಷೆಯಲ್ಲಿ `getByLabelText("Project name")` ಎಂದು ಬರೆಯಲು ಇದೇ ಕಾರಣ.

---

## 10. Build and run

```powershell
cd frontend
npm ci
npm run build      # tsc --noEmit && vite build
npm run dev        # http://localhost:5173, proxies /api to 127.0.0.1:8000
```

Actual build output on this machine:

```
dist/assets/index-D4evZAUE.css   22.16 kB │ gzip:   4.48 kB
dist/assets/index-De3qVlW2.js   614.94 kB │ gzip: 176.28 kB
✓ built in 4.49s
(!) Some chunks are larger than 500 kB after minification.
```

That warning is **known and accepted**: Recharts and React Router land in one chunk. The
fix (route-level `React.lazy`) is a performance task, not a correctness one, and it is
listed as future work rather than pretended away.

**Kannada.** Build ಯಶಸ್ವಿ. 614 kB chunk ಎಂಬ ಎಚ್ಚರಿಕೆ ನಿಜ - Recharts ದೊಡ್ಡದು. ಇದು ವೇಗದ
ಸಮಸ್ಯೆ, ತಪ್ಪಲ್ಲ; ಮುಂದಿನ ಕೆಲಸ ಎಂದು ದಾಖಲಿಸಿದ್ದೇವೆ.

---

## 11. Common mistakes in this phase

| Mistake | What happens | Correct approach |
|---|---|---|
| Building URLs inside components | endpoint move breaks silently | always `api("/path")` |
| Setting `Content-Type` for FormData | upload fails with a boundary error | let the browser set it |
| Trusting `canWrite` for security | viewer writes via curl | the server decides; UI only hides |
| Rendering `0` for a failed summary call | a lie that looks like data | render `-` (null) |
| Using `localStorage` directly in pages | token logic spreads everywhere | `tokenStore` in `api.ts` |
| Testing with a real `fetch` | flaky, slow, passes by accident | `mockApi` throws on the unknown |
