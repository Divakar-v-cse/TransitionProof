# Phase 3 - Database and SQLAlchemy Integration

Everything here was executed on this machine. Section 5 shows the real output,
including the two bugs the build produced and how they were found.

---

## 0. What Phase 3 delivers

| # | Deliverable | File |
|---|-------------|------|
| 1 | Engine + session factory + `get_db` dependency | `app/db/session.py` |
| 2 | Declarative base with a stable constraint naming convention | `app/db/base.py` |
| 3 | Timezone-correct column type | `app/db/types.py` |
| 4 | Startup table creation (development only) | `app/db/init_db.py` |
| 5 | `migration_projects` table | `app/models/project.py` |
| 6 | `users` table (structure only, `password_hash`, never plaintext) | `app/models/user.py` |
| 7 | Request/response schemas incl. partial update | `app/schemas/project.py` |
| 8 | CRUD service with transaction discipline | `app/services/projects.py` |
| 9 | 5 REST endpoints | `app/api/v1/projects.py` |
| 10 | Alembic + one initial migration, applied | `alembic.ini`, `migrations/` |
| 11 | Tests: DB + CRUD + isolation | `tests/test_db.py`, `tests/test_projects_api.py` |
| 12 | Health check now really queries the database | `app/services/health.py` |

---

## 1. The ten concepts, in plain language

### 1.1 What is a database?

A **database** is an organised store of data that survives restarts, can be
queried, and keeps its own rules (unique names, required fields).

Compare the two ways to store projects:

| Approach | Problem |
|----------|---------|
| A JSON file | Two requests writing at once corrupt it; no querying; no constraints |
| A database | Concurrent access, indexes, constraints, transactions, backups |

**Kannada:** Database ಎಂದರೆ ಸರಿಯಾಗಿ ಜೋಡಿಸಿಟ್ಟ ದಾಖಲೆಗಳ ಕಪಾಟು. ಕಂಪ್ಯೂಟರ್ ಆಫ್ ಆದರೂ
ಡೇಟಾ ಉಳಿಯುತ್ತದೆ, ಹುಡುಕಬಹುದು, ಮತ್ತು ನಿಯಮಗಳನ್ನು (ಉದಾ: ಹೆಸರು ಪುನರಾವರ್ತನೆ ಆಗಬಾರದು)
ಅದೇ ಕಾಪಾಡುತ್ತದೆ.

### 1.2 What is SQLite?

SQLite is a database that lives in **one file** (`transitionproof.db`). No server,
no installation, no password. It is the most deployed database in the world (every
phone has one).

- Great for: local development, tests, demos.
- Not for: many simultaneous writers, huge datasets, multi-server deployments.

That is why the same code runs on SQLite now and PostgreSQL in production: only the
connection URL changes.

### 1.3 What is SQLAlchemy?

SQLAlchemy is a Python library that talks to many databases with one API. You write
Python; it writes the correct SQL for the dialect in use.

```python
db.scalars(select(MigrationProject).where(MigrationProject.status == status))
```
→ SQLite: `SELECT ... WHERE status = ?`
→ PostgreSQL: `SELECT ... WHERE status = $1`

Two features you should name in an interview: a **connection pool** (reuse
connections instead of opening one per request) and the **unit of work** pattern
(changes are collected, then flushed in one transaction).

### 1.4 What is an ORM?

**ORM = Object Relational Mapper.** It maps a Python class to a table and an
instance to a row.

```
Python                          Database
class MigrationProject   <->    table migration_projects
project.project_name     <->    column project_name
project (one object)     <->    row id=1
project.id = 7 (save)    <->    UPDATE ... WHERE id = 7
```

Why use one: no hand-written SQL for every query, relationships become attributes,
and the same models work on every database. Why not always: complex reports are
often clearer in raw SQL - and this project will use raw SQL where it helps
(`SELECT 1` in the health check).

**Kannada:** ORM ಎಂದರೆ Python ವಸ್ತು ಮತ್ತು database ಸಾಲಿನ ನಡುವಿನ ದುಬಾರಿ (translator).
`project.project_name` ಎಂದು ಬರೆದರೆ ಅದು database column ಆಗಿ ಬದಲಾಗುತ್ತದೆ.

### 1.5 What is a database table?

A table is a grid: **columns** define what you store, **rows** are the records.

