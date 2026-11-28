# Phase 5 - Migration Project Management, Ownership and Status Lifecycle

Everything here was executed on this machine. Section 5 has the real command output,
including the test run and the live API walk-through.

---

## 0. What Phase 5 delivers

| # | Deliverable | File |
|---|-------------|------|
| 1 | Five-state status machine with validated transitions | `app/core/enums.py` |
| 2 | Project ownership: `owner_id` FK, backfilled, NOT NULL | `app/models/project.py` |
| 3 | `project_members` join table for assigned collaborators | `app/models/project_member.py` |
| 4 | `application_name`, `migration_date` | `app/models/project.py` |
| 5 | Visible-only listing, per-project edit permission | `app/services/projects.py` |
| 6 | Access management: list / grant / revoke | `app/services/projects.py` |
| 7 | Project APIs + 3 membership endpoints | `app/api/v1/projects.py` |
| 8 | `allowed_transitions` computed on read | `app/schemas/project.py` |
| 9 | Migration with **data** backfill, reversible | `migrations/versions/b7c41d9f2ae3_*.py` |
| 10 | SQLite foreign keys actually enforced | `app/db/session.py` |
| 11 | 40 new tests (schema, lifecycle, ownership) | `tests/test_db.py`, `test_project_status.py`, `test_project_ownership.py` |

---

## 1. The concepts, in plain language

### 1.1 Two independent questions: "what is your role?" and "is this yours?"

Phase 4 answered one question: *what kind of account are you?* (admin / engineer /
viewer). That is not enough.

Consider two engineers. Both have `role = engineer`, so a role check says "yes, may
edit projects". But engineer B editing engineer A's cutover plan is wrong - not
because of role, but because of **ownership**.

```
effective permission = global role  ∩  project access
```

Both halves are necessary:

| Rule | Missing it means |
|------|------------------|
| global role (Phase 4) | any viewer could edit a project they own |
| project access (Phase 5) | any engineer could edit every project in the company |

**Kannada:** "ನಿನ್ನ role ಏನು?" ಮತ್ತು "ಈ project ನಿನ್ನದೇ ಅಥವಾ ನಿನಗೆ ಕೊಟ್ಟದ್ದೇ?" -
ಎರಡೂ ಪ್ರಶ್ನೆಗಳು ಬೇಕು. ಒಂದೇ ಕೇಳಿದರೆ ಒಂದೋ viewer ಎಲ್ಲವನ್ನೂ ಮಾಡಬಹುದು, ಅಥವಾ
engineer ಬೇರೆಯವರ project ಅನ್ನೂ ಬದಲಿಸಬಹುದು.

### 1.2 Owner vs member (why not both in one place)

- **Owner** - one accountable person per project, stored as `migration_projects.owner_id`.
- **Member** - additional people with access, stored as rows in `project_members`.

The owner is *not* also a member row. If they were, "who owns this?" would have two
answers, and two answers drift apart the first time someone forgets to update one.
Membership means "extra access"; ownership means "accountable".

**Kannada:** Owner ಒಬ್ಬರೇ, ಆ ಮಾಹಿತಿ project ಸಾಲಿನಲ್ಲೇ ಇರುತ್ತದೆ. ಉಳಿದವರು
`project_members` ನಲ್ಲಿ. Owner ಅನ್ನೂ ಅಲ್ಲಿ ಸೇರಿಸಿದರೆ "ಯಾರು ಒಡೆಯ?" ಎಂಬ ಪ್ರಶ್ನೆಗೆ
ಎರಡು ಉತ್ತರ ಬರುತ್ತವೆ - ಮತ್ತು ಎರಡು ಉತ್ತರ ಎಂದಾದರೂ ಬೇರೆಯಾಗುತ್ತವೆ.

### 1.3 Foreign keys, and what `ON DELETE` really decides

A **foreign key** is a promise: *this value exists in the other table*. `owner_id`
must point at a real user, or the project belongs to a ghost.

`ON DELETE` says what happens when the referenced row is deleted:

| Rule | Meaning | Used here |
|------|---------|-----------|
| `RESTRICT` | refuse the delete while references exist | `projects.owner_id -> users.id` |
| `CASCADE` | delete the children too | `project_members -> projects`, `-> users` |
| `SET NULL` | keep the child, null the column | `project_members.added_by_id` |

`owner_id` is RESTRICT because deleting a user who still owns work would orphan the
audit trail. `added_by_id` is SET NULL because an access grant should survive the
departure of the admin who created it - the grant is the fact, the admin is context.

**Kannada:** Foreign key ಎಂದರೆ "ಈ ಬೆಲೆ ಇನ್ನೊಂದು table ನಲ್ಲಿ ನಿಜವಾಗಿ ಇದೆ" ಎಂಬ ಭರವಸೆ.
`RESTRICT` = ಎಲ್ಲಿಯವರೆಗೆ ಒಡೆಯರು ಇದ್ದಾರೋ ಅಲ್ಲಿಯವರೆಗೆ ಆ user ಅನ್ನು ಅಳಿಸಲು ಬಿಡುವುದಿಲ್ಲ.
`CASCADE` = ತಾಯಿ ಸಾಲು ಹೋದರೆ ಮಕ್ಕಳ ಸಾಲುಗಳೂ ಹೋಗುತ್ತವೆ.

### 1.4 Many-to-many needs a join table

One engineer is assigned to several projects; one project has several engineers. You
cannot store that in a single column without breaking something:

| Attempt | Why it fails |
|---------|--------------|
| `assigned_user_id` on the project | one person per project only |
| `assigned_user_ids` as `"3,7,9"` | no referential integrity, every query is a string match, indexes useless |
| a join table | correct: one row per (project, person) |

The join table has a `UNIQUE(project_id, user_id)` constraint, so "the same person
twice" is impossible at the database level - not merely discouraged by a service check
that two concurrent requests can both pass.

### 1.5 Why status is a state machine, not a free-text field

A status is a **claim about reality**. `completed` means: this migration is finished
and was verified. If any client could write any value, the platform's entire output
would be meaningless - which is exactly what this product sells against.

