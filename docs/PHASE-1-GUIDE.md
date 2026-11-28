# Phase 1 - Architecture and Environment Setup
### A complete beginner walkthrough for TransitionProof

> Read this once end to end before you type anything. Then follow section 6
> (commands) with the document open beside your terminal.

---

## 0. What you will have when Phase 1 is finished

| # | Deliverable | Where |
|---|-------------|-------|
| 1 | Backend package with documented layers | `backend/app/` |
| 2 | Central, typed configuration from environment variables | `backend/app/core/config.py` |
| 3 | Console + rotating-file logging | `backend/app/core/logging.py` |
| 4 | Dependency manifest (runtime + dev) | `backend/requirements*.txt` |
| 5 | `.env.example` committed, `.env` ignored | project root |
| 6 | One-command environment verification | `backend/check_setup.py` |
| 7 | Setup + check scripts for Windows | `scripts/*.ps1` |
| 8 | Architecture, roadmap, decision log, README | `docs/`, `README.md` |

You will **not** have an API or a UI yet. That is correct: Phase 2 creates the
FastAPI application, Phase 11 creates React. Phase 1 makes sure that when those
arrive, they arrive into a structure that already works.

---

## 1. What are we building, and why does this module exist?

### 1.1 The product in one paragraph

TransitionProof is a web platform for engineering teams that are moving
applications from on-premises servers to AWS. After the migration, nobody can
say with confidence "this is production-ready" - because the proof is scattered
across screenshots, log files, Terraform output and someone's memory. The
platform collects that evidence, runs automated checks over it, detects
configuration drift and risks, and produces a readiness score with an audit-ready
report.

### 1.2 What Phase 1 specifically delivers

Phase 1 is **not** a feature. It is the foundation that every later phase sits on:

1. A folder structure where each folder has exactly one responsibility.
2. A single source of truth for configuration, so no secret is ever hardcoded.
3. Logging that works from day one, so debugging is possible from day one.
4. A repeatable setup, so the project runs on any Windows machine - yours, a
   reviewer's, or a CI runner.
5. Documentation that explains *why*, which is what interviews actually test.

### 1.3 The problem it solves

| Beginner problem | How Phase 1 solves it |
|------------------|----------------------|
| "It works on my laptop but not on my friend's" | Dependencies are declared in `requirements.txt`; versions are ranges, not guesses |
| "I pasted my database password into the code" | Config comes from `.env`, which Git ignores; `.env.example` documents the keys |
| "I can't find where anything lives" | One folder per responsibility, documented in `ARCHITECTURE.md` |
| "The app crashes with no message" | Logging is configured before any feature exists |
| "I don't know if my setup is correct" | `python check_setup.py` prints PASS/FAIL for every requirement |
| "I can't explain my own project" | Every file starts with a docstring saying why it exists |

**Kannada (ಕನ್ನಡ):** Phase 1 ಎಂದರೆ ಮನೆ ಕಟ್ಟುವ ಮೊದಲು ಅಡಿಪಾಯ ಹಾಕುವುದು.
ಅಡಿಪಾಯ ಸರಿಯಾಗಿದ್ದರೆ ಮೇಲಿನ ಕಟ್ಟಡ (API, UI, verification engine) ಸುರಕ್ಷಿತವಾಗಿರುತ್ತದೆ.
ಇಲ್ಲಿ ನಾವು ಫೋಲ್ಡರ್ ರಚನೆ, configuration, logging ಮತ್ತು setup ಪರಿಶೀಲನೆ ಮಾಡುತ್ತಿದ್ದೇವೆ.

---

## 2. Concepts you must understand before the code

Five ideas. If you can explain these five in your own words, Phase 1 is
interview-ready.

### 2.1 Virtual environment (`venv`)

A virtual environment is a private folder that holds the Python packages for
**one** project. Without it, every project on your machine shares one global
package list, and upgrading a library for project A silently breaks project B.

```
backend/.venv/
    Scripts/python.exe     <- this project's interpreter
    Lib/site-packages/     <- this project's packages only
```