```
migration_projects
+----+---------------------+------------------+--------+
| id | project_name        | database_type    | status |
+----+---------------------+------------------+--------+
| 1  | E-Commerce Migrat.. | MySQL            | ready  |
| 2  | Warehouse rehost    | PostgreSQL       | plan.. |
+----+---------------------+------------------+--------+
```

Each column has a **type** (`VARCHAR(120)`, `TEXT`, `INTEGER`), and a type is a
promise: a date column cannot hold "banana".

### 1.6 What is a primary key?

The column that uniquely identifies a row: `id`. Rules: unique, never `NULL`,
never reused. Every foreign key, every URL (`/projects/7`), every audit entry
points at a primary key.

Why not use `project_name` as the key? Because names get edited. A key must never
change, or every reference to it breaks.

### 1.7 What is a foreign key?

A column in table A that stores the primary key of table B, with the database
enforcing that the referenced row exists.

```sql
evidence.project_id  ->  migration_projects.id
```

It prevents orphan data: you cannot attach evidence to project 99 if project 99
does not exist, and (depending on the rule) deleting a project either fails or
cascades.

**Honest note for this phase:** there is **no foreign key yet**. Phase 3 creates
two independent tables. The first real FK arrives in Phase 6
(`evidence.project_id → migration_projects.id`) and in Phase 5 for project
membership. This guide explains the concept now because you will be asked about it
and because the naming convention in `db/base.py` already produces FK names like
`fk_evidence_project_id_migration_projects`.

### 1.8 What is CRUD?

Create, Read, Update, Delete - the four operations every resource needs.

| CRUD | HTTP | Here |
|------|------|------|
| Create | `POST /api/v1/projects` | 201 |
| Read one | `GET /api/v1/projects/{id}` | 200 / 404 |
| Read many | `GET /api/v1/projects` | 200 |
| Update | `PUT /api/v1/projects/{id}` | 200 / 404 |
| Delete | `DELETE /api/v1/projects/{id}` | 204 / 404 |

### 1.9 What is a database session?

A session is a **short conversation** with the database: it tracks loaded objects,
collects changes, and wraps them in a transaction.

```
request  ->  session  ->  BEGIN ... INSERT ... COMMIT  ->  session.close()
```

Three rules this project follows, and why:

1. **One session per request** (`get_db`). Sharing one session across requests
   leaks stale data between users.
2. **Always close it** (`finally: db.close()`), or the pool runs dry.
3. **One commit per unit of work**, and `rollback()` on failure - a session left in
   a failed state poisons every later query in that request.

**Kannada:** Session ಎಂದರೆ database ಜೊತೆ ಒಂದು ಸಣ್ಣ ಸಂಭಾಷಣೆ. ಒಂದು request ಗೆ ಒಂದು
session, ಮುಗಿದ ಮೇಲೆ ಮುಚ್ಚಬೇಕು. ತಪ್ಪಾದರೆ rollback ಮಾಡಿ - ಇಲ್ಲದಿದ್ದರೆ ಮುಂದಿನ
query ಕೂಡ fail ಆಗುತ್ತದೆ.

### 1.10 Why Alembic?

`create_all()` cannot change an existing table. Rename a column and it silently
leaves the old one; add `NOT NULL` and existing rows break.

Alembic keeps the schema as an **ordered list of reviewed changes**:

```
754cf27ad3bb  initial schema: users and migration_projects   <- head
```

Each file has `upgrade()` and `downgrade()`, is committed to Git, reviewed in a PR,
and applied identically on your laptop, in CI, and on the server. `alembic check`
compares the models with the live database and fails if they disagree - which is
how you catch "I forgot to write a migration".

**Kannada:** Alembic ಎಂದರೆ database ಬದಲಾವಣೆಗಳ ಇತಿಹಾಸ ಪುಸ್ತಕ. ಪ್ರತಿ ಬದಲಾವಣೆಗೆ ಒಂದು
ಫೈಲ್, ಮತ್ತು ಅದನ್ನು `alembic upgrade head` ಎಂದು ಅನ್ವಯ ಮಾಡುತ್ತೇವೆ. ಯಾವುದೇ
ಬದಲಾವಣೆ ಮರೆತರೆ `alembic check` ಹೇಳುತ್ತದೆ.

---

## 2. What happens on a request now