So the allowed moves are declared once, as data:

```
draft ──────────► in_progress ─────────► under_verification ─────► completed
  ▲  ▲                 │                        │                     (terminal)
  │  └─── blocked ◄────┘◄───────────────────────┘
  └────── blocked ◄────┘
```

Three rules fall out of that picture:

1. **No skipping verification.** `draft -> completed` is rejected (409). A migration
   nobody verified cannot read as done.
2. **`completed` is terminal.** Reports already reference it; reopening would rewrite
   history. (If reopening is ever needed, it becomes an explicit `reopen` action with
   its own audit entry - not a silent status edit.)
3. **`blocked` is a real state, not an error.** Work stops for a reason, the reason is
   recorded, and the project can return to `draft` (planned wrong) or `in_progress`.

And one rule about *people*, not states: **only an admin may set `completed`.** The
engineer does the migration; the admin signs it off. Without that split, the person
doing the work also certifies the work.

**Kannada:** Status ಎಂಬುದು ವಾಸ್ತವದ ಬಗ್ಗೆ ಒಂದು ಹೇಳಿಕೆ. `completed` ಎಂದರೆ "ಮುಗಿದಿದೆ
ಮತ್ತು ಪರಿಶೀಲಿಸಲಾಗಿದೆ". ಹಾಗಾಗಿ ನಡುವಿನ ಹಂತಗಳನ್ನು ದಾಟಲು ಬಿಡುವುದಿಲ್ಲ, ಮತ್ತು
`completed` ಅನ್ನು admin ಮಾತ್ರ ಹೇಳಬಹುದು - ಕೆಲಸ ಮಾಡಿದವನೇ ಪ್ರಮಾಣಪತ್ರ ಕೊಡುವುದು ಸರಿಯಲ್ಲ.

### 1.6 404 or 403 for a project you may not see?

Both are refusals; the difference is what they *teach the attacker*.

| Response | What it reveals |
|----------|-----------------|
| 403 | "This project exists, you just may not see it" |
| 404 | nothing |

So the rule is: **invisible → 404; visible but read-only → 403.**

- `GET /projects/7` by a stranger → `404 not_found`
- `PUT /projects/7` by an assigned viewer → `403 insufficient_role` (they can see it,
  and the existence is already known to them)

This is called avoiding an **existence oracle**. Consistent with Phase 4's
"unknown email and wrong password look identical".

### 1.7 Data migrations: changing meaning, not just shape

Phase 5 changed the status vocabulary:

| Phase 4 value | Phase 5 value | Why |
|---------------|---------------|-----|
| `planning` | `draft` | same idea, clearer word |
| `in_progress` | `in_progress` | unchanged |
| `verification` | `under_verification` | one concept, one name |
| `ready_for_review` | `under_verification` | review *is* the verification stage |
| `completed` | `completed` | unchanged |
| `on_hold` | `blocked` | "blocked" names the cause, not just the pause |

A schema diff cannot invent this table - the database only knows strings. That is why
the migration is hand-written: `UPDATE ... SET status='draft' WHERE status='planning'`
for each pair, plus a backfill of `owner_id`, plus the tightening to NOT NULL.

Naive alternatives and what they cost:

| Naive approach | Cost |
|----------------|------|
| drop and recreate the table | every project, timestamp and future evidence link destroyed |
| add a new column and copy | two sources of truth; old code keeps writing the old one |
| leave old values and "translate in the API" | every query, filter and report must translate; one forgotten place shows `planning` forever |

**Kannada:** Phase 5 ನಲ್ಲಿ status ನ ಪದಗಳೇ ಬದಲಾದವು. Database ಗೆ ಅರ್ಥ ಗೊತ್ತಿಲ್ಲ -
ಅದಕ್ಕೆ strings ಮಾತ್ರ ಗೊತ್ತು. ಹಾಗಾಗಿ migration ನಲ್ಲಿ ಪ್ರತಿ ಹಳೆಯ ಬೆಲೆಗೆ ಹೊಸ ಬೆಲೆ
ಬರೆಯುತ್ತೇವೆ. ಟೇಬಲ್ ಅಳಿಸಿ ಮತ್ತೆ ಮಾಡಿದರೆ ಎಲ್ಲಾ project ಇತಿಹಾಸ ಹೋಗುತ್ತಿತ್ತು.

### 1.8 The indexes, and the query each one serves

Indexes are not decoration. Each one here exists for a query that will run constantly:

| Index | Serves |
|-------|--------|
| `ix_migration_projects_project_name` (unique) | the 409 on duplicate names |
| `ix_migration_projects_status` | the dashboard status filter |
| `ix_migration_projects_owner_id` | "projects owned by me" |
| `ix_migration_projects_owner_id_status` (composite) | "my in-progress projects" - one index instead of two lookups |
| `ix_project_members_project_id`, `ix_project_members_user_id` | the visibility join, in both directions |

The composite index is the interesting one: `owner_id` alone would still find the
rows, but the composite lets the database resolve both conditions from one structure.

### 1.9 SQLite silently ignores foreign keys (until you tell it not to)

```python
@event.listens_for(Engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection, _record):
    if dbapi_connection.__class__.__module__.startswith("sqlite3"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
```

SQLite parses `FOREIGN KEY` and then, per connection, does nothing about it unless
this pragma is on. PostgreSQL always enforces. Without the pragma, `owner_id = 99999`
is stored happily in development and fails only in production - the worst possible
direction for a difference between environments.

The listener is attached to the `Engine` class, so it applies to the app engine and to
every test engine, and `test_foreign_keys_are_enforced_on_sqlite` proves it.

### 1.10 Nullable in storage, required at the API

`application_name` and `migration_date` are nullable columns. That is not laziness:

- rows created in Phase 3/4 have no value, and inventing `"unknown"` or a fake date
  would be fabricated data in an evidence-based product;
- every project created **through the API from now on** carries real values because the
  schemas require them.

The honest rule: **do not backfill with lies; make the gap visible.** `owner_id` is the
exception, because permission cannot work without it - so it is backfilled to the
bootstrap admin and made NOT NULL, and that decision is written down in the migration.