When the environment is *activated*, the word `(.venv)` appears in your prompt,
and `python` means `backend\.venv\Scripts\python.exe`.

**Kannada:** ಪ್ರತಿ ಪ್ರಾಜೆಕ್ಟ್‌ಗೆ ಪ್ರತ್ಯೇಕ ಪೆಟ್ಟಿಗೆ (venv). ಒಂದು ಪ್ರಾಜೆಕ್ಟ್‌ನ
ಪ್ಯಾಕೇಜ್‌ಗಳು ಇನ್ನೊಂದಕ್ಕೆ ಮಿಶ್ರವಾಗುವುದಿಲ್ಲ.

### 2.2 Environment variables

A value that lives in the *operating system*, not in the code. The code asks for
`DATABASE_URL`; the environment decides whether the answer is SQLite or
PostgreSQL. Same code, different behaviour per environment - which is exactly how
Docker, CI and AWS work.

Three levels of configuration we use:

| Level | File | Committed? | Purpose |
|-------|------|-----------|---------|
| Template | `.env.example` | Yes | Documents every key with a safe placeholder |
| Local values | `.env` | **No** | Your real local values and secrets |
| Real environment | OS / Docker / CI | - | Overrides everything; used in deployment |

### 2.3 Layered architecture

Each layer may only talk to the layer beneath it:

```
router (HTTP)  ->  service (business rules)  ->  engine (pure logic)  ->  model (database)
```

Why it matters: an interviewer will ask "how do you test this without a server?"
The answer is "the engine is a pure function, so I call it with a fake evidence
bundle". That answer only exists if the layers are separated.

**Kannada:** ಪ್ರತಿ ಪದರಕ್ಕೆ ಒಂದೇ ಕೆಲಸ. Router ಕೇವಲ HTTP ನೋಡುತ್ತದೆ, service
ವ್ಯಾಪಾರದ ನಿಯಮಗಳನ್ನು ನೋಡುತ್ತದೆ, engine ಕೇವಲ ಲೆಕ್ಕ ಮಾಡುತ್ತದೆ. ಹೀಗೆ ಮಾಡಿದರೆ
ಪರೀಕ್ಷಿಸುವುದು (testing) ಸುಲಭ.

### 2.4 Fail fast on configuration

If `MAX_UPLOAD_SIZE_MB=abc` is in `.env`, the app should refuse to start with a
clear message - not crash three hours later while a user uploads a file. Pydantic
does this for us because each setting declares a type.

### 2.5 Twelve-factor thinking (interview vocabulary)

Our design already follows the relevant factors, and you should be able to name
them:

- **III. Config** - in the environment, not the code.
- **XI. Logs** - treated as an event stream, written to stdout *and* a file.
- **V. Build, release, run** - separated by Docker in Phase 14.

---

## 3. The folder architecture and why each folder exists

