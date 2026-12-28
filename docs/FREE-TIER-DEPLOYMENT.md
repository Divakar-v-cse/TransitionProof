# TransitionProof — free-tier deployment guide (Vercel + Render + Supabase + Cloudflare R2)

This is the **$0/month alternative** to the AWS stack in `terraform/`. The AWS Terraform
configuration and its guide sections (§12–§14 of `TRANSITIONPROOF-COMPLETE-GUIDE.md`) are
untouched; nothing here replaces or deletes them. You choose one path or the other — the two
deployments do not share state.

Status of this guide: it was prepared on **28 December 2026** against the code as committed
and verified locally (see §6). No account was created and nothing was deployed; every
account and dashboard step below is for you to do, with your approval.

---

## 1. Recommended architecture

| Layer | Service | Free plan (December 2026) | Monthly cost |
|---|---|---|---|
| Frontend (React + Vite SPA) | **Vercel Hobby** — static hosting, global CDN | Hobby plan, personal/non-commercial use | $0 |
| Backend (FastAPI + Alembic + PDF reports) | **Render** free Web Service | 512 MB RAM, shared CPU, spins down after 15 min without inbound traffic, ~1 min cold start, ephemeral disk, 750 instance-hours/month | $0 |
| Database (PostgreSQL) | **Supabase** free project | 500 MB database, shared CPU, 2 active projects max, project paused after 7 days of low activity | $0 |
| Evidence file storage | **Cloudflare R2** — S3-compatible API | 10 GB-month storage, 1M Class A + 10M Class B operations/month, zero egress | $0 |

```
Browser
  │  HTTPS  https://<app>.vercel.app
  ▼
Vercel (static dist/, SPA rewrites)  ── fetch(VITE_API_BASE) ──▶  Render  https://<svc>.onrender.com
                                                                    │  psycopg, TLS (sslmode=require)
                                                                    ▼
                                                              Supabase PostgreSQL  (pooler:5432)
                                                                    │  boto3, S3 API (HTTPS)
                                                                    ▼
                                                              Cloudflare R2 bucket  evidence/
```

Why Render + R2 and not the alternatives: the backend is a long-running FastAPI process that
writes uploaded evidence to disk in its default mode and generates PDFs in-process. A host
with an ephemeral filesystem therefore needs object storage — R2 — and the code already has
an S3-compatible backend (Phase B) with a custom endpoint URL, so **no application code
change is needed**, only environment variables. Supabase gives a real PostgreSQL, which the
test suite is already run against (444 tests, 24 of them PostgreSQL-specific).

---

## 2. What the code already supports (inspected, not assumed)

| Requirement | Where | Verified |
|---|---|---|
| PostgreSQL via `postgresql+psycopg://` | `backend/app/core/config.py` `DATABASE_URL`; `psycopg[binary]` in `requirements.txt` | 444-test suite on PostgreSQL 16.2; fresh database migrated to head `94f0ac658d5c` (15 tables), `alembic check` found no drift (28 Dec 2026) |
| S3-compatible storage with custom endpoint | `STORAGE_BACKEND=s3`, `S3_ENDPOINT_URL`, `S3_REGION`, `S3_ADDRESSING_STYLE` (auto/path/virtual), `S3_BUCKET`, `S3_PREFIX` in `config.py`; `backend/app/services/s3_storage.py` | New unit test asserts endpoint URL, region `auto` and path style reach the boto3 client; an end-to-end run against a local S3-compatible server with `endpoint_url=http://127.0.0.1:5055`, region `auto`, style `path` passed `check()`, `save()`, read-back equality, `exists()`, `delete()` |
| Credentials never in settings | docstring of `s3_storage.py`; boto3's own chain reads `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | existing design, unchanged |
| Migrations in production | `AUTO_CREATE_TABLES=false`; schema owned by `python -m alembic upgrade head` (10 revisions) | the same command the AWS image runs at start |
| Health endpoint | `GET /api/v1/health` | used by the Render health check path |
| Frontend API base | `VITE_API_BASE` (build-time), default `/api/v1` | `frontend/src/lib/api.ts` line 3 |
| SPA client-side routes on a static host | `frontend/vercel.json` (added this phase): every path rewrites to `/index.html`, build `npm run build`, output `dist` | file reviewed; Vercel itself not exercised |

