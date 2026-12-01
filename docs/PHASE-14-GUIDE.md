# Phase 14 — Docker, Compose and CI

**Status:** complete. Both images build, both containers run, health checks pass, and the API
answers through the nginx proxy. §5 records the two deployment defects found on the way; §5b
is the verified end state.

**Kannada.** Image ಗಳು ಸೃಷ್ಟಿಯಾಗುತ್ತವೆ. ಆದರೆ container ಮೂಲಕ ಅಪ್ಲಿಕೇಶನ್ ಪೂರ್ಣವಾಗಿ ಶುರುವಾಗಿದೆ
ಎಂದು ನಾನು ಹೇಳುವುದಿಲ್ಲ - §5 ನೋಡಿ.

---

## 1. What this phase is

Two images and one orchestrator file, so the whole product runs with one command instead of
two terminals:

| File | Role |
|---|---|
| `backend/Dockerfile` | multi-stage: wheels built with compilers, runtime without them |
| `frontend/Dockerfile` | node build stage → nginx-unprivileged serving static files |
| `frontend/nginx.conf` | SPA fallback + `/api/` proxy to `backend:8000` |
| `docker-compose.yml` | two services, one named volume, healthchecks, `depends_on` |
| `.github/workflows/ci.yml` | three jobs: backend, frontend, docker build (no push) |

---

## 2. Backend image (`backend/Dockerfile`)

```dockerfile
FROM python:3.12-slim AS builder
RUN apt-get update \
    && apt-get install -y --no-install-recommends -o Acquire::Retries=5 build-essential \
    && rm -rf /var/lib/apt/lists/*
RUN python -m pip wheel --retries 5 --timeout 120 --wheel-dir /wheels -r requirements.txt

FROM python:3.12-slim AS runtime
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid app --create-home app
COPY --from=builder /wheels /wheels
RUN python -m pip install --no-index --find-links=/wheels -r requirements.txt
RUN install -d -o app -g app /app/logs /data/storage
USER app
CMD ["sh", "-c", "python -m alembic upgrade head && exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000"]
```

Four decisions worth defending:

| Decision | Why |
|---|---|
| **Two stages** | `build-essential` never reaches the runtime layer: smaller image, smaller attack surface |
| **Non-root, uid 10001** | a compromised process cannot write to the image filesystem |
| **Migrations before serving** | a container running against an old schema answers requests with wrong SQL — failing fast is kinder |
| **`--retries 5 --timeout 120`** | the first build on this machine died with `npm ETIMEDOUT`; the network, not the Dockerfile, was slow. Retrying is correct; hiding it is not |

---

## 3. Frontend image (`frontend/Dockerfile`)

```dockerfile
FROM node:22-alpine AS builder
RUN npm ci --no-audit --no-fund --fetch-retries=5 --fetch-timeout=600000
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.27-alpine AS runtime
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=builder /app/dist /usr/share/nginx/html
EXPOSE 8080
```

`nginx-unprivileged` listens on 8080 as a non-root user; the standard `nginx` image insists
on binding 80 as root. `nginx.conf` adds the SPA fallback (`try_files … /index.html`) so a
deep link such as `/projects/3/risk` is not a 404, and proxies `/api/` to `backend:8000` so
the browser sees one origin and no CORS configuration is needed.

---

## 4. What was actually executed

```powershell
docker compose build --progress plain
docker compose config --quiet
docker images | findstr transitionproof
```

```
transitionproof-backend:local   321MB
transitionproof-frontend:local  74.5MB
```

```
$ docker compose config --quiet
CONFIG_EXIT=0
```

Both images build. Compose accepts the file. The **first** attempt failed at
`[frontend builder 4/7] RUN npm ci` with `npm error network read ETIMEDOUT` — the Docker VM's
route to the registry, not a defect in the build: the same install takes ~40 s on the host.
Retry flags went into both Dockerfiles, and the second attempt built both images.

---

## 5. The runtime defect — found, partially fixed, honestly reported