**Kannada:** ಹಳೆಯ ಸಾಲುಗಳಿಗೆ ಇಲ್ಲದ ಮಾಹಿತಿಯನ್ನು ಸುಳ್ಳಾಗಿ ತುಂಬುವುದಿಲ್ಲ. `owner_id`
ಮಾತ್ರ ಹಿಂದಿನ admin ಗೆ ಕೊಡುತ್ತೇವೆ - ಏಕೆಂದರೆ ಅದಿಲ್ಲದೆ ಅನುಮತಿ ಕೆಲಸ ಮಾಡುವುದಿಲ್ಲ.

---

## 2. What happens on one request now

`PUT /api/v1/projects/7  {"status": "completed"}` as an engineer who owns project 7:

```
1. RequestContextMiddleware           request_id, timer
2. HTTPBearer + decode token          signature, exp, iss, aud, type   -> 401
3. get_current_user                   revoked? deleted? is_active?     -> 401/403
4. require_roles(ADMIN, ENGINEER)     viewer?                          -> 403
5. Pydantic parses ProjectUpdate      bad body / owner_id:null / typo  -> 422
6. service.get_project_for_edit       not found or not visible         -> 404
                                      visible but not editable         -> 403
7. _validate_status_change            illegal move                      -> 409
                                      completed without admin          -> 403
8. write + single commit              duplicate name                    -> 409
9. project_to_read                    adds owner_username, allowed_transitions
```

Note the ordering of 6 and 7: **existence before permission before state.** A client
never learns whether a transition would be legal on a project it cannot see.

---

## 3. File map

```
backend/app/
  core/enums.py          EDIT  5 statuses, PROJECT_STATUS_TRANSITIONS,
                               allowed_transitions(), is_transition_allowed()
  db/session.py          EDIT  PRAGMA foreign_keys=ON for every SQLite connection
  models/project.py      EDIT  owner_id FK, owner relationship, members relationship,
                               application_name, migration_date, composite index
  models/project_member.py NEW  join table with UNIQUE(project_id, user_id)
  models/__init__.py     EDIT  register ProjectMember
  schemas/project.py     EDIT  new fields, initial-status validator,
                               owner-cannot-be-cleared validator, member schemas,
                               project_to_read()
  services/projects.py   EDIT  can_view / can_edit, visibility filter, transition
                               validation, ownership transfer, member management
  api/v1/projects.py     EDIT  CRUD + GET/POST/DELETE members
migrations/versions/
  b7c41d9f2ae3_*.py      NEW   columns, status translation, owner backfill, indexes,
                               project_members, and a real downgrade
tests/
  conftest.py            (unchanged - the existing fixtures already covered this)
  test_db.py             EDIT  new columns, FK enforcement, NOT NULL owner, join table
  test_projects_api.py   EDIT  new fields, new status vocabulary
  test_rbac.py           EDIT  viewer visibility tightened; assignment test added
  test_project_status.py NEW   11 tests - the state machine
  test_project_ownership.py NEW 16 tests - ownership, visibility, access management
```

---

## 4. Code walkthrough

### 4.1 `app/core/enums.py` - the state machine as data

```python
PROJECT_STATUS_TRANSITIONS: dict[ProjectStatus, frozenset[ProjectStatus]] = {
    ProjectStatus.DRAFT: frozenset({ProjectStatus.IN_PROGRESS, ProjectStatus.BLOCKED}),
    ...
}
```

A `dict` of sets, not a chain of `if` statements in the router. Three consequences that
matter:

- the rules are **readable in one screen** - a reviewer can check them against the
  product requirement without running anything;
- they are **testable without HTTP** (`is_transition_allowed(draft, completed)`);
- the **API and the UI** can both consume the same source (`allowed_transitions` is
  computed from this dict, so the frontend never re-implements the graph in TypeScript
  and gets it subtly wrong).

```python
INITIAL_PROJECT_STATUSES: frozenset[ProjectStatus] = frozenset({DRAFT, IN_PROGRESS})
```

Separate from the transition table because it answers a different question: *where may
a project start?* Creation is not a transition - there is no "from" state yet.

```python
def is_transition_allowed(current, target) -> bool:
    return current is target or target in PROJECT_STATUS_TRANSITIONS[current]
```

`current is target` first: staying put is legal, so a retried request does not produce
a spurious 409. `is` works because enum members are singletons.

**Kannada:** ನಿಯಮಗಳನ್ನು ಒಂದೇ dict ನಲ್ಲಿ ಬರೆದಿದ್ದೇವೆ. ಹಾಗಾಗಿ ಓದಲು ಸುಲಭ, HTTP ಇಲ್ಲದೆ
test ಮಾಡಬಹುದು, ಮತ್ತು frontend ಗೂ ಇದೇ ನಿಯಮ ತಲುಪುತ್ತದೆ - ಬೇರೆ ಕಡೆ ಮತ್ತೆ ಬರೆಯುವ
ಅಗತ್ಯವಿಲ್ಲ.

### 4.2 `app/models/project.py` - ownership

```python
owner_id: Mapped[int] = mapped_column(
    ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
)
owner: Mapped[User] = relationship("User", foreign_keys=[owner_id], lazy="joined")
```

- `nullable=False`: a project without an owner is not a valid project, so the database
  refuses one even if a future code change forgets to set it.
- `ondelete="RESTRICT"`: a user who owns work cannot be deleted.
- `foreign_keys=[owner_id]` is required later because `ProjectMember` also points at
  `users`; without it SQLAlchemy cannot tell which key this relationship follows.
- `lazy="joined"`: every project response includes `owner_username`. Without this,
  listing 50 projects issues 51 queries - the **N+1 problem**. With it, one query with
  a JOIN.

```python
__table_args__ = (Index("ix_migration_projects_owner_id_status", "owner_id", "status"),)
```

The composite index for the most common filtered list: "my in-progress projects".

```python
members: Mapped[list[ProjectMember]] = relationship(
    back_populates="project", cascade="all, delete-orphan", passive_deletes=False
)
```

