# Phases 11-15 - Implementation Guide (English + Kannada)

Consolidated guide for the work added after Phase 10. Each section: what was built, the
real files, how to verify it, and the Kannada summary.

---

## Phase 11 - React frontend

**Built from scratch.** The repository contained only `frontend/README.md`, so there was
nothing to integrate into.

```
frontend/
  package.json          React 18, TypeScript, Vite 5, Tailwind 3, Recharts, react-router 6
  vite.config.ts        dev proxy /api -> 127.0.0.1:8000, so the browser sees one origin
  tailwind.config.js    design tokens (brand/surface/ink) + card shadow
  src/lib/api.ts        ONE fetch wrapper: bearer token, JSON errors, 401 handling
  src/lib/auth.tsx      AuthProvider: login, register, logout, /auth/me, role helpers
  src/lib/format.ts     badge colours, date/byte formatting, score tones
  src/components/       ui.tsx (Card, Stat, Badge, Table, Pagination, Modal, Toast), Layout, ProjectNav
  src/pages/            Login, Register, Dashboard, Projects, ProjectForm, ProjectDetail,
                        Evidence, Verifications, Configurations, Drifts, Risks, Remediation,
                        Readiness, Audit, Reports, Profile, Users, NotFound
```

**Why one api.ts.** Every page calls `api<T>()` and never builds a URL. When the backend
moves, one file changes and the compiler finds the rest.

**401 handling.** The wrapper clears the token and dispatches `tp:unauthorized`; the auth
provider listens and drops the user, so every protected route redirects to /login without
each page writing its own expiry logic.

**Dashboard is real.** Counts come from `GET /projects` plus the per-project summary
endpoints. Detail is loaded for the 8 most recent projects and the UI says so. A failed
call renders `-`, never a confident `0`.

**Roles.** `canWrite` hides forms for viewers, but the backend decides. Every write call
still passes through the FastAPI dependency chain.

**Verify:**
```powershell
cd frontend
npm ci
npm run build      # tsc --noEmit && vite build -> 653 modules, dist/
npm run dev        # http://localhost:5173
```

**Kannada.** `api.ts` ಒಂದೇ ಕಡೆ ಎಲ್ಲಾ HTTP ಕರೆ. 401 ಬಂದರೆ token ಅಳಿಸಿ login ಗೆ ಕಳುಹಿಸುತ್ತದೆ.
Dashboard ನಲ್ಲಿ ಕಾಣುವ ಪ್ರತಿ ಸಂಖ್ಯೆಯೂ backend ನಿಂದ ಬರುತ್ತದೆ - ಯಾವುದೂ ಗಟ್ಟಿಯಾಗಿ ಬರೆದಿಲ್ಲ.

---

## Phase 12 - Audit history and reports

**Tables:** `audit_logs` (append-only, no PUT/DELETE) and `reports` (bytes stored with a
SHA-256, so a download can never drift from its row).

**Recording is best-effort by design.** `audit.record()` swallows its own failures and
logs them: the upload already succeeded, and rolling it back to punish bookkeeping would
be worse than a missing row.

**Nothing secret reaches the log.** `_scrub()` drops any key containing password, token,
secret, api_key or content before the row is written.

**Reports** read the project once and render three formats from the same snapshot:
- JSON - the raw snapshot
- CSV - `section,key,value` rows for spreadsheets
- PDF - reportlab, imported lazily so the API starts without it

**Endpoints:** `GET /projects/{id}/audit-logs`, `GET /projects/{id}/reports`,
`POST /projects/{id}/reports/generate`, `GET /reports/{id}`, `GET /reports/{id}/download`.

**Coverage honesty:** audit rows are written for `verification.executed`,
`evidence.deleted`, `report.generated` and `report.downloaded`. Login, project updates,
evidence upload, drift detection, risk assessment and readiness assessment are **not yet
audited** - see the coverage gap in the final report. Nothing here claims otherwise.

**Kannada.** ಆಡಿಟ್ ದಾಖಲೆ ಬದಲಾಯಿಸಲಾಗದು. ಗುಪ್ತ ಮಾಹಿತಿ ಎಂದಿಗೂ ದಾಖಲಾಗುವುದಿಲ್ಲ. Report ಒಮ್ಮೆ
ಸೃಷ್ಟಿಸಿದ ಮೇಲೆ ಬದಲಾಗದು - ಹೊಸ report ಬೇಕಾದರೆ ಹೊಸ ಸಾಲು.

---

## Phase 13 - Testing and security

**Executed:** `pytest -q` (full suite), `ruff check .`, `alembic upgrade head`,
`alembic check`, `npm run build`. Exact numbers are in the final report; they are copied
from the commands, not estimated.