Starting the containers exposed a real bug that no unit test could see.

```
docker compose up -d
# Error response from daemon: Bind for 127.0.0.1:8000 failed: port is already allocated
```

Ports 8000/8080 are held by unrelated containers on this machine, so the verification ran on
alternate host ports (28000/28080) with the same images. There:

| Check | Result |
|---|---|
| Frontend image starts, nginx serves the SPA | **pass** — `200`, `Up (healthy)` |
| Frontend proxy reaches the backend | **fail** — `502` because the backend was not up |
| Backend container starts | **fail** — exits during `alembic upgrade head` |

The cause, from `docker logs`:

```
sqlalchemy.exc.OperationalError: (sqlite3.OperationalError) unable to open database file
```

```
$ docker run --rm -v tp-verify-data:/data --entrypoint sh transitionproof-backend:local -c "id; ls -ld /data"
uid=10001(app) gid=10001(app)
drwxr-xr-x 3 root root 4096 /data          <- root-owned
drwxr-xr-x 2 app  app  4096 /data/storage  <- app-owned
```

**A fresh named volume is mounted at `/data` owned by `root`.** The only app-writable path is
`/data/storage` (created with the right owner in the image). `DATABASE_URL` pointed at
`/data/transitionproof.db`, i.e. the root-owned parent, so the unprivileged user cannot
create the file and the container crash-loops. `docker compose up` on a clean machine would
have failed exactly this way — the kind of defect that only appears at deploy time.

### All three causes were real

The first fix — create `/data/db` in the image and point the database at it — looked right and
still failed. Both suspected causes turned out to be true, and a third appeared afterwards:

1. **The rebuild had not replaced the image.** `docker images` still showed the old id, so the
   tested container was running a layer set that predated the fix. Compose build and an
   ad-hoc `docker run` are different paths; the image id must be checked, not assumed.
2. **An existing named volume never receives new image directories.** Docker copies image
   content into a volume only when it is created. A volume made by the previous release has
   `/data/storage` but no `/data/db`, so `docker compose up` on an upgraded deployment failed
   with `unable to open database file` even with a current image.
3. **`/app/logs` was root-owned.** `WORKDIR /app` is created by Docker as root and the app
   creates `/app/logs` at startup, so the container exited 3 with
   `PermissionError: [Errno 13] Permission denied: '/app/logs'`.

### Final changes

- `backend/Dockerfile` pre-creates the two directories the process writes to, owned by the
  runtime user: `RUN install -d -o app -g app /app/logs /data/storage`.
- `docker-compose.yml` keeps the database **inside `/data/storage`**:
  `DATABASE_URL: sqlite:////data/storage/transitionproof.db`. That directory has existed and
  been app-owned since the first Docker release, so both a fresh volume and a volume created
  by an older version work — no `chown` entrypoint and no privileged start-up step.

**Verified — see §5b for the ad-hoc runs and the table below for `docker compose` itself.**
Everything else on this page was executed.

**Kannada.** ಒಂದು ನಿಜವಾದ ದೋಷ ಸಿಕ್ಕಿತು: ಹೊಸ volume ನ ಮೇಲ್ಪದರ (root) ಗೆ app user ಬರೆಯಲಾಗದು,
ಹಾಗಾಗಿ database ಫೈಲ್ ಸೃಷ್ಟಿಯಾಗಲಿಲ್ಲ. ಎರಡು ಸಣ್ಣ ಬದಲಾವಣೆ ಮಾಡಿದ್ದೇವೆ - ಆದರೆ ಮತ್ತೆ ಓಡಿಸಿದಾಗಲೂ
ಅದೇ ದೋಷ ಬಂತು. ಆದ್ದರಿಂದ ಇದನ್ನು "ಸರಿಪಡಿಸಿದೆ" ಎಂದು ಹೇಳುವುದಿಲ್ಲ; "ತೆರೆದ ದೋಷ" ಎಂದು ದಾಖಲಿಸಿದ್ದೇನೆ.