```
POST /api/v1/projects  {"project_name": "..."}
        |
        v
RequestContextMiddleware      request_id + timer
        |
        v
router: projects.create_project(payload, db)
        |       payload validated by ProjectCreate (types, lengths, enum, extra=forbid)
        v
service: projects.create_project(db, payload)
        |       MigrationProject(**payload.model_dump())   <- ORM object
        |       db.add / db.commit / db.refresh
        v
SQLAlchemy -> SQLite:  INSERT INTO migration_projects (...) VALUES (...)
        |
        v
response_model=ProjectRead  ->  JSON + 201 + X-Request-ID
```

Failure paths, all returning the same envelope:

| Situation | Where it is caught | Result |
|-----------|-------------------|--------|
| Missing field, bad enum, typo field | Pydantic | 422 `validation_error` |
| Duplicate name | `IntegrityError` in the service | 409 `conflict` |
| Unknown id | service raises `NotFoundError` | 404 `not_found` |
| Database down / SQL error | `SQLAlchemyError` handler | 503 `database_unavailable` |

---

## 3. File map

| File | Why it exists | The line that matters |
|------|---------------|-----------------------|
| `app/db/base.py` | One `Base` + deterministic constraint names | `MetaData(naming_convention=...)` |
| `app/db/session.py` | One engine, one session per request | `finally: db.close()` |
| `app/db/types.py` | Timezone-correct datetimes on SQLite | `process_result_value` |
| `app/db/init_db.py` | Dev convenience, prod switch | `if not settings.auto_create_tables` |
| `app/core/enums.py` | Shared vocabulary for models + schemas | `class ProjectStatus(str, Enum)` |
| `app/models/project.py` | The product's centre of gravity | `unique=True, index=True` |
| `app/models/user.py` | Structure only; no plaintext password column exists | `password_hash` |
| `app/schemas/project.py` | Create / Update / Read / List contracts | `extra="forbid"` |
| `app/services/projects.py` | Rules + transactions | `exclude_unset=True` |
| `app/api/v1/projects.py` | HTTP only | `status_code=201` |
| `migrations/env.py` | URL from settings, metadata from models | `target_metadata` |
| `migrations/versions/754cf27ad3bb_*.py` | The reviewed initial schema | `op.create_table(...)` |
| `tests/test_db.py` | Schema, constraints, connection release | `engine.pool.checkedout()` |
| `tests/test_projects_api.py` | CRUD + every error path | `db_client` fixture |

---

## 4. Code walkthrough

### 4.1 `app/db/base.py`

```python
NAMING_CONVENTION = {"ix": ..., "uq": ..., "ck": ..., "fk": ..., "pk": ...}
Base.metadata = MetaData(naming_convention=NAMING_CONVENTION)
```

Without this, SQLite and PostgreSQL invent different constraint names. Alembic
writes those names into migration files, so a later `DROP CONSTRAINT` cannot find
the object on the other engine. Fixing the convention now costs 6 lines and saves a
painful migration later. The visible effect: `pk_migration_projects`,
`uq_users_email`, `ix_migration_projects_status`.

### 4.2 `app/db/session.py`

```python
engine = create_engine(settings.database_url, echo=settings.sql_echo,
                       pool_pre_ping=True, connect_args=_connect_args())
```

- `echo=settings.sql_echo` - set `SQL_ECHO=true` in `.env` and every statement is
  printed. Best learning tool in this phase; unreadable in production, which is why
  it is a setting and not `True`.
- `pool_pre_ping=True` - before handing out a pooled connection, test it. Costs one
  cheap round trip and survives a database restart.
- `check_same_thread=False` **only for SQLite** - FastAPI runs sync endpoints in a
  thread pool, and SQLite refuses cross-thread use by default.

```python
def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
```
`yield` makes it a generator dependency: FastAPI runs everything before `yield`,
injects the session, then resumes here after the response. The `finally` is why a
crashed endpoint still returns its connection - asserted in
`test_session_dependency_returns_its_connection` via `engine.pool.checkedout()`.

### 4.3 `app/db/types.py` - the bug this prevented

`DateTime(timezone=True)` is honest on PostgreSQL but SQLite stores no timezone, so
a stored `06:41:02+00:00` comes back as naive `06:41:02`. Serialised without an
offset, a browser in India reads it as local time - five and a half hours of silent
error in every timestamp.