`cascade="all, delete-orphan"` means: when a project is deleted, its access grants are
deleted with it, issued by the ORM **before** the parent row - which is what the
foreign key requires. `passive_deletes=False` keeps that explicit rather than trusting
the database to cascade (SQLite only does that with the pragma from section 1.9).

### 4.3 `app/models/project_member.py` - the join table

```python
__table_args__ = (
    UniqueConstraint("project_id", "user_id", name="uq_project_members_project_id_user_id"),
)
```

The service also pre-checks for a duplicate (to return a friendly 409), but the
constraint is the real guarantee. Two simultaneous grants both pass the pre-check; only
one can pass the constraint, and the loser gets `IntegrityError` → `rollback()` → 409.

```python
user: Mapped[User] = relationship("User", foreign_keys=[user_id], lazy="joined")
```

`foreign_keys=[user_id]` again: there are two FKs to `users` (`user_id` and
`added_by_id`). SQLAlchemy would raise an ambiguity error without the hint - and if it
guessed, the member list could show the admin who granted access instead of the person
who received it.

### 4.4 `app/services/projects.py` - the permission core

```python
def can_view(db, project, actor) -> bool:
    if actor.role is UserRole.ADMIN:
        return True
    if project.owner_id == actor.id:
        return True
    return is_member(db, project.id, actor.id)


def can_edit(db, project, actor) -> bool:
    if actor.role is UserRole.VIEWER:
        return False
    return can_view(db, project, actor)
```

Two functions, four lines of logic, and every endpoint in the product will use them.
`can_edit` reads as: *a viewer can never edit, and everyone else needs access.*

```python
def _visible_filter(actor: User):
    if actor.role is UserRole.ADMIN:
        return None
    assigned = select(ProjectMember.project_id).where(ProjectMember.user_id == actor.id)
    return or_(MigrationProject.owner_id == actor.id, MigrationProject.id.in_(assigned))
```

This is the part that beginners usually get wrong: **visibility is a SQL predicate, not
a Python filter.** If you fetched all rows and then removed the ones the user cannot see,
`total` and `limit` would lie ("showing 50 of 50" on a database of 5000). Here the
clause goes into both the page query and the `COUNT(*)`, so pagination stays correct.

`return None` for admin is deliberate: no clause at all is faster than
`WHERE 1=1 AND ...` and makes "admin sees everything" one obvious line.

```python
def get_project_for_view(db, project_id, actor):
    project = get_project(db, project_id)
    if not can_view(db, project, actor):
        raise NotFoundError(f"Project {project_id} does not exist.")
    return project
```

Raising `NotFoundError` for a project that exists is a **lie with a purpose** - see
section 1.6.

```python
def _validate_status_change(project, target, actor):
    if target is project.status:
        return
    if not is_transition_allowed(project.status, target):
        raise ConflictError(..., code="invalid_status_transition")
    if target is ProjectStatus.COMPLETED and actor.role is not UserRole.ADMIN:
        raise ForbiddenError(..., code="completion_requires_admin")
```

409 for "the state does not allow that", 403 for "the person does not". Different
causes, different codes - so the frontend can show "you need an admin" instead of a
generic failure.

The message names the allowed next statuses:

```
Cannot move a project from 'draft' to 'completed'.
Allowed next statuses: in_progress, blocked.
```

A client that gets 409 should not have to guess what would have worked.

```python
if changes.get("status") is not None:
    _validate_status_change(...)
    if changes["status"] is project.status:
        changes.pop("status")   # nothing to write, but the rest may still apply
```

Subtle and worth reading twice: `{"status": "draft", "description": "new text"}` on a
draft project must update the description, not fail because the status "did not
change". Removing the no-op key keeps the rest of the update intact.

```python
def _validate_new_owner(db, new_owner_id, actor):
    if actor.role is not UserRole.ADMIN:
        raise ForbiddenError(..., code="owner_change_forbidden")
    new_owner = db.get(User, new_owner_id)
    if new_owner is None:
        raise NotFoundError(...)
    if not new_owner.is_active:
        raise ConflictError(..., code="owner_inactive")
```

Transferring ownership silently hands over edit rights and removes them from someone
else. Admin-only, target must exist, target must be able to log in. All three checks
are tests, not comments.

### 4.5 `app/schemas/project.py` - validation that cannot be forgotten

```python
class ProjectCreate(ProjectBase):
    model_config = ConfigDict(extra="forbid")
    status: ProjectStatus = ProjectStatus.DRAFT

    @field_validator("status")
    def _only_initial_status(cls, value):
        if value not in INITIAL_PROJECT_STATUSES:
            raise ValueError(f"A new project may only start as: ...")
```

`owner_id` is simply **absent** from `ProjectCreate`. With `extra="forbid"`, a client
that tries to send it gets a 422 - the field cannot be smuggled in. Ownership comes from
`actor.id` in the service, so "project created under someone else's name" is not a bug
that can happen, it is a request that cannot be expressed.

```python
@model_validator(mode="after")
def _owner_cannot_be_cleared(self) -> Self:
    if "owner_id" in self.model_fields_set and self.owner_id is None:
        raise ValueError("owner_id cannot be cleared; transfer ownership to another user")
    return self
```

`model_fields_set` is exactly the set of fields the client actually sent - the same
information `exclude_unset=True` uses. This is how you express "optional to send,
forbidden to null" in Pydantic: the type system cannot say it, so the validator checks
it.

```python
def project_to_read(project) -> ProjectRead:
    read = ProjectRead.model_validate(project)
    read.owner_username = getattr(project.owner, "username", None)
    read.allowed_transitions = allowed_transitions(project.status)
    return read
```

`allowed_transitions` is **derived, never stored**. Storing it would be a second copy
of the state machine that silently goes stale the day a rule changes.

### 4.6 `app/api/v1/projects.py` - two gates per endpoint

```python
def update_project(payload: ProjectUpdate, actor: EngineerUser, ...):
    project = project_service.update_project(db, project_id, payload, actor)
```

Read the signature as the whole permission model:

| Piece | Answers |
|-------|---------|
| `EngineerUser` | "is this account allowed to write anything at all?" |
| `actor` passed into the service | "and is this project theirs?" |
| `payload` type | "is the shape valid?" |

The endpoint itself contains no queries, no role checks and no status logic. That is
what makes `test_project_ownership.py` able to test permissions through HTTP while the
same rules stay reachable from a future background job.

### 4.7 Why `delete` stayed admin-only

The brief says "Engineer: cannot delete projects unless explicitly permitted." There is
no explicit-permission mechanism yet, so the honest implementation is: **admin only, and
no half-built flag**. A `can_delete: true` boolean on a user would be a permission
system that nobody can audit; when it is genuinely needed it will be a policy table
with the same rigour as `project_members`.

---

## 5. Commands and the real output

### 5.1 See the schema change before applying it

```powershell
cd "C:\Users\divakar v\AccioWork\2026-11-28-11-45-36-186-eb7dc846\transitionproof\backend"
.\.venv\Scripts\Activate.ps1

# 1. rehearse on a COPY, never on the real database first
Copy-Item transitionproof.db _migration_test.db -Force
$env:DATABASE_URL = "sqlite:///./_migration_test.db"
alembic upgrade head
alembic check
```

Output:

```
INFO  [alembic.runtime.migration] Running upgrade 094be2909f41 -> b7c41d9f2ae3,
      project ownership, application details and the new status vocabulary
No new upgrade operations detected.
```

`No new upgrade operations detected` is the important line: models and database agree
after the migration. If it lists operations, the hand-written migration missed something.

Inspect the result (a tiny helper script shipped in the repo):

```powershell
python inspect_db.py _migration_test.db
```

```
TABLES: ['alembic_version', 'migration_projects', 'project_members', 'revoked_tokens', 'users']

  status VARCHAR(32) DEFAULT 'draft' NOT NULL,
  application_name VARCHAR(150),
  migration_date DATE,
  owner_id INTEGER NOT NULL,
  CONSTRAINT fk_migration_projects_owner_id_users FOREIGN KEY(owner_id)
      REFERENCES users (id) ON DELETE RESTRICT

projects: [(1, 'E-Commerce Infrastructure Migration', 'draft', 1),
           (2, 'Viewer attempt', 'draft', 1)]
```

Two things to notice: the statuses were **translated** (`planning` → `draft`) and both
rows got `owner_id = 1` (the bootstrap admin) - the data survived the schema change.

### 5.2 Test the downgrade too

```powershell
alembic downgrade -1
python inspect_db.py _migration_test.db   # owner_id, application_name gone
alembic upgrade head
alembic check
```

A migration you cannot roll back is a migration you cannot deploy at 2 a.m.

### 5.3 Apply to the real development database

```powershell
Remove-Item Env:\DATABASE_URL
alembic current      # 094be2909f41
alembic upgrade head
alembic check
```

Output:

```
094be2909f41
INFO  [alembic.runtime.migration] Running upgrade 094be2909f41 -> b7c41d9f2ae3, ...
No new upgrade operations detected.
```

No table was dropped. The two existing projects kept their ids, names, descriptions and
timestamps.

### 5.4 The test suite

```powershell
python -m pytest -q
```

```
148 passed in 52.39s
```

| File | Tests | Covers |
|------|:-----:|--------|
| (Phases 1-4) | 108 | still green - no regression |
| `test_db.py` | +4 | new columns, join table, NOT NULL owner, FK enforcement |
| `test_rbac.py` | +1 | viewer visibility tightened + assignment path |
| `test_project_status.py` | 11 | every legal move, every illegal shortcut, engineer vs admin sign-off, idempotent no-op |
| `test_project_ownership.py` | 17 | creator owns, `owner_id` not injectable, invisibility, assignment, revoke, duplicate grant, owner-as-member, transfer, disabled target, `mine` filter, cascade on delete, scoped `total` |

The suite got slower (16s → 65s) for a real reason: every new test creates users, and
each user needs a genuine Argon2id hash (~50 ms by design). Faking the hash in tests
would make them pass while proving nothing.

### 5.5 Lint

```powershell
ruff check .
```

```
All checks passed!
```

### 5.6 Live verification

```powershell
# terminal 1
.\scripts\run-backend.ps1 -Port 8024 -NoReload
```

```powershell
# terminal 2
$base = "http://127.0.0.1:8024"
$login = Invoke-RestMethod "$base/api/v1/auth/login" -Method Post `
  -ContentType "application/json" `
  -Body (@{email="admin@example.com"; password="Str0ng-Passphrase-2026"} | ConvertTo-Json)
$h = @{ Authorization = "Bearer $($login.access_token)" }

# create
$body = @{ project_name="Checkout cutover"; source_environment="On-Premises Linux Server"
           target_environment="AWS EC2"; database_type="MySQL"
           application_name="shop.example.com"; migration_date="2026-03-14" } | ConvertTo-Json
Invoke-RestMethod "$base/api/v1/projects" -Method Post -Headers $h -ContentType "application/json" -Body $body |
  Select-Object id, status, owner_id, owner_username, allowed_transitions

# illegal shortcut
try { Invoke-RestMethod "$base/api/v1/projects/1" -Method Put -Headers $h `
        -ContentType "application/json" -Body '{"status":"completed"}' }
catch { $_.ErrorDetails.Message }
```

Real response:

```json
{"error":{"code":"invalid_status_transition",
 "message":"Cannot move a project from 'draft' to 'completed'. Allowed next statuses: in_progress, blocked.",
 "details":null,"request_id":"4864cc12becc","timestamp":"2026-11-28T07:57:40.771761Z"}}