```
transitionproof/
|-- .env.example              configuration template (committed)
|-- .gitignore                what must never reach GitHub
|-- README.md                 how to run it in 60 seconds
|-- backend/
|   |-- app/
|   |   |-- api/v1/           HTTP endpoints, versioned
|   |   |-- core/             config, logging, (later) security
|   |   |-- db/               engine + session
|   |   |-- models/           database tables
|   |   |-- schemas/          request/response contracts
|   |   |-- services/         business logic
|   |   |-- verification/     the engine: checks, drift, risks, readiness
|   |   |-- reports/          PDF and CSV builders
|   |   `-- storage/          evidence files, safely
|   |-- tests/                pytest suite
|   |-- check_setup.py        environment self-check (Phase 1)
|   |-- requirements.txt      runtime dependencies
|   `-- requirements-dev.txt  runtime + test/lint
|-- frontend/                 React (Phase 11)
|-- infra/terraform/          AWS as code (Phase 15)
|-- scripts/                  Windows setup + check scripts
`-- docs/                     architecture, roadmap, decisions, this guide
```

### Why folders are created now but empty

An empty folder with a documented purpose is a *design decision*. It says "the
verification engine will not live inside a router". Creating the boundary early
prevents the classic beginner failure: everything ends up in `main.py` and cannot
be tested or explained.

Each package contains an `__init__.py` with a docstring stating its
responsibility. `__init__.py` is what makes a folder importable as a Python
package.

---

## 4. File-by-file: what each file does

| File | What it does | Why it exists |
|------|--------------|---------------|
| `.gitignore` | Tells Git which files to ignore | Secrets, `node_modules`, databases and logs must never be committed |
| `.env.example` | Documents every setting with placeholders | A new developer knows what to fill in without reading code |
| `README.md` | Quick start + architecture summary | First file a reviewer or interviewer opens |
| `backend/requirements.txt` | Runtime dependencies | Reproducible install |
| `backend/requirements-dev.txt` | Adds pytest, httpx, ruff | Production images stay small |
| `backend/pytest.ini` | Test discovery settings | `pytest` finds `tests/` from the backend folder |
| `backend/app/__init__.py` | Package marker + layer overview | Tells a reader the architecture without opening docs |
| `backend/app/core/config.py` | Typed settings from env vars | Single source of truth; fails fast on bad values |
| `backend/app/core/logging.py` | Console + rotating file logging | Structured, level-filtered, CloudWatch-ready logs |
| `backend/check_setup.py` | Prints PASS/FAIL for the environment | Proves Phase 1 works before Phase 2 starts |
| `scripts/check-env.ps1` | Checks python/pip/node/npm/git/docker | Catches a missing tool immediately |
| `scripts/setup-backend.ps1` | venv + install + `.env` + self-check | One command instead of ten |
| `docs/ARCHITECTURE.md` | Components, data model, engine design, security | The "why" document; source for interview answers |
| `docs/DECISIONS.md` | ADR log | Shows engineering judgement, not just code |
| `docs/ROADMAP.md` | 15 phases + exit criteria | Proves the project is planned, not improvised |
| `docs/PHASE-1-GUIDE.md` | This file | Teaching material + exercises |

---

## 5. Line-by-line explanation of the three real code files

### 5.1 `backend/app/core/config.py`

```python
from __future__ import annotations
```
Allows modern type hints (`str | None`) to work on older Python versions without
runtime cost. Harmless, but standard in production code.

```python
from functools import lru_cache
from pathlib import Path
```
`lru_cache` = "remember the result of this function". `Path` = the modern,
cross-platform way to handle file paths (`\` on Windows, `/` on Linux).

```python
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
```
`BaseSettings` is a Pydantic model whose values are filled from environment
variables. `Field` lets us define a default factory (used for the list).

```python
BACKEND_DIR: Path = Path(__file__).resolve().parents[2]
PROJECT_ROOT: Path = BACKEND_DIR.parent
```
`__file__` is this file. `.resolve()` turns it into an absolute path.
`parents[0]` = `core/`, `[1]` = `app/`, `[2]` = `backend/`. Two lines give us the
project root no matter which folder the app is started from - this is what stops
"I ran it from the wrong directory" bugs.

```python
class Settings(BaseSettings):
    model_config = SettingsConfigDict(...)
```
Every attribute below becomes an environment variable automatically:
`database_url` corresponds to `DATABASE_URL` (case-insensitive by default).
`extra="ignore"` means unrelated variables in the environment do not crash the
app.

```python
    cors_origins: list[str] = Field(default_factory=lambda: [...])
```
A mutable default (a list) must use `default_factory`, otherwise every instance
would share the same list object. Classic Python interview question.

```python
    database_url: str = "sqlite:///./transitionproof.db"
```
The whole database technology is decided by one string. Moving to PostgreSQL is
`postgresql+psycopg://user:pass@host:5432/dbname` - no model changes, because
Phase 3 will write dialect-neutral SQLAlchemy models.

```python
    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")
```
A computed value, not a stored setting. Some code will need to branch on this
(for example: enable `check_same_thread` only for SQLite).

```python
    @property
    def absolute_storage_dir(self) -> Path:
        path = self.storage_dir
        return path if path.is_absolute() else (BACKEND_DIR / path).resolve()
```
Relative paths depend on the current working directory. Resolving against
`BACKEND_DIR` makes the storage location stable whether you run from `backend/`,
the project root, or Docker.