```python
def process_result_value(self, value, dialect):
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)   # re-attach UTC on read
```
`process_bind_param` also refuses naive input, so a bug upstream fails loudly instead
of guessing. The visible result: `"created_at":"2026-11-28T06:53:25.720829Z"`.

### 4.4 `app/models/project.py`

```python
id: Mapped[int] = mapped_column(primary_key=True)
project_name: Mapped[str] = mapped_column(String(120), unique=True, index=True, nullable=False)
```

- `Mapped[int]` is the modern SQLAlchemy 2.0 typing style: it tells both the
  database (INTEGER) and your editor (int).
- `unique=True` is a **database** constraint, not a Python check. The API also
  checks it, but the constraint is the real guarantee - a script bypassing the API
  still cannot create a duplicate.
- `index=True` makes lookups by name cheap; a unique index is already searchable,
  which is why `users.username` uses `unique=True` alone.

```python
PROJECT_STATUS_TYPE = SAEnum(ProjectStatus, native_enum=False, length=32,
                             validate_strings=True,
                             values_callable=lambda e: [m.value for m in e])
```
`native_enum=False` stores a VARCHAR plus a CHECK constraint. A PostgreSQL native
ENUM type cannot be extended without a migration dance and does not exist in
SQLite; this gives identical behaviour on both while still rejecting
`"almost_ready"`. `values_callable` stores `planning`, not `PLANNING`, so raw SQL
and the API agree.

```python
created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow, onupdate=utcnow)
```
Python-side defaults (microsecond precision), not `CURRENT_TIMESTAMP`, whose SQLite
resolution is one second - which would make `created_at == updated_at` in tests and
hide real updates.

### 4.5 `app/schemas/project.py`

```python
class ProjectUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: str | None = Field(default=None, max_length=2000)
```

Two decisions worth defending:

- `extra="forbid"`: a client sending `"projectname"` gets 422 instead of a row with
  an empty name that looks like it worked.
- Every field optional, combined with `exclude_unset=True` in the service, so
  *omitted* and *explicitly null* are different requests. One keeps the
  description, the other clears it - both are tested.

```python
ProjectName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
```
`strip_whitespace` is not cosmetic: without it `"  Payments"` and `"Payments"` are
different values that pass validation and then collide unpredictably on the unique
index.

### 4.6 `app/services/projects.py`

```python
try:
    db.commit()
except IntegrityError as exc:
    db.rollback()
    logger.info("project_create_conflict name=%s", payload.project_name)
    raise ConflictError(f"A project named '{payload.project_name}' already exists.") from exc
```
The driver message contains SQL, table names and bound values. It is logged, and the
user gets one clean sentence. `from exc` keeps the original exception in the
traceback for debugging without exposing it over HTTP.

```python
changes = payload.model_dump(exclude_unset=True)
for field, value in changes.items():
    setattr(project, field, value)
```
Why not `payload.dict()` wholesale? Because unset optional fields would be written
as `None`, silently blanking columns. This loop updates exactly what was sent, and
`onupdate=utcnow` then moves `updated_at`.

```python
page_stmt = select(...).order_by(created_at.desc(), id.desc()).limit(limit).offset(offset)
count_stmt = select(func.count()).select_from(MigrationProject).where(*filters)
```
Two queries on purpose. Deriving `total` from `len(items)` would report 50 for any
set larger than the page size - a bug that only appears once real data arrives.

### 4.7 `app/api/v1/projects.py`

```python
payload: ProjectCreate,
db: Session = Depends(get_db),
```
FastAPI parses the JSON body into `ProjectCreate` before the function runs, so the
handler can trust its input; `Depends(get_db)` supplies a session that is closed
after the response.

`DELETE` returns `Response(status_code=204)`: a 204 must not have a body, and
returning a model there would be a protocol error.

### 4.8 `migrations/env.py` and the generated revision

```python
config.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))
```
`alembic.ini` deliberately has an empty URL: credentials belong in the environment,
not in a committed INI file. The `%%` escape matters because ConfigParser treats `%`
as interpolation and real passwords contain it.

```python
import app.models  # noqa: F401
target_metadata = Base.metadata
```
Without this import, autogenerate sees empty metadata and proposes **dropping every
table**.