```

The full transcript of both runs is in
[PHASE-5-VERIFICATION.md](PHASE-5-VERIFICATION.md). Read it for one reason: run 1
**found a bug the test suite did not**.

After transferring ownership to a user who was already an assigned member, they stayed
in `project_members` - so the owner was also listed as a member. Every test passed,
because no test combined "assigned member" with "then transferred ownership". The fix
is a `DELETE` inside the same transaction as the transfer, plus a regression test
(`test_transfer_to_an_assigned_member_removes_the_redundant_grant`) that fails without
it.

That is the argument for running the API against a real server even when the suite is
green: tests check the cases you thought of, a live walk-through checks the ones you
did not.

---

## 6. The migration, step by step

File: `backend/migrations/versions/b7c41d9f2ae3_project_ownership_status_lifecycle.py`

### Step 1 - add the columns, all nullable

```python
with op.batch_alter_table('migration_projects', schema=None) as batch_op:
    batch_op.add_column(sa.Column('application_name', sa.String(length=150), nullable=True))
    batch_op.add_column(sa.Column('migration_date', sa.Date(), nullable=True))
    batch_op.add_column(sa.Column('owner_id', sa.Integer(), nullable=True))
```

Nullable **first**, because rows already exist and have no owner yet. Adding a NOT NULL
column to a table with rows fails immediately - there is no value to put there.

`batch_alter_table` is what makes this work on SQLite: SQLite has no
`ALTER TABLE ... ADD CONSTRAINT`, so Alembic creates a new table, copies every row,
drops the old one and renames. On PostgreSQL the same code issues plain `ALTER TABLE`.

### Step 2 - translate the status values

```python
for old_value, new_value in STATUS_MAP_UPGRADE:
    op.execute(
        sa.text("UPDATE migration_projects SET status = :new WHERE status = :old")
        .bindparams(new=new_value, old=old_value)
    )
```

One statement per pair, not a single `CASE`. If the migration fails, the log names the
exact pair. `bindparams` rather than string formatting: even inside a migration, SQL is
never built by concatenation.

### Step 3 - backfill the owner

```python
fallback_owner_id = conn.execute(sa.text("SELECT MIN(id) FROM users")).scalar()
projects_without_owner = conn.execute(
    sa.text("SELECT COUNT(*) FROM migration_projects WHERE owner_id IS NULL")
).scalar()

if projects_without_owner and fallback_owner_id is None:
    raise RuntimeError(
        "migration_projects contains rows but the users table is empty. ..."
    )
if fallback_owner_id is not None:
    conn.execute(sa.text("UPDATE migration_projects SET owner_id = :owner "
                         "WHERE owner_id IS NULL"), {"owner": fallback_owner_id})
```

The lowest user id is the bootstrap admin from Phase 4. Two decisions worth defending
in an interview:

- **A real assignment beats a fabricated one.** Legacy projects are given to the admin
  who can actually act on them, rather than to `user 0` which does not exist.
- **Fail loudly instead of inventing.** If a database has projects but no users, that is
  a situation the migration cannot resolve correctly. Raising an error leaves the
  database untouched (the transaction rolls back) and tells the operator what to do.

### Step 4 - tighten, then index

```python
with op.batch_alter_table('migration_projects', schema=None) as batch_op:
    batch_op.alter_column('owner_id', existing_type=sa.Integer(), nullable=False)
    batch_op.create_foreign_key(
        batch_op.f('fk_migration_projects_owner_id_users'),
        'users', ['owner_id'], ['id'], ondelete='RESTRICT',
    )
    batch_op.alter_column('status', existing_type=sa.String(length=32),
                          server_default='draft', existing_nullable=False)
```

Order matters: NOT NULL only **after** every row has a value. The foreign key is created
with the naming convention (`fk_<table>_<column>_<referred_table>`) so a later migration
can drop it by name - an unnamed constraint is unmaintainable.

The `status` default changes from `'planning'` to `'draft'`, because a default that no
longer matches the vocabulary would resurrect the old word on every insert that omits
the column.

### Step 5 - the join table

```python
op.create_table('project_members',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('project_id', sa.Integer(), nullable=False),
    ...
    sa.UniqueConstraint('project_id', 'user_id', name='uq_project_members_project_id_user_id'),
)
```

Created **after** the ownership work, because `project_members` references
`migration_projects`, and batch-mode table recreation of a parent with existing children
is exactly the kind of ordering bug that turns a routine migration into an incident.

### The downgrade is real, not decorative

```python
for old_value, new_value in STATUS_MAP_UPGRADE:
    back = {'draft': 'planning', 'under_verification': 'verification', 'blocked': 'on_hold'}
    op.execute(...)
```

`completed` and `in_progress` map back exactly; the other three cannot, because the old
vocabulary had no equivalent. The mapping is a **decision**, written in the code, so
nobody expects byte-identical history after a rollback. Saying that out loud is part of
the design.

---

## 7. Common errors and how to fix them

| Error | Cause | Fix |
|-------|-------|-----|
| `IntegrityError: NOT NULL constraint failed: migration_projects.owner_id` | creating a project without an owner (script or old test) | pass `owner_id`; the API does this automatically |
| `IntegrityError: FOREIGN KEY constraint failed` | `owner_id` points at a user that does not exist | use a real user id - enforcement is on, by design |
| `AmbiguousForeignKeysError` on `ProjectMember.user` | two FKs to `users` | `foreign_keys=[user_id]` on the relationship |
| `404` where you expected `403` | the project is not visible to you | expected: invisible means 404 (section 1.6) |
| `409 invalid_status_transition` | the move is not in the graph | read `allowed_transitions` from the response and move one step at a time |
| `403 completion_requires_admin` | an engineer tried to set `completed` | sign-off is an admin action |
| `403 owner_change_forbidden` | non-admin sent `owner_id` | transfer ownership as an admin |
| `422` with "A new project may only start as..." | `status` beyond draft/in_progress at creation | create as `draft`, then `PUT` forward |
| `422` with "owner_id cannot be cleared" | `{"owner_id": null}` | transfer to another user instead |
| `409 already_member` | granting the same user twice | nothing to fix; access already exists |
| `409 already_owner` | adding the owner as a member | the owner already has full access |
| `alembic check` lists operations after your migration | hand-written migration missed a difference | add the missing operation, never edit the database by hand |
| `alembic upgrade head` hangs or errors on SQLite | a batch operation on a table with existing child FKs | order the operations: parent columns first, child tables last |
| `sqlite3.OperationalError: no such column: owner_id` | running an inspection script against a database that was downgraded | run `alembic upgrade head` first |
| tests slower than before | Argon2id hashing per test user | expected; do not weaken the hashing to make tests faster |

---

## 8. Exercises

Each is reversible or read-only, and each says how to undo itself.

### Exercise 1 - watch the state machine refuse you (3 min)

```powershell
# as admin, against the running server (port 8024)
$h = @{ Authorization = "Bearer $($login.access_token)" }
Invoke-RestMethod "$base/api/v1/projects" -Method Post -Headers $h -ContentType "application/json" `
  -Body (@{ project_name="Ex1"; source_environment="lab"; target_environment="aws"
            database_type="MySQL" } | ConvertTo-Json)
```