Not exercised by the code: R2-specific behaviour (bucket creation is done in the Cloudflare
dashboard, SSE-KMS is not used) and Render's sleep/cold-start behaviour. Those are platform
properties described in §7, not claims about this code.

**Functions preserved:** authentication and registration (JWT, Argon2 hashes in Postgres),
projects, evidence upload/download (now stored in R2 via the S3 backend), verifications,
readiness, risks, drift, remediations, audit log and PDF/CSV/JSON reports all run in the
same FastAPI process. Nothing is disabled or replaced; the only difference is where the
database and the evidence bytes live.

---

## 3. Accounts to create (all free, all yours; sign in with GitHub where offered)

1. **Supabase** — https://supabase.com → New project.
2. **Cloudflare** — https://dash.cloudflare.com → R2 Object Storage (first-time R2 use
   needs a payment method on file for overage; the free allowance itself is not charged).
3. **Render** — https://render.com → New → Web Service (connect GitHub).
4. **Vercel** — https://vercel.com → Add New → Project (connect GitHub).

Do not paste passwords, tokens or connection strings into this chat; put them directly into
the Render/Vercel dashboards as environment variables. Never commit them.

---

## 4. Step-by-step setup

### 4.1 Supabase (database)

1. Create a project; choose the region closest to your users/Render region (for India,
   Mumbai/Singapore; Render's free regions are Oregon, Ohio, Virginia, Frankfurt, Singapore).
   Pick a strong database password — **letters and digits only**, or note that special
   characters must be percent-encoded in a URL.
2. In the project, **Connect** → **Session pooler** (Supavisor, port **5432**). Copy the URI;
   it looks like:
   ```
   postgresql://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres
   ```
3. Convert it to the SQLAlchemy URL the app expects: scheme `postgresql+psycopg://` and
   `?sslmode=require`:
   ```
   DATABASE_URL=postgresql+psycopg://postgres.<project-ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require
   ```
   Use the **session mode** pooler (5432). The transaction pooler (6543) does not support
   prepared statements, which psycopg may use; the session pooler behaves like a normal
   PostgreSQL connection for this app and its 10 Alembic revisions. The direct host
   `db.<project-ref>.supabase.co` is IPv6-only on free projects, which is why the pooler
   (IPv4) is recommended.

No tables need to be created by hand: the Render start command runs `alembic upgrade head`
on every boot. On the first boot it creates the 15 tables (10 revisions, head
`94f0ac658d5c`, the same head verified locally).

### 4.2 Cloudflare R2 (evidence storage)

1. R2 → **Create bucket**, name e.g. `transitionproof-evidence`, location automatic.
2. **Manage R2 API Tokens** → Create token → permission **Object Read & Write**, scoped to
   that bucket. Copy the **Access Key ID** and **Secret Access Key** (shown once).
3. Note the account's S3 endpoint: `https://<ACCOUNT_ID>.r2.cloudflarestorage.com`.
4. Environment values for the backend:
   ```
   STORAGE_BACKEND=s3
   S3_BUCKET=transitionproof-evidence
   S3_PREFIX=evidence
   S3_REGION=auto
   S3_ENDPOINT_URL=https://<ACCOUNT_ID>.r2.cloudflarestorage.com
   S3_ADDRESSING_STYLE=path
   S3_KMS_KEY_ID=
   AWS_ACCESS_KEY_ID=<R2 access key id>
   AWS_SECRET_ACCESS_KEY=<R2 secret access key>
   ```
   `S3_REGION=auto` is R2's required signing region. `path` addressing is the shape tested
   locally against an S3-compatible server; R2 accepts it. Leave `S3_KMS_KEY_ID` empty —
   R2 encrypts at rest by default and does not offer SSE-KMS; with the variable set the
   upload would ask R2 for `aws:kms` and fail. No public bucket access is needed: downloads
   go through the authenticated API endpoint.
5. Free allowance: 10 GB-month storage, 1M Class A operations, 10M Class B operations per
   month, free egress. A 10 MB evidence file is one Class A PUT and one Class B GET.

### 4.3 Render (backend)

1. New → Web Service → connect the `Divakar-v-cse/TransitionProof` repository, branch `main`.
2. Settings:
   - **Root Directory**: `backend`
   - **Runtime**: Python 3 (3.12)
   - **Build Command**: `pip install -r requirements.txt -r requirements-s3.txt`
   - **Start Command**: `python -m alembic upgrade head && python -m uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - **Health Check Path**: `/api/v1/health`
   - **Instance Type**: Free
3. Environment variables (Render → Environment):

   | Variable | Value | Notes |
   |---|---|---|
   | `ENVIRONMENT` | `production` | enables the startup guards |
   | `DEBUG` | `false` | |
   | `SECRET_KEY` | output of `python -c "import secrets; print(secrets.token_urlsafe(48))"` | generated by you; never committed |
   | `DATABASE_URL` | from §4.1 | `postgresql+psycopg://…pooler.supabase.com:5432/postgres?sslmode=require` |
   | `AUTO_CREATE_TABLES` | `false` | Alembic owns the schema in production |
   | `CORS_ORIGINS` | `["https://<your-app>.vercel.app"]` | exact origin, JSON array; add a custom domain if you use one |
   | `STORAGE_BACKEND` | `s3` | |
   | `S3_BUCKET` | `transitionproof-evidence` | |
   | `S3_PREFIX` | `evidence` | |
   | `S3_REGION` | `auto` | R2 signing region |
   | `S3_ENDPOINT_URL` | `https://<ACCOUNT_ID>.r2.cloudflarestorage.com` | |
   | `S3_ADDRESSING_STYLE` | `path` | |
   | `S3_KMS_KEY_ID` | *(empty)* | R2 has no SSE-KMS |
   | `AWS_ACCESS_KEY_ID` | R2 token access key | secret |
   | `AWS_SECRET_ACCESS_KEY` | R2 token secret | secret |
   | `LOG_FORMAT` | `json` | Render captures stdout |
   | `LOG_TO_FILE` | `false` | free disk is ephemeral; no files needed |

   `PORT` is injected by Render; do not set it. Anything not listed keeps its default from
   `config.py`.
4. Deploy. The first deploy builds wheels (psycopg binary, reportlab, Pillow, cryptography,
   boto3) and runs the migrations. README does not need changing: there is no Procfile; the
   start command above is the whole process model.
5. Note the service URL, `https://<service>.onrender.com`. Check it once with
   `curl -fsS https://<service>.onrender.com/api/v1/health` (the first response may take up
   to a minute if the service was asleep).

### 4.4 Vercel (frontend)

1. Add New → Project → import the repository. **Root Directory**: `frontend`. Framework
   preset: Vite (detected). Build `npm run build`, output `dist` (also written in
   `frontend/vercel.json`).
2. Environment variable (Production and Preview):
   ```
   VITE_API_BASE=https://<service>.onrender.com/api/v1
   ```
   This is baked in at build time; after changing it, redeploy. `frontend/vercel.json`
   rewrites every path to `/index.html`, so deep links such as `/projects/3` work on refresh.
3. Deploy, note `https://<your-app>.vercel.app`.
4. Return to Render → Environment and set `CORS_ORIGINS` to that exact origin (and any
   preview domains you want), e.g.
   `["https://transitionproof.vercel.app"]`. Render restarts the service on save.
   Without this the browser blocks every API call (CORS); the API itself is fine.

### 4.5 Order and smoke test

Deploy in this order so each step has what it needs: **Supabase → R2 → Render → Vercel →
update CORS → retest**. Then, in a browser on the Vercel URL:

1. Register a user, sign in. (Authentication → Postgres.)
2. Create a project. (Projects.)
3. Upload an evidence file (≤ 10 MB). Verify the object appears in the R2 bucket under
   `evidence/<project_id>/<uuid>.<ext>` (Cloudflare dashboard → R2 → bucket → Objects).
4. Download the file back through the app.
5. Run a verification, open readiness/risks, generate a PDF report and download it.
6. Restart the Render service (Manual Deploy or wait for the next sleep) and confirm the
   evidence and the report are still downloadable — proves storage is not on local disk.

Anyone can now reach the app at the Vercel URL. There is no IP allow-list on this
architecture (unlike the AWS stack); treat it as a public demo until you add one.

---

## 5. Expected monthly cost

**$0 (₹0)** while every allowance in §1 holds. Things that can cost money, all avoidable:

| Item | Cost | Note |
|---|---|---|
| Custom domain name | ~$10–15/year | the free `*.vercel.app` / `*.onrender.com` names work without one |
| Render paid instance | from ~$7/month | removes the 15-minute sleep; not needed for a demo |
| Supabase Pro | $25/month | needed only beyond 500 MB / no pausing / backups |
| R2 overage | $0.015/GB-month after 10 GB; Class A $4.50/million after 1M | a 10 MB/file allowance is ~1,000 files before storage is full |
| Vercel Pro | $20/user/month | Hobby is free for personal, non-commercial projects |

Free plans change; the figures above were taken from the providers' public pages on
28 December 2026 (Render docs "Deploy for Free", Supabase pricing/free-project-pausing,
Cloudflare R2 pricing). Re-check them when you sign up.

---

## 6. Local verification done for this guide (28 December 2026)

| Check | Result |
|---|---|
| Full backend suite on PostgreSQL (previously, unchanged code) | 444 passed, 0 skipped |
| Fresh PostgreSQL database + `alembic upgrade head` | applied 10 revisions, head `94f0ac658d5c`, 15 public tables, `alembic check`: "No new upgrade operations detected." |
| `Settings(environment="production", …)` with a Supabase-shaped pooler URL and R2-shaped storage settings | loads; `is_production=True`, `uses_s3=True`, `sslmode=require` preserved |
| New unit test in `tests/test_s3_storage.py` (`test_custom_endpoint_region_auto_and_path_style_reach_boto`) | passes; client built with the R2 endpoint, region `auto`, path style |
| S3 backend against a local S3-compatible server with custom endpoint + path style | `check()` ok; `save()` wrote `evidence/1/<uuid>.txt`; read-back equal; `exists()` true; `delete()` true; gone afterwards |
| `pytest tests/test_s3_storage.py` | 37 passed |
| `ruff check tests/test_s3_storage.py` | clean |

Not verified locally: Vercel's rewrite behaviour, Render's build/sleep, real Supabase and
R2 endpoints (no accounts were created, per the restrictions). The first deploy is their
proof; §4.5 is the acceptance test.

---

## 7. Limitations and risks of the free architecture

**Render (backend)**
- Sleeps after **15 minutes** without inbound traffic; the next request waits roughly a
  minute for the instance to start. First load of the day will feel slow; the browser fetch
  may time out once — reload.
- **512 MB RAM / 0.1 CPU**: fine for CRUD and normal PDFs; a large report or a burst of
  concurrent uploads will be slow and could hit the memory ceiling.
- **Ephemeral disk**: logs, SQLite, local storage and temp files vanish on every restart or
  deploy. This is why `STORAGE_BACKEND=s3` and Supabase are mandatory here, not optional.
- 750 free instance-hours per month across free services; one always-on service uses ~730.
- No background workers: a verification runs inside the request, as in the AWS design.

**Supabase (database)**
- **500 MB** total; 10 MB evidence files live in R2, so the database only holds rows.
- **Paused after 7 days** of low activity; unpause from the dashboard (data is kept).
- Shared CPU/connection limits; the session pooler caps concurrent connections (well above
  this app's need).
- **Backups**: free projects do not include point-in-time recovery. Take your own
  `pg_dump` before migrations and periodically:
  `pg_dump "postgresql://postgres.<ref>:<pw>@aws-0-<region>.pooler.supabase.com:5432/postgres" -Fc -f transitionproof-$(Get-Date -Format yyyyMMdd).dump`.
  Check the project's database settings for what Supabase itself retains.

**Cloudflare R2 (storage)**
- 10 GB-month and the operation allowances above; exceeding them starts billing or fails
  requests depending on your billing setup.
- No SSE-KMS (leave `S3_KMS_KEY_ID` empty); encryption at rest is R2's default.
- Bucket versioning is off by default — a deleted evidence object is gone. Turn versioning
  on in the bucket settings if you want the same protection the AWS stack has.
- The R2 API token is a long-lived credential stored in Render's environment; rotate it in
  the Cloudflare dashboard and update Render if it leaks.

**Vercel (frontend)**
- Hobby is for **personal, non-commercial** use under Vercel's terms.
- `VITE_API_BASE` is compiled into the bundle; it is public by nature (it is just a URL).
  Never put a secret in a `VITE_*` variable.
- No server-side rendering; the app is a static SPA with token in `localStorage`, exactly as
  in the AWS deployment.

**Common**
- Free tiers have fair-use and change-without-notice risk; this path has no SLA.
- Cold start + sleep makes it a poor fit for timed demos; warm it with a request a minute
  before presenting.
- The public Render URL is reachable from anywhere; the API is protected by authentication,
  but there is no IP allow-list and no login rate limiting (same as the app's known
  limitations).
- Data is in two providers (Supabase rows, R2 objects); the links between them are the
  `evidence.storage_key` values. Deleting one side without the other orphans data — there is
  no cross-provider transaction.

---

## 8. How this relates to the AWS stack

- `terraform/` (VPC, ECS Fargate, RDS, S3, Secrets Manager, KMS, ALB, Route 53, ECR, alarms),
  the seven-job `.github/workflows/ci.yml` and guide §12–§14 are **unchanged** by this guide.
- The AWS path costs roughly $110–170/month; this path costs $0 while inside the free
  limits. Neither is deployed automatically; both need your explicit action.
- You can switch back at any time: move rows with a `pg_dump`/`pg_restore` and copy objects
  from R2 to S3 with `aws s3 sync` (rclone or the S3 API). The application reads the same
  `DATABASE_URL` and `STORAGE_BACKEND` variables in both worlds.
- The `storage_key` rows written on Render are plain keys (`evidence/<project>/<uuid>.<ext>`);
  they are not tied to a provider. Only the bucket and endpoint differ.

---

## 9. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Build fails on Render at `pip install` | wrong root directory | Root Directory must be `backend` |
| Service exits with "SECRET_KEY is still the development placeholder" | `ENVIRONMENT=production` without a real key | set a 48+ character `SECRET_KEY` |
| `connection failed` on start | wrong pooler host/user or password not URL-encoded | copy the Session pooler URI again; letters-and-digits password avoids encoding |
| `password authentication failed` | using the anon/service API key instead of the database password | use the database password from project settings |
| Browser console: CORS error | Vercel origin missing from `CORS_ORIGINS` | add the exact `https://…vercel.app` origin; no trailing slash |
| 404 on refresh at `/projects/3` | static host has no SPA fallback | `frontend/vercel.json` must be present in the deployed root |
| `STORAGE_BACKEND=s3 needs boto3` | `requirements-s3.txt` not installed | build command must include `-r requirements-s3.txt` |
| Upload 500 with `InvalidAccessKeyId` / signature errors | R2 token keys wrong or endpoint wrong | regenerate the R2 token; endpoint is `https://<ACCOUNT_ID>.r2.cloudflarestorage.com`; region `auto` |
| First request takes ~1 minute | Render free service asleep | expected; retry |
| Supabase project paused | 7 days low activity | restore from the Supabase dashboard |