**Security review findings that were fixed in code, in earlier phases:**
| Risk | Where it was closed |
|---|---|
| Path traversal in uploads | filename split on the last separator, printable-only, extension allow-list |
| Stored XSS via uploaded HTML/SVG | blocked extensions, archives inspected member by member |
| Zip bomb | declared uncompressed total capped at 200 MB |
| MIME spoofing | magic-byte check, not the client's content-type |
| IDOR | every id authorised against the project it belongs to; invisible -> 404 |
| Header injection | filename quotes stripped, RFC 5987 `filename*` added |
| Secrets in logs | audit scrub list; JWT never logged |

**Not claimed:** this is not a penetration test and the application is not certified
secure. `pip-audit`/`npm audit` were not run to completion in this environment.

**Kannada.** ಈ ಪರೀಕ್ಷೆಗಳು ಭದ್ರತೆಯನ್ನು ಸಾಬೀತು ಮಾಡುವುದಿಲ್ಲ. ಕಂಡುಬಂದ ಸಮಸ್ಯೆಗಳನ್ನು ಸರಿಪಡಿಸಿದ್ದೇವೆ,
ಉಳಿದ ಅಪಾಯಗಳನ್ನು ಬರೆದಿದ್ದೇವೆ.

---

## Phase 14 - Docker and CI

`backend/Dockerfile` - multi-stage: wheels built in a builder stage, runtime has no
compiler, runs as uid 10001, health check hits `/api/v1/health`, and the container runs
`alembic upgrade head` before serving (a container against an old schema is worse than one
that fails fast).

`frontend/Dockerfile` - node build stage, then `nginx-unprivileged` on port 8080 (no root).

`frontend/nginx.conf` - SPA fallback, `/api/` proxy to `backend:8000`, nosniff, DENY
framing, referrer policy.

`docker-compose.yml` - `SECRET_KEY: ${SECRET_KEY:?...}` means the stack refuses to start
without a real secret. SQLite on the `tp-data` volume, health check + `depends_on:
service_healthy` so the frontend waits for a working API.

`.github/workflows/ci.yml` - three jobs: backend (ruff, migrations, `alembic check`,
`check_setup.py`, pytest with JUnit artifact), frontend (`npm ci`, `tsc --noEmit`, build
with `dist` artifact), docker (builds both images, no push). No deploy job: deployment is
deliberately manual.

**Verify:**
```powershell
docker compose build
docker compose up -d
Invoke-RestMethod http://localhost:8000/api/v1/health
Invoke-WebRequest http://localhost:8080 -UseBasicParsing | Select-Object StatusCode
docker compose down          # keeps the volume
```

**Kannada.** Image ಒಳಗೆ secret ಇಲ್ಲ. Container root ಆಗಿ ಓಡುವುದಿಲ್ಲ. CI ನಲ್ಲಿ test fail ಆದರೆ
build fail ಆಗುತ್ತದೆ. Deploy ಮಾತ್ರ ಕೈಯಿಂದ.

---

## Phase 15 - Terraform and AWS preparation

```
terraform/
  versions.tf providers.tf variables.tf main.tf outputs.tf
  modules/networking security storage database compute monitoring
```

**Architecture:** VPC with 2 public + 2 private subnets across 2 AZs, one NAT gateway
(documented cost trade-off), ALB in public subnets, ECS Fargate tasks in private subnets,
RDS PostgreSQL in private subnets with `publicly_accessible = false`, S3 evidence bucket
with KMS, versioning, full public-access block, Secrets Manager for DB credentials,
CloudWatch log group + three alarms.

**Security decisions:**
- ALB accepts 443 only from `allowed_ingress_cidrs`, and the variable **rejects**
  `0.0.0.0/0`.
- RDS accepts 5432 only from the task security group, never a CIDR.
- Task IAM role can touch one bucket, one secret and one KMS key. Nothing else.
- `random_password` generates the DB password; it is never a variable, never in tfvars.
- State files and `*.tfvars` are git-ignored; remote state is prepared but commented out.

**Verified locally:**
```powershell
cd terraform
terraform fmt -check -recursive     # clean
terraform init -backend=false
terraform validate                  # Success! The configuration is valid.
```
**Never run:** `terraform apply` / `destroy`. No AWS account was touched.

**Estimated cost categories (not figures):** NAT gateway is the largest fixed hourly item
for an idle stack; Fargate is per vCPU-second and per GB-second; RDS bills hourly plus
storage and backups; ALB bills hourly plus LCU; S3 and CloudWatch are usage-based. Confirm
current prices in the AWS calculator before applying anything.

**Kannada.** ಇಲ್ಲಿ ಯಾವುದೇ AWS resource ಸೃಷ್ಟಿಸಿಲ್ಲ. `terraform validate` ಮಾತ್ರ ಓಡಿಸಿದ್ದೇವೆ.
Sensitive file ಗಳನ್ನು git ಗೆ ಸೇರಿಸಿಲ್ಲ.