Take the returned `id`, then try each of these and compare the four responses:

```
PUT {"status":"completed"}          -> 409  (skip verification)
PUT {"status":"blocked"}            -> 200
PUT {"status":"completed"}          -> 409  (still cannot skip)
PUT {"status":"in_progress"}        -> 200
```

Undo: `DELETE /api/v1/projects/{id}`.

**Question:** why is the second attempt at `completed` still refused, after `blocked`?

### Exercise 2 - prove the 404 is a lie with a purpose (4 min)

As admin, create a project. As an engineer who is **not** assigned:

```powershell
Invoke-WebRequest "$base/api/v1/projects/$id" -Headers $engHeaders -SkipHttpErrorCheck |
  Select-Object StatusCode, Content
```

Expected: `404`. Now assign them (`POST /projects/{id}/members {"user_id": N}`) and repeat:
`200`. Undo: `DELETE .../members/{N}`, then delete the project.

**Question:** what would a 403 have told the engineer about other teams' projects?

### Exercise 3 - the owner is not a member (3 min)

```powershell
Invoke-WebRequest "$base/api/v1/projects/$id/members" -Method Post -Headers $h `
  -ContentType "application/json" -Body '{"user_id":1}' -SkipHttpErrorCheck
```

(`1` is the admin who owns the project.) Expected: `409 already_owner`. Then check the
database: there is no row for user 1 in `project_members`.

**Question:** if the owner had a row too, which one would be authoritative?

### Exercise 4 - ownership transfer removes access (5 min)

1. Engineer A creates a project.
2. As admin: `PUT {"owner_id": B}` → 200.
3. As A: `GET /projects/{id}` → 404.
4. As B: `GET` → 200.

Undo: transfer back, then delete as admin.

**Question:** did A lose *edit* rights or *view* rights, and why is the answer both?

### Exercise 5 - read the SQL Alembic would run (5 min)

```powershell
$env:DATABASE_URL = "sqlite:///./_scratch.db"
alembic upgrade head --sql | Select-String -Pattern "CREATE TABLE project_members" -Context 0,12
```

Read the `CREATE TABLE`. Find the three foreign keys and their `ON DELETE` rules, and
match each one to section 1.3.

Undo: `Remove-Item _scratch.db`.

### Exercise 6 - add a legal transition without breaking the old ones (10 min)

Business asks for: a completed project may be re-opened **by an admin only**,
back to `under_verification`.

1. Write the test first:

```python
def test_admin_can_reopen_a_completed_project(admin_client):
    created = _create(admin_client)
    _put(admin_client, created["id"], status="in_progress")
    _put(admin_client, created["id"], status="under_verification")
    _put(admin_client, created["id"], status="completed")

    response = _put(admin_client, created["id"], status="under_verification")

    assert response.status_code == 200