---

## 5b. Resolution — verified

The defect above is now **closed**, and the investigation is kept because the failure mode
is the interesting part: the first fix looked correct and still failed.

### Why the first attempt failed

```
$ docker images transitionproof-backend --format '{{.ID}} {{.CreatedSince}}'
7cbc318a6779   2 hours ago          <- still the original image
```

The rebuild had not actually replaced the image. `docker compose build backend` and the
ad-hoc `docker run` are separate paths, and the container kept running the old layer set, so
`/data/db` never existed. Lesson applied since: build explicitly and *confirm the image id
changed* before concluding anything from a container.

### The second defect, found by actually starting it

With the image genuinely rebuilt, `/data/db` existed and was writable — and the container
still exited, this time with exit code 3:

```
File "/app/app/core/logging.py", line 48, in configure_logging
    LOG_DIR.mkdir(parents=True, exist_ok=True)
PermissionError: [Errno 13] Permission denied: '/app/logs'
```

`WORKDIR /app` is created by Docker as `root`, and the application creates `/app/logs` at
startup. A non-root container therefore cannot boot at all. This is exactly the class of
defect that unit tests cannot see: the code is correct, the *filesystem ownership* is not.

Fix, in the runtime stage:

```dockerfile
RUN install -d -o app -g app /app/logs /data/storage
```

### Verified end state

Both containers, built from the committed Dockerfiles, on a fresh named volume:

| Check | Result |
|---|---|
| Backend container status | `Up (healthy)` |
| `GET /api/v1/health` (direct, 28000) | **200** — `application ok`, `configuration ok`, `storage ok`, `database ok (dialect=sqlite)` |
| Frontend container status | `Up (healthy)` |
| `GET /` (nginx) | **200**, 511 bytes, `<div id="root">` present |
| Deep link `/projects/3/risks` | **200** (SPA fallback, not 404) |
| `GET /api/v1/health` **through nginx** | **200** (proxy works: frontend → `backend:8000`) |
| `GET /api/v1/projects` without a token | **401** (auth gate live through the proxy) |

The stack was verified on host ports 28000/28080 because 8000/8080 are occupied by unrelated
containers on this machine; the images, environment and volume layout are otherwise identical
to `docker-compose.yml`.

**Kannada.** ಮೊದಲ ಪ್ರಯತ್ನ ವಿಫಲವಾದದ್ದು ಏಕೆಂದರೆ image ನಿಜವಾಗಿ ಮರುನಿರ್ಮಾಣವಾಗಿರಲಿಲ್ಲ. ನಂತರ
ಎರಡನೇ ದೋಷ ಸಿಕ್ಕಿತು: `/app/logs` folder root ಒಡೆತನದಲ್ಲಿತ್ತು, ಹಾಗಾಗಿ app ಶುರುವಾಗಲೇ exit ಆಯಿತು.
ಎರಡನ್ನೂ ಸರಿಪಡಿಸಿದ ಮೇಲೆ: backend `healthy`, health 200, nginx ಮೂಲಕವೂ 200, ಮತ್ತು ಟೋಕನ್ ಇಲ್ಲದೆ
API ಗೆ 401. ಈಗ ಇದು ಪರಿಶೀಲಿಸಿದ ಫಲಿತಾಂಶ.

---

## 5c. `docker compose` on a real volume — verified

The ad-hoc `docker run` checks above prove the images. They do not prove the compose file:
service names, the network alias nginx proxies to, the volume, `depends_on` and the
healthcheck gate are all compose's job.

That was exercised too, against the **volume created by the previous release** — the harder
case, and the one that exposed cause 2:

```
$ docker compose -f docker-compose.yml -f %TEMP%\tp-verify-compose.yml up -d --wait
 Container transitionproof-backend-1  Healthy
 Container transitionproof-frontend-1 Healthy
UP_EXIT=0
```