The first generated revision was broken in a way worth remembering: it emitted
`app.db.types.UTCDateTime(...)` but never imported it, so `upgrade` would fail with
`NameError`. The fix is the `render_item` hook, which both renders `UTCDateTime()`
and registers the import. That is why the hook exists instead of a manual edit.

### 4.9 `app/services/health.py` - the honest probe, upgraded

```python
with engine.connect() as connection:
    connection.execute(text("SELECT 1"))
```
Phase 2 returned `not_configured` because there was no database. Now the probe runs
a real round trip and reports `ok` with the dialect, or `degraded` with the
exception *class* (never its message, which can contain the connection string).

Two Phase 2 tests changed for honest reasons, and this is the interesting part:

- `test_health_reports_database_as_not_configured` → now asserts `ok`, because the
  check really executes.
- `test_not_configured_does_not_degrade_the_report` → now injects a
  `not_configured` check with `monkeypatch`, so the *rule* ("unchecked is not
  failed") stays tested even though no real component is unchecked any more.

---

## 5. Commands and the real output

### 5.1 Everyday commands

```powershell
cd "C:\Users\divakar v\AccioWork\2026-11-28-11-45-36-186-eb7dc846\transitionproof\backend"
.\.venv\Scripts\Activate.ps1

# tests
python -m pytest -q

# run the API
cd ..
powershell -ExecutionPolicy Bypass -File .\scripts\run-backend.ps1
```

### 5.2 Migration commands (memorise these five)

```powershell
cd backend

alembic current          # which revision is applied to this database?
alembic history          # list of revisions, newest first
alembic upgrade head     # apply everything outstanding
alembic downgrade -1     # undo the most recent revision
alembic check            # do the models and the database agree?
```

Creating a new migration after changing a model:

```powershell
alembic revision --autogenerate -m "add migration_date to projects"
# READ the generated file before running it - autogenerate is a draft, not a decision
alembic upgrade head
```

### 5.3 Real output from this build

```
$ alembic upgrade head
INFO  [alembic.runtime.migration] Running upgrade  -> 754cf27ad3bb, initial schema: users and migration_projects

$ alembic current
754cf27ad3bb (head)

$ alembic check
No new upgrade operations detected.

$ python -m pytest -q
55 passed in 2.15s

$ ruff check .
All checks passed!
```

Database contents after the migration:

```
[('alembic_version',), ('ix_migration_projects_project_name',),
 ('ix_migration_projects_status',), ('ix_users_role',),
 ('migration_projects',), ('sqlite_autoindex_users_1',),
 ('sqlite_autoindex_users_2',), ('users',)]
```

Live API run (server on port 8022, PostgreSQL-style `Z` timestamps):

```
POST /api/v1/projects -> 201
{"project_name":"E-Commerce Infrastructure Migration","description":"Move the checkout stack ...",
 "source_environment":"On-Premises Linux Server","target_environment":"AWS EC2","cloud_provider":"aws",
 "database_type":"MySQL","status":"planning","id":1,
 "created_at":"2026-11-28T06:53:25.720829Z","updated_at":"2026-11-28T06:53:25.720829Z"}

GET  /api/v1/projects          -> 200 total=1
PUT  /api/v1/projects/1 {"status":"ready_for_review"} -> 200
     ... "status":"ready_for_review" ... "updated_at":"2026-11-28T06:53:25.807846Z"
POST duplicate                 -> 409
     {"error":{"code":"conflict","message":"A project named 'E-Commerce Infrastructure Migration' already exists."...}}
DELETE /api/v1/projects/1      -> 204 (empty body)
GET  /api/v1/projects/1        -> 404
     {"error":{"code":"not_found","message":"Project 1 does not exist."...}}
GET  /health -> database check: {"name":"database","status":"ok","detail":"connection ok (dialect=sqlite)"}
```

Note the two different timestamps on the PUT: `created_at` unchanged,
`updated_at` moved by 87 ms. That is `onupdate=utcnow` doing its job.

### 5.4 Two bugs this build actually produced

Worth reading, because both are the kind you will meet again.

**Bug 1 - the test database leaked between tests.**
The textbook isolation technique is "open a transaction per test, roll it back".
With SQLite it silently fails: the pysqlite driver starts transactions lazily, so a
SAVEPOINT can be released outside a real transaction and the rows are committed to
the file. Symptom: 11 tests failed with `409 conflict - that name already exists`,
referring to rows created by *other* tests.
Fix: give every test its own database file (`tmp_path`), created from the models and
thrown away afterwards. Isolation by filesystem beats isolation by driver
subtlety.

**Bug 2 - `alembic revision --autogenerate` produced an empty migration.**
Because the development database already contained the tables (created by startup
`create_all`), autogenerate compared metadata to an identical schema and found no
difference. Fix: generate against a clean draft database
(`$env:DATABASE_URL="sqlite:///./_draft_schema.db"`), then apply to the real one.

That second bug also exposed a third: the generated file referenced
`app.db.types.UTCDateTime` without importing it. Fixed with the `render_item` hook.

---

## 6. Common errors and fixes

| Symptom | Cause | Fix |
|---------|-------|-----|
| `sqlite3.OperationalError: no such table: migration_projects` | Migration not applied, and `AUTO_CREATE_TABLES=false` | `alembic upgrade head` |
| `RuntimeError: Event loop is closed` / thread errors | SQLite cross-thread use | keep `check_same_thread=False` in `_connect_args()` |
| `SQLite objects created in a thread can only be used in that same thread` | Same cause | same fix |
| `sqlalchemy.exc.ArgumentError: Textual SQL ... should be explicitly declared as text()` | Raw SQL passed as a string | `connection.execute(text("SELECT 1"))` |
| `alembic.util.exc.CommandError: Can't locate revision identified by '...'` | Migration file deleted but recorded in DB | restore the file, or `alembic stamp head` if you know the schema matches |
| `Target database is not up to date` | Pending revisions | `alembic upgrade head` |
| `alembic check` runs forever / finds phantom changes | Model changed without a migration, or an unsupported type | write the migration; add a `render_item` for custom types |
| `IntegrityError: UNIQUE constraint failed` escaping as 503 | `IntegrityError` not handled in the service | catch it, `rollback()`, raise `ConflictError` |
| `Pending_rollback` / `This Session's transaction has been rolled back` | You raised an error without `db.rollback()` | rollback before raising |
| `DetachedInstanceError` after `commit()` | `expire_on_commit=True` (default) + session closed | `expire_on_commit=False`, or `db.refresh(obj)` |
| `2059 Can't connect to MySQL server` style errors on PostgreSQL | Wrong `DATABASE_URL` (it still points at SQLite) | update `.env`, then `alembic upgrade head` |
| `alembic` not found | venv not active, or Alembic not installed | `pip install -r requirements.txt` |
| `NameError: name 'app' is not defined` in a migration | Custom type rendered without an import | `render_item` hook |

---

## 7. Exercises

1. **See the SQL.** Set `SQL_ECHO=true` in `.env`, restart, create a project, and
   find the `INSERT INTO migration_projects` line in the console. Set it back to
   `false`.
2. **Prove the unique index.** Insert the same `project_name` twice directly with a
   small Python snippet using `SessionLocal` (not the API). You should get
   `IntegrityError` - the database, not Pydantic, enforcing the rule.
3. **Add a column properly.** Add `migration_date: Mapped[date | None]` to
   `MigrationProject`, then:
   `alembic revision --autogenerate -m "add migration_date"` → read the file →
   `alembic upgrade head` → confirm with `alembic check`. Then `alembic downgrade -1`
   and watch the column disappear.
4. **Break the update rule.** Call `PUT` with `{"description": null}` and then with
   `{}`. Explain the difference in one sentence (hint: `exclude_unset`).
5. **Reproduce a 503.** Stop nothing, but point `DATABASE_URL` at
   `sqlite:///C:/nonexistent_folder/x.db`, call `/health` and `/api/v1/projects`.
   Note the status codes (health 503, projects 503) and confirm no stack trace
   reaches the response.
6. **Roll back a transaction.** Using `db_session`, add a project, `rollback()`, and
   prove with a `SELECT count()` that nothing was stored.
7. **Read the migration file out loud.** Explain to yourself why
   `batch_alter_table` is used for the indexes.

---

## 8. Interview preparation

### 15 beginner database questions

**1. What is a relational database?**
Data stored in tables with typed columns, related by primary/foreign keys, queried
with SQL and protected by constraints and transactions.

**2. Why SQLite here and PostgreSQL in production?**
SQLite is zero-install and file-based, ideal for development and tests. PostgreSQL
handles concurrent writers, larger data and multi-instance deployment. The code is
identical because SQLAlchemy is dialect-neutral and the URL is one setting.

**3. What is an ORM, and one downside?**
A layer mapping classes to tables and objects to rows. Downside: it can hide N+1
query problems and makes very complex reporting harder to read than raw SQL.

**4. What is a primary key?**
A column uniquely identifying each row, never null and never reused.
This project: an auto-incrementing integer `id`.

**5. What is a foreign key?**
A column referencing another table's primary key, enforced by the database so
orphan rows cannot exist. Added here in Phase 5-6, not yet.

**6. What is an index, and what does it cost?**
A sorted structure making lookups fast. It costs write time and disk space, so index
what you filter and join on - here `project_name` (unique) and `status`.

**7. Why is `unique=True` better than checking in Python?**
The database enforces it for every writer, including scripts and future services.
Application checks are advisory; constraints are guarantees.

**8. What is a transaction, and what are ACID properties?**
A unit of work that either fully commits or fully rolls back. Atomicity,
Consistency, Isolation, Durability.

**9. What does a session do?**
Tracks loaded objects, batches changes, wraps them in a transaction, and identity-
maps rows so the same row is one Python object within the session.

**10. Why one session per request?**
Isolation between requests, bounded connection use, and a clear commit boundary.
Long-lived shared sessions leak state and stale data.

**11. What is the N+1 query problem?**
One query for a list plus one per row for a relationship. Fixed with eager loading
(`selectinload`) or a join. Relevant when evidence and risks are added.

**12. Why Alembic instead of `create_all()`?**
`create_all` cannot alter existing tables or express data migrations; Alembic keeps
reviewable, ordered, reversible changes and can verify parity (`alembic check`).

**13. What does `alembic downgrade` require to be safe?**
A correct `downgrade()` and awareness that dropping a column destroys its data.
Never run it in production without a backup.

**14. How do you keep database credentials out of the repository?**
URL only from environment variables (`.env` locally, secret manager in production);
`alembic.ini` has an empty URL and `env.py` reads settings. `.env` is git-ignored.

**15. Why a CHECK constraint instead of a native ENUM?**
Native PostgreSQL enums are painful to extend and do not exist in SQLite. VARCHAR
plus CHECK behaves identically on both and still rejects invalid values.

### 5 questions about this codebase

**16. Where does the session get closed, and how do you know?**
`get_db` uses `try/finally: db.close()`. It is asserted in
`test_session_dependency_returns_its_connection`, which checks
`engine.pool.checkedout()` goes 1 → 0 after the generator closes.

**17. Why does `PUT` change only one field when we send one field?**
`ProjectUpdate` makes every field optional and the service uses
`model_dump(exclude_unset=True)`, so only keys present in the request are applied.

**18. Two clients create the same project name at the same instant. What happens?**
The unique index fires for the second. The service catches `IntegrityError`,
rolls back, and returns 409 with a clean message. The check is not a
read-then-write race because the database, not the application, enforces it.

**19. Why is `UTCDateTime` a TypeDecorator instead of `DateTime(timezone=True)`?**
SQLite drops timezone information; without the decorator, stored UTC comes back
naive and serialises without an offset, which clients misinterpret. The decorator
normalises to UTC on write and re-attaches UTC on read.

**20. `alembic check` says "No new upgrade operations detected" - why does that
matter?**
It proves the models and the migrated schema agree exactly. If someone edits a model
without writing a migration, that command fails - the cheapest possible guard against
schema drift.

### Mock interview

One question at a time, at the end of the message.

---

## 9. Phase 3 exit criteria

- [x] `python -m pytest -q` → 55 passed (executed)
- [x] `alembic upgrade head` applied; `alembic current` = `754cf27ad3bb (head)`
- [x] `alembic check` → no drift between models and database
- [x] `ruff check .` → clean
- [x] Live API: 201 / 200 / 200 / 409 / 204 / 404 verified by real HTTP calls
- [x] `/health` reports `database: ok` from a real `SELECT 1`
- [x] Users table has `password_hash` and **no** `password` column (tested)
- [x] Existing Phase 2 endpoints still work (all Phase 2 tests pass)
- [ ] You can explain: session per request, `exclude_unset`, and why Alembic beats
      `create_all`
- [ ] Exercises 1 and 3 completed

No authentication, no evidence upload, no verification engine. Phase 4 not started.