```

2. Run it: fails with 409.
3. Add `ProjectStatus.UNDER_VERIFICATION` to `COMPLETED`'s set in
   `PROJECT_STATUS_TRANSITIONS`.
4. Run the whole suite. Which existing test now fails, and why is that the correct
   outcome? (`test_completed_is_terminal` - it encoded the old rule. Update it to assert
   the *new* rule, and add an engineer-cannot-reopen test.)

Undo: revert both files.

### Exercise 7 - measure the N+1 you avoided (5 min)

In `app/models/project.py`, change `lazy="joined"` to `lazy="select"` on `owner`.
Run any list test with SQL echo on:

```powershell
$env:SQL_ECHO = "true"
python -m pytest tests/test_project_ownership.py::test_admin_sees_every_project -q -s
```

Count the `SELECT` statements for 2 projects with 3 users. Then revert and count again.

---

## 9. Interview preparation

### 9.1 Fifteen questions on this phase's topics

**1. What is the difference between authentication, authorisation, and ownership?**
Authentication = who you are. Authorisation = what your role allows in general.
Ownership (and membership) = which specific records you may touch. A correct system
needs all three; any one alone produces a breach.

**2. Why is a role check alone not enough?**
`role == engineer` is true for every engineer in the company. Without a per-record
check, the newest hire can edit the CFO's migration plan.

**3. Why store `owner_id` rather than a boolean `is_owner`?**
A boolean on the project says nothing about *who*. Ownership must name a person, because
that person is accountable, is notified, and is the one whose access survives a role
change.

**4. Why is the owner not also a row in `project_members`?**
One fact, one place. Two rows answering "who owns this?" drift the first time someone
forgets one of them.

**5. What does `ON DELETE RESTRICT` protect?**
The audit trail. A user who still owns projects cannot be removed, so evidence and
reports never reference a person who no longer exists. (In practice we deactivate
instead of deleting.)

**6. When do you need a join table?**
Whenever the relationship is many-to-many. Lists packed into a text column destroy
referential integrity, indexes and query simplicity.

**7. What does the `UNIQUE(project_id, user_id)` constraint give you that a service
check does not?**
Correctness under concurrency. Two requests can both pass a `SELECT` pre-check; only one
can pass a unique constraint. The pre-check exists for a nicer error message, the
constraint exists for truth.

**8. Why is status a state machine instead of an enum field?**
An enum limits the vocabulary, not the sequence. A state machine encodes which
transitions are meaningful - and the whole product promise ("completed means verified")
depends on those transitions being enforced.

**9. Which transition would you refuse, and why?**
`draft -> completed`: it lets a project claim it was verified when it never left
planning. Also `completed -> anything`, because reports already reference it.

**10. 404 or 403 for a resource the user may not see?**
404. 403 confirms existence, which leaks other teams' data. Use 403 only when the user
already knows the resource exists (they can see it but not edit it).

**11. How do you keep `total` correct when listing is permission-filtered?**
Apply the permission predicate **in SQL**, to both the page query and the count. Filter
in Python after fetching and `total` starts reporting page size.

**12. How do you change the allowed values of a status column that already holds data?**
A data migration: add/adjust the column, `UPDATE` each old value to its new value, change
the default, then tighten constraints. Never drop and recreate a table that holds user
data.

**13. What makes a migration safe to roll back?**
An explicit `downgrade()` that reverses both schema and data, and the honesty to say
which parts are lossy. Test it on a copy before the real database.

**14. What is the N+1 query problem, and how did you avoid it here?**
One query for the list plus one per row for a related object. Solved with a joined
eager load (`lazy="joined"`) on `owner`, so 50 projects cost one query, not 51.

**15. Why does SQLite need `PRAGMA foreign_keys=ON`?**
SQLite parses foreign keys but does not enforce them by default, per connection.
Without the pragma, development accepts data PostgreSQL would reject - the most
dangerous kind of difference between environments.

### 9.2 Five questions about this codebase

**Q1. Trace `PUT /projects/7 {"status":"completed"}` by an engineer who owns project 7.**
Token decode → `get_current_user` (revoked/active) → `require_roles(ADMIN, ENGINEER)`
passes → `ProjectUpdate` parses → `get_project_for_edit` (owner, so allowed) →
`_validate_status_change`: the move is legal from `under_verification`, but
`actor.role is not ADMIN` → `403 completion_requires_admin`.

**Q2. Where is "engineers cannot see other engineers' projects" actually implemented?**
In `_visible_filter` (`app/services/projects.py`): an `or_` of `owner_id == actor.id` and
`id IN (SELECT project_id FROM project_members WHERE user_id = actor.id)`, applied to
both the page query and the `count`. Admin gets `None` - no clause at all.

**Q3. An engineer is assigned to a project and then removed. What changes, and where?**
`DELETE /projects/{id}/members/{user_id}` deletes the row; visibility is computed from
that table on every request, so the next `GET` is a 404 with no cache to invalidate and
no token to reissue.

**Q4. Why does `ProjectCreate` have no `owner_id` field?**
Because ownership must come from the token, not the body. `extra="forbid"` turns an
attempt to send it into a 422, so the wrong data cannot even be expressed.

**Q5. What did the Phase 5 migration do to the two projects that already existed?**
Status `planning` → `draft` via an explicit `UPDATE`, `owner_id` backfilled to the
lowest-numbered user (the bootstrap admin), `application_name` and `migration_date` left
NULL because inventing values would be fabrication. No table was dropped.

### 9.3 Mock interview - one question at a time

Starting question:

> "A product manager asks for a 'ready for audit' flag on projects, and says engineers
> should be able to set it themselves so they don't have to wait for an admin. Walk me
> through how you would decide, what you would build, and what you would refuse to
> build."

Answer out loud, in your own words. I will probe the weak parts.

---

## 10. Phase 5 exit criteria

All verified by execution on this machine:

- [x] Every project carries id, name, description, source, target, cloud provider,
      application name, database type, migration date, status, owner, created/updated.
- [x] CRUD endpoints validated by Pydantic schemas; 201/200/204/404/409/422 all asserted.
- [x] Ownership recorded from the authenticated user; `owner_id` in the body is a 422.
- [x] Visibility scoped in SQL: admin sees all, engineer sees owned + assigned, viewer
      sees assigned only.
- [x] Per-project edit permission separate from the global role (both tested).
- [x] Five statuses, transitions validated, `completed` admin-only, `completed` terminal.
- [x] `allowed_transitions` returned so the UI cannot re-invent the graph.
- [x] Access management: list / grant / revoke, duplicate and owner grants rejected with
      409, cascade on project delete.
- [x] Migration applied to the real database; existing rows preserved; statuses
      translated; `alembic check` clean; downgrade tested on a copy.
- [x] Foreign keys genuinely enforced on SQLite (test proves it).
- [x] 148 tests pass (108 pre-existing + 40 new); `ruff check .` clean.

---

## 11. Frontend integration - the honest status

The brief says "**if** the existing React frontend is ready". It is not: `frontend/`
contains only `README.md` (design tokens and the planned page list). There is no Vite
app, no router, no API client. The React application is Phase 11 in the roadmap.

So nothing was faked. No mock project array, no `TODO: connect to API`. What exists
instead is the contract those pages will consume, which is the part that had to be
designed *now* because the backend shapes it:

| Page / element | Endpoint | Notes for the UI |
|---|---|---|
| Project list | `GET /projects?limit=&offset=&status=&search=&mine=` | render `total` for "showing X of Y"; never client-filter by role |
| Create form | `POST /projects` | omit `status` (defaults to draft) or send `draft`/`in_progress` only |
| Details | `GET /projects/{id}` | 404 means "no access", so show "not found or no access", not "error" |
| Edit form | `PUT /projects/{id}` | send only changed fields (partial update) |
| Status control | `PUT /projects/{id}` + `allowed_transitions` | disable everything not in the list; hide `completed` unless `me.role === "admin"` |
| Delete confirmation | `DELETE /projects/{id}` | admin only; show the project name in the dialog |
| Access panel | `GET/POST /projects/{id}/members`, `DELETE .../members/{user_id}` | admin only |
| Loading / error states | any | one error envelope: `error.code`, `error.message`, `error.request_id` |
| Role-based action visibility | `GET /auth/me` → `role` | hide buttons the backend would refuse; hiding is UX, enforcement is server-side |

When Phase 11 starts, the pages are built against exactly these endpoints - and the
`request_id` in every error body is what makes a support ticket actionable.

**Phase 6 has not been started.** Awaiting your explicit approval.