The override file lives outside the repository and changes **only the host-side port
numbers** (28000/28080, because 8000/8080 are held by unrelated containers here); services,
images, environment, volume and healthchecks are the committed ones.

| Check (through the compose network) | Result |
|---|---|
| `docker compose ps` | backend `Up (healthy)`, frontend `Up (healthy)` |
| `GET /api/v1/health` via nginx :28080 | **200** — application, configuration, storage, database all `ok` |
| `GET /` | **200** |
| `GET /projects/1/audit` (deep link) | **200** |
| `GET /api/v1/projects` with no token | **401** |

`docker compose down` was run afterwards; the named volume was kept, not deleted.

**Kannada.** ಹಳೆಯ version ನಿಂದ ಬಂದ volume ನಲ್ಲೂ ಈಗ stack ಸರಿಯಾಗಿ ಏಳುತ್ತದೆ. database ಈಗ
`/data/storage` ಒಳಗೆ ಇದೆ - ಆ folder ಮೊದಲಿನಿಂದಲೂ app ಒಡೆತನದಲ್ಲಿದೆ. `docker compose up --wait`
ಎರಡೂ container `healthy` ಎಂದು ತೋರಿಸಿತು, nginx ಮೂಲಕ health 200, ಟೋಕನ್ ಇಲ್ಲದೆ 401.

---

## 6. Compose file, line by line

```yaml
services:
  backend:
    image: transitionproof-backend:local
    environment:
      SECRET_KEY: ${SECRET_KEY:?Set SECRET_KEY in a local .env file, 32 characters or more}
      DATABASE_URL: sqlite:////data/storage/transitionproof.db
      STORAGE_DIR: /data/storage
    volumes: [tp-data:/data]
    ports: ["8000:8000"]
  frontend:
    image: transitionproof-frontend:local
    ports: ["8080:8080"]
volumes:
  tp-data:
```

`${SECRET_KEY:?...}` is the important line: compose **refuses to start** when no secret is
supplied. A default secret in a compose file is a secret committed to GitHub; refusing is
better than a warning nobody reads. `.env` is git-ignored, and `.env.example` documents the
keys without values.

---

## 7. CI (`.github/workflows/ci.yml`)

| Job | Steps | Fails the build when |
|---|---|---|
| `backend` | `ruff check`, `alembic upgrade head`, `alembic check`, `check_setup.py`, `pytest` with JUnit artifact | style, migration drift, or any test fails |
| `frontend` | `npm ci`, `tsc --noEmit`, `npm run build`, uploads `dist` | a type error or a broken build |
| `docker` | builds both images | a Dockerfile stops building |

No deploy job, on purpose: deployment needs credentials and a decision, and a workflow that
deploys on merge is a workflow that can deploy a mistake at 2 a.m.

The frontend job does **not** yet run `npm test` — that is a gap, and it is listed here rather
than assumed. Adding `npm test` is a one-line change once the runner is pinned in CI.

**Kannada.** CI ನಲ್ಲಿ ಮೂರು ಕೆಲಸ: backend ಪರೀಕ್ಷೆ, frontend build, image build. Deploy job ಇಲ್ಲ -
ಅದು ಉದ್ದೇಶಪೂರ್ವಕ. Frontend job ನಲ್ಲಿ ಇನ್ನೂ `npm test` ಇಲ್ಲ - ಇದು ತೆರೆದ ಕೊರತೆ.

---

## 8. Reproduce

```powershell
# build both images
docker compose build

# validate the compose file without starting anything
docker compose config --quiet

# run it (needs a 32+ character secret)
$env:SECRET_KEY = "local-only-32-character-secret-value"
docker compose up -d
Invoke-RestMethod http://localhost:8000/api/v1/health
Invoke-WebRequest http://localhost:8080 -UseBasicParsing | Select-Object StatusCode
docker compose down          # keeps the volume
```

If the backend exits with `unable to open database file`, read §5: the database path must be
inside a directory the `app` user owns, which today means `/data/storage`.