```python
    def ensure_directories(self) -> None:
        self.absolute_storage_dir.mkdir(parents=True, exist_ok=True)
```
`parents=True` creates missing parents; `exist_ok=True` makes it safe to call
repeatedly (idempotent). Never create the folder at import time - create it
during startup, because importing a module should not have side effects.

```python
@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
```
One instance per process, created on first use. Re-parsing `.env` on every
request would be wasted work. Tests can call
`get_settings.cache_clear()` to reload settings after changing the environment.

```python
settings = get_settings()
```
A module-level handle so other modules can `from app.core.config import settings`.

**Kannada:** ಈ ಫೈಲ್ ಇಡೀ ಪ್ರಾಜೆಕ್ಟ್‌ನ "ಸೆಟ್ಟಿಂಗ್‌ಗಳ ಪೆಟ್ಟಿಗೆ". ಇಲ್ಲಿ ಯಾವುದೇ
ಗುಪ್ತಪದ (password) ಬರೆಯಬಾರದು - ಬರೀ `.env` ನಿಂದ ಓದಿಕೊಳ್ಳಬೇಕು.

### 5.2 `backend/app/core/logging.py`

```python
_LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
```
Time | level (padded to 8 chars so columns line up) | module | message. Fixed
format = greppable logs = fast debugging.

```python
    for handler in list(root.handlers):
        root.removeHandler(handler)
```
If the app reloads (uvicorn `--reload`), `configure_logging()` may run twice.
Clearing first prevents every log line appearing twice - a very common beginner
bug.

```python
    file_handler = logging.handlers.RotatingFileHandler(
        LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8")
```
5 MB per file, 5 backups, so disk usage is bounded at ~25 MB. `encoding="utf-8"`
matters on Windows, where the default is not UTF-8.

```python
    if not settings.debug:
        for name in _NOISY_LOGGERS:
            logging.getLogger(name).setLevel(logging.WARNING)
```
In production we keep application warnings and errors but stop logging every HTTP
request and every SQL statement. This is exactly the kind of detail an interviewer
probes with "would this be usable in production?".

### 5.3 `backend/check_setup.py`

```python
sys.path.insert(0, str(Path(__file__).resolve().parent))
```
Running `python check_setup.py` puts `backend/` first on the import path, so
`import app...` works without installing the project.

```python
REQUIRED_PACKAGES = (("fastapi", "fastapi"), ("PyJWT", "jwt"), ...)
```
Tuple of (pip name, import name). They differ for several packages - `PyJWT`
imports as `jwt`, `python-multipart` as `multipart`. Knowing that difference
saves an hour of confusion.

```python
def _mask(value: str, keep: int = 4) -> str:
    return value[:keep] + "*" * (len(value) - keep)
```
Never print a secret in full, even in a local check. Masking is a habit, not a
formality.

```python
        probe = target / ".write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
```
Reading `settings` proves nothing about permissions. Actually writing a file and
deleting it proves the storage folder is usable.

```python
    blocking = [ok for ok, label in results
                if not ok and ("MISSING" in label or "NOT writable" in label ...)]
```
A missing `.env` is a warning (defaults still work locally); a missing package or
an unwritable storage folder is blocking. Distinguishing those two keeps the check
honest instead of alarmist.

---

## 6. Exact Windows PowerShell commands (step by step)

Open **Windows Terminal** or **PowerShell**. Each block is copy-pasteable.

### Step 1 - go to the project

```powershell
cd "C:\Users\divakar v\AccioWork\2026-11-28-11-45-36-186-eb7dc846\transitionproof"
```

If the path contains spaces, the quotes are mandatory. To avoid retyping it:

```powershell
$env:TP = "C:\Users\divakar v\AccioWork\2026-11-28-11-45-36-186-eb7dc846\transitionproof"
cd $env:TP
```

### Step 2 - verify the toolchain

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\check-env.ps1
```

`-ExecutionPolicy Bypass` allows this one script to run without permanently
changing your machine's security policy. Never use that flag on a script you have
not read.

### Step 3 - one-command backend setup

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup-backend.ps1
```

This creates `backend\.venv`, installs dependencies, creates `.env` with a random
`SECRET_KEY`, and runs the self-check.

### Step 4 - activate the environment (for interactive work)

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
```

Your prompt becomes `(.venv) PS C:\...\backend>`. To leave: `deactivate`.

### Step 5 - run the self-check yourself

```powershell
python check_setup.py
```

### Step 6 - inspect what you built

```powershell
Get-ChildItem -Recurse -Depth 2 -Directory | Select-Object FullName
Get-Content .env | Select-Object -First 5
git init
git status
```

`git status` must **not** list `.env` or `.venv`. If it does, stop and check
`.gitignore` - that is the most important safety check in Phase 1.

### Step 7 - first commit

```powershell
cd ..
git init
git add .
git commit -m "Phase 1: project architecture and environment setup"
git log --oneline
```

---

## 7. Expected output

`check-env.ps1`:

```
TransitionProof - toolchain check
============================================================
[PASS] Python   3.12.2
[PASS] pip      pip 24.x ...
[PASS] Node     v22.23.2
[PASS] npm      10.9.8
[PASS] git      git version 2.44.0.windows.1
[WARN] Docker   not installed (optional until Phase 14)
============================================================
All required tools are installed.
```

If Docker Desktop is installed, that line reads `[PASS] Docker ...` instead - both
are fine, because containers are only needed from Phase 14.

`python check_setup.py`:

```
TransitionProof - Phase 1 environment check
====================================================================
Backend folder : C:\...\transitionproof\backend
Project root   : C:\...\transitionproof
--------------------------------------------------------------------
[PASS] Python 3.12.2 (AMD64)
[PASS] fastapi 0.115.x
[PASS] uvicorn 0.30.x
[PASS] SQLAlchemy 2.0.x
[PASS] pydantic 2.x
[PASS] pydantic-settings 2.x
[PASS] python-multipart 0.0.x
[PASS] passlib 1.7.4
[PASS] PyJWT 2.x
[PASS] .env file found
[PASS] APP_NAME=TransitionProof
[PASS] ENVIRONMENT=development DEBUG=True
[PASS] DATABASE_URL=sqlite:///./transitionproof.db
[PASS] Database driver: SQLite (local development)
[PASS] SECRET_KEY set to Ab3d********
[PASS] SECRET_KEY is a real random value
[PASS] MAX_UPLOAD_SIZE_MB=10 (10485760 bytes)
[PASS] Storage directory writable: C:\...\backend\storage
--------------------------------------------------------------------
No blocking problems. 0 warning(s). Environment is ready for Phase 2.
```

Your version numbers will differ slightly - that is fine. What matters is that no
line says `FAIL`.

**Verify the config really comes from `.env`:** edit `LOG_LEVEL=DEBUG` in `.env`,
run `python -c "from app.core.config import settings; print(settings.log_level)"`,
and you will see `DEBUG`. Change it back.

---

## 8. Common errors and their solutions

| Error message | Real cause | Fix |
|---------------|-----------|-----|
| `python : The term 'python' is not recognized` | Python not on PATH | Reinstall Python with "Add python.exe to PATH", then open a **new** terminal |
| `Activate.ps1 cannot be loaded because running scripts is disabled` | PowerShell execution policy | `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` (this session only) |
| `ModuleNotFoundError: No module named 'app'` | Ran from the wrong folder | `cd backend` first, or run `python check_setup.py` exactly as documented |
| `ModuleNotFoundError: No module named 'fastapi'` | venv not activated, or deps not installed | `.\.venv\Scripts\Activate.ps1` then `pip install -r requirements-dev.txt` |
| `pip` installs to the global Python | venv not active | Confirm `(.venv)` in the prompt; otherwise use `.\.venv\Scripts\python.exe -m pip install ...` |
| `[FAIL] .env file MISSING` | Template not copied | `Copy-Item .env.example .env` |
| `pydantic_settings.exceptions.SettingsError: error parsing value for field "cors_origins"` | List values in `.env` must be JSON | Write `CORS_ORIGINS=["http://localhost:5173"]` - with quotes and brackets |
| `[FAIL] Storage directory NOT writable` | Antivirus/OneDrive lock, or permissions | Move the project out of a synced folder, or fix folder permissions |
| `UnicodeDecodeError` when reading a log | File is not UTF-8 | We always pass `encoding="utf-8"`; if it happens, convert the file |
| `git status` shows `.env` | `.gitignore` edited or file already tracked | `git rm --cached .env` then confirm `.gitignore` contains `.env` |
| `Port 8000 already in use` (Phase 2) | Another server running | `Get-NetTCPConnection -LocalPort 8000` then stop that PID |
| `ImportError: cannot import name 'SettingsConfigDict'` | Old pydantic-settings | `pip install -U "pydantic-settings>=2.3"` |

**Kannada:** ದೋಷ (error) ಬಂದಾಗ ಪ್ಯಾನಿಕ್ ಆಗಬೇಡಿ. ಮೊದಲು ಓದಿ - "module not found"
ಎಂದರೆ import ಸಮಸ್ಯೆ, "not recognized" ಎಂದರೆ PATH ಸಮಸ್ಯೆ. ಹೆಸರೇ ಸೂಚನೆ ಕೊಡುತ್ತದೆ.

---

## 9. Practical exercises (do these before Phase 2)

1. **Add a setting.** Add `evidence_retention_days: int = 365` to `Settings`, add
   `EVIDENCE_RETENTION_DAYS=365` to `.env.example`, and print it in
   `check_setup.py`. Then set it to `abc` in `.env` and read the error - this is
   "fail fast" in action.
2. **Break the path resolution.** Delete the `absolute_storage_dir` property and
   use `self.storage_dir.mkdir()` instead. Run the script from the project root
   and from `backend/`, and observe the two different folders created. Restore
   the property and explain the difference in one sentence.
3. **Prove logging works.** Add three `logger.info/warning/error` calls to
   `check_setup.py` after `configure_logging()`, run it, then open
   `backend\logs\transitionproof.log` and confirm the lines are there in the same
   format as the console.
4. **Secret hygiene drill.** Run `git init`, `git add .`, `git status`, and prove
   `.env` is absent. Then run
   `git log --all --full-history -- .env` after a commit - it must return nothing.
5. **Explain it out loud.** In 90 seconds, explain to an imaginary interviewer:
   why `NOT_VERIFIED` is excluded from the readiness denominator. (Answer is in
   `DECISIONS.md` ADR-002 - but say it in your own words.)
6. **Read one bad pattern.** Search any tutorial project for
   `SECRET_KEY = "supersecret"` inside a `.py` file. Write down two concrete
   consequences of committing that.

---

## 10. Interview questions and answers

**Q1. Walk me through your project structure and why it is layered.**
Routers handle HTTP only, services hold business rules, engines hold pure logic,
models define tables. Dependencies point inward, so the verification engine can be
unit-tested with a fake evidence bundle and no web server or database. It also
means changing the ORM or the framework does not ripple through business rules.

**Q2. How does configuration work, and how do you keep secrets out of Git?**
All settings are declared once in a Pydantic `Settings` class, typed, with safe
defaults, and read from environment variables (`.env` locally, OS env in Docker
and CI). Only `.env.example` is committed; `.env` is git-ignored. I also mask
secrets when printing them and never log tokens.

**Q3. Why Pydantic Settings rather than `os.getenv` everywhere?**
Three reasons: types (a bad integer fails at startup, not at 3 a.m.), one
discoverable place listing every setting, and testability - I can construct a
`Settings` object with overrides instead of mutating global state.

**Q4. Why SQLite now and PostgreSQL later? What has to change?**
SQLite gives zero-install onboarding and an instant test database. Because the
models are dialect-neutral and the URL is one config value, production needs only
`DATABASE_URL` plus running migrations. What I must avoid is SQLite-only SQL and
relying on its loose typing - that is a design constraint I accept deliberately.

**Q5. Your readiness score excludes `NOT_VERIFIED`. Isn't that hiding problems?**
It is the opposite. Counting missing evidence as failure lets a team *improve* its
score by deleting evidence it cannot pass. Excluding it from the denominator while
displaying the unverified count separately - and listing every gap with
remediation in the report - keeps both signals honest. And the score never
overrides the critical-failure gate.

**Q6. What stops someone uploading a malicious file?**
Files are stored under generated UUID names outside any served directory; only the
original name is kept as metadata; extension, declared MIME, magic bytes and size
are validated; and the file is never executed, imported, `eval`'d or passed to a
shell - only parsed as data. Path segments like `..` are rejected.

**Q7. How is logging production-ready?**
One consistent format, level-filtered, console plus rotating file (5 MB x 5), noisy
third-party loggers silenced outside debug, and structured lines that CloudWatch
can ingest without parsing rules.

**Q8. How would this scale beyond one instance?**
The API is stateless with JWT, so any instance can serve any request and no sticky
sessions are needed. Uploads move from local disk to S3. The database moves to RDS
PostgreSQL. Verification runs are append-only rows, so they scale horizontally
without coordination.

**Q9. What is the single most important rule in this product?**
Missing evidence is never a PASS. It becomes `NOT_VERIFIED`, it counts against
nothing in the score, and it is always visible - because a readiness report that
turns silence into success is worse than no report.

**Q10. What would you do differently if this had to serve 10,000 projects?**
Move evidence to S3 with presigned uploads, queue verification runs (SQS + worker)
so an upload does not block a request, cache readiness snapshots, and add a
read-replica for dashboards. I would keep the engine pure so it can run in a worker
unchanged.

---

## 11. Short mock interview (5 minutes)

**Interviewer:** You have five minutes. What is TransitionProof?

**You:** It is a verification platform for cloud migrations. Teams upload the
evidence produced during a migration - configs, logs, health check output, backup
reports - and the platform runs automated checks to answer one question: is this
infrastructure ready for production, and what evidence proves it? It produces a
readiness score, a risk register, and an audit-ready report.

**Interviewer:** What is the hardest correctness problem in it?

**You:** Not letting absence look like success. If evidence is missing, the check
is `NOT_VERIFIED`, never `PASS`. And because a percentage can hide a disaster, a
single failed critical check blocks production readiness even at 96%.

**Interviewer:** How do you keep the score honest?

**You:** `NOT_VERIFIED` is excluded from the denominator - otherwise a team could
raise its score by deleting evidence it cannot pass. The unverified count is always
displayed beside the percentage, and every gap appears in the report with a
remediation step.

**Interviewer:** How is the code organised?

**You:** Four layers pointing inward: routers, services, engines, models. The
verification engine is pure functions over an evidence bundle, so it is tested
without a server or a database. That is also why I can reuse it in a worker later.

**Interviewer:** You are a beginner. How do you know it works?

**You:** One command, `python check_setup.py`, asserts the toolchain, dependencies,
typed configuration, and that the storage directory is actually writable - it
writes and deletes a probe file rather than assuming. And from Phase 3 onward every
one of those assertions has a pytest equivalent.

**Interviewer:** What is not done yet?

**You:** The API, database, engine and UI. Phase 1 is the foundation only; the
roadmap lists all fifteen phases, and I do not claim a capability before it exists
- including live AWS verification, which stays design-only until it is actually
integrated.

---

## 12. Phase 1 exit criteria

Tick all eight before approving Phase 2:

- [ ] `check-env.ps1` shows PASS for python, pip, node, npm, git
- [ ] `setup-backend.ps1` completes without an error
- [ ] `python check_setup.py` ends with "Environment is ready for Phase 2."
- [ ] Changing `LOG_LEVEL` in `.env` visibly changes the loaded value
- [ ] `backend\storage\` exists and is writable
- [ ] `git status` does not list `.env` or `.venv`
- [ ] You can name the four layers and the direction dependencies point
- [ ] You can answer Q1, Q2 and Q5 above without reading this document

When those are true, Phase 2 (FastAPI application, health endpoint, error
handling, OpenAPI docs) can begin.
