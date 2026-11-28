# Phase 6 - Evidence Upload and Storage Management

Beginner guide: Kannada + English, one concept at a time, with the real commands and the
real output.

Read this next to two files:

| File | What it holds |
|------|---------------|
| `docs/PHASE-6-VERIFICATION.md` | the raw live transcripts (server responses, byte comparisons) |
| this file | the *why*, the code, the commands, the interview answers |

Every claim about tests on this page comes from an executed run. The last one was:

```
209 passed in 86.78s (0:01:26)
All checks passed!                    <- ruff check .
No new upgrade operations detected.   <- alembic check
```

---

## 0. What Phase 6 delivers

| # | Deliverable | Where |
|---|-------------|-------|
| 1 | `evidence` table with 12 fields, 2 foreign keys, 2 unique constraints, 5 indexes | `app/models/evidence.py`, `migrations/versions/dc4239208469_evidence_table.py` |
| 2 | 10 evidence categories as a closed enum | `app/core/enums.py` (`EvidenceCategory`) |
| 3 | File validation: extension, declared MIME, real signature bytes, ZIP contents, JSON parse | `app/services/file_validation.py` |
| 4 | Storage abstraction with a local backend, S3-shaped contract | `app/services/storage.py` |
| 5 | 7-step upload pipeline that keeps the database and the disk in agreement | `app/services/evidence.py` |
| 6 | 6 authenticated endpoints | `app/api/v1/evidence.py` |
| 7 | Response schema that never leaks `storage_key`; update schema that rejects every immutable field | `app/schemas/evidence.py` |
| 8 | 3 new error types (`invalid_file` 422, `file_too_large` 413, `storage_unavailable` 503) | `app/core/errors.py` |
| 9 | 61 automated tests for evidence; 209 in the whole suite | `tests/test_evidence.py` |
| 10 | Two live verification runs | `docs/PHASE-6-VERIFICATION.md` |

**Not delivered, and not pretended:** the React UI. `frontend/` contains only `README.md`
in this phase too. Section 11 states exactly what a page will call.

---

## 1. The sixteen concepts

### 1.1 What is a file upload?

A file upload is an HTTP request whose body is the file's **bytes**, not JSON. Three things
travel with it: the bytes, a **filename** (chosen by the client), and a **Content-Type**
(also chosen by the client).

That is the whole reason this phase is mostly defensive code: two of the three things in an
upload are chosen by whoever is uploading.

```
POST /api/v1/projects/3/evidence
Content-Type: multipart/form-data; boundary=...
<binary body>
```

**KANNADA:** ಫೈಲ್ upload ಎಂದರೆ HTTP request ನ body ನಲ್ಲಿ JSON ಬದಲು ಫೈಲ್‌ನ ಬೈಟ್‌ಗಳು
ಹೋಗುತ್ತವೆ. ಜೊತೆಗೆ client ಕೊಡುವ ಹೆಸರು ಮತ್ತು Content-Type ಬರುತ್ತವೆ - ಎರಡೂ client
ಆಯ್ಕೆ ಮಾಡುವುದು, ಹಾಗಾಗಿ ನಂಬಬಾರದು.

### 1.2 What is `multipart/form-data`?

A `Content-Type` for bodies that contain several *parts* - usually a file plus some text
fields. Each part has its own headers (`name`, `filename`, `Content-Type`) and the parts are
separated by a random **boundary** string that the client picks and declares:

```
--XyZ123
Content-Disposition: form-data; name="category"

source_infrastructure
--XyZ123
Content-Disposition: form-data; name="file"; filename="inventory.pdf"
Content-Type: application/pdf

%PDF-1.7 ...bytes... --XyZ123--
```

Why not send the file as base64 inside JSON? Base64 inflates the payload by ~33%, and a
JSON parser must hold the whole thing in memory before it can do anything. Multipart can be
streamed: read one part at a time, never hold the file.

**KANNADA:** ಒಂದೇ request ನಲ್ಲಿ ಫೈಲ್ + text fields ಕಳುಹಿಸಲು multipart/form-data ಬಳಸುತ್ತೇವೆ.
ಪ್ರತಿ ಭಾಗಕ್ಕೂ ತನ್ನ header ಇರುತ್ತದೆ. ಇದನ್ನು stream ಮಾಡಬಹುದು - ಪೂರ್ತಿ ಫೈಲ್ memory ಗೆ
ತುಂಬಿಸಬೇಕಿಲ್ಲ.

### 1.3 How does React upload a file to FastAPI?

The browser API is `FormData`. In FastAPI the matching parameter is `UploadFile`.

```tsx
// React side (this is what Phase 11/12 will do - the file element is not built yet)
const form = new FormData();
form.append("file", selectedFile);          // a File from <input type="file">
form.append("category", "source_infrastructure");
form.append("description", "vmware export");

await api.post(`/projects/${projectId}/evidence`, form, {
  headers: { Authorization: `Bearer ${token}` }, // do NOT set Content-Type by hand
});
```

Two rules that save an afternoon of debugging:

1. **Never set `Content-Type` yourself.** `FormData` makes the browser add
   `multipart/form-data; boundary=...`. If you set it manually you drop the boundary and
   the server cannot parse the body.
2. `UploadFile` gives you `.file` (a real file-like object), `.filename`, `.content_type`,
   `.size`. We pass `.file` to the service so the bytes are streamed, not read into memory.

**KANNADA:** Browser ನಲ್ಲಿ `FormData` ಮೇಲೆ `append` ಮಾಡಿ ಕಳುಹಿಸುತ್ತೇವೆ. Content-Type
ನಾವು set ಮಾಡಬಾರದು - browser ತಾನೇ boundary ಸಹಿತ ಹಾಕುತ್ತದೆ.

### 1.4 What is a MIME type?

A label for "what kind of data is this", in the form `type/subtype`:
`application/pdf`, `image/png`, `text/csv`, `application/zip`, `application/json`.

Two important facts:

- It is a **claim**, not a property of the bytes. Any client can send any label.
- `application/octet-stream` means **"bytes, type unspecified"**. It is not a claim at all.
  PowerShell's `Invoke-WebRequest -Form` and `curl -F` send it for *every* file.

That second fact broke this project for real. See §6, error 1.

**KANNADA:** MIME type ಎಂದರೆ `type/subtype` ರೂಪದ label. ಇದು client ನ *ಹೇಳಿಕೆ* ಮಾತ್ರ.
`application/octet-stream` ಎಂದರೆ "ಪ್ರಕಾರ ಗೊತ್ತಿಲ್ಲ" - ಅದು ಸುಳ್ಳಲ್ಲ, ಹಾಗಾಗಿ ನಾವು ಅದನ್ನು
"client ಹೇಳಲಿಲ್ಲ" ಎಂದು ಪರಿಗಣಿಸುತ್ತೇವೆ.

### 1.5 What is file validation?

Deciding *before storing* whether an upload is acceptable. Not one check - three, because
each catches what the others miss:

| Check | Catches | Bypassed by |
|-------|---------|-------------|
| extension allow-list | a type we never accept (`.exe`, `.sh`) | renaming `evil.exe` to `evil.pdf` |
| declared MIME vs extension | a mislabelled upload, and an honest mistake | a client that lies consistently |
| **real signature bytes** | the renamed executable - bytes cannot lie | nothing (the bytes are the file) |

Plus two type-specific checks: what is *inside* a ZIP (member paths, member types, total
uncompressed size) and whether a JSON file actually parses.

```python
FILE_TYPES[".pdf"] = FileTypeSpec(
    extension=".pdf",
    canonical_mime="application/pdf",
    accepted_claims=_claims("application/pdf"),
    magic=(b"%PDF-",),          # the first bytes of every real PDF
)
```

**KANNADA:** ಫೈಲ್ ಒಳಗೆ ಬರುವ ಮೊದಲು ಮೂರು ಪರಿಶೀಲನೆ: extension ಸರಿಯೇ, client ಹೇಳುವ MIME
ಹೊಂದುತ್ತದೆಯೇ, ಮತ್ತು ನಿಜವಾದ ಮೊದಲ ಬೈಟ್‌ಗಳು (signature) ಹೊಂದುತ್ತವೆಯೇ. ಮೊದಲ ಎರಡನ್ನು
ಮೋಸ ಮಾಡಬಹುದು; ಬೈಟ್‌ಗಳನ್ನು ಮೋಸ ಮಾಡಲು ಆಗುವುದಿಲ್ಲ.

### 1.6 What is SHA-256?

A hash function: any input → a fixed 64-character hexadecimal fingerprint. Same bytes always
give the same fingerprint; one changed byte gives a completely different one; you cannot go
back from the fingerprint to the file.

Why it is used here, three separate reasons:

1. **Duplicate detection** - the same bytes re-uploaded produce the same checksum, so the
   second upload is refused even if the filename changed.
2. **Provenance for reports** - a later report can state which exact file it was based on.
3. **Integrity** - download the file tomorrow, hash it, compare: if it differs, the stored
   bytes changed.

It is computed **while streaming to disk**, so the file is read exactly once:

```python
digest = hashlib.sha256()
while chunk := stream.read(CHUNK_SIZE):
    digest.update(chunk)
    destination.write(chunk)
```

> SHA-256 is **not** used for passwords. It is fast on purpose, which is exactly wrong for a
> password. Passwords use Argon2id (Phase 4). Different problem, different tool.

**KANNADA:** SHA-256 ಎಂದರೆ ಫೈಲ್‌ನ ಬೆರಳಚ್ಚು (fingerprint) - 64 ಅಕ್ಷರ. ಒಂದು ಬೈಟ್ ಬದಲಾದರೂ
ಸಂಪೂರ್ಣ ಬದಲಾಗುತ್ತದೆ. ಇಲ್ಲಿ duplicate ಪತ್ತೆ, report ನ ಸಾಕ್ಷಿ, ಮತ್ತು integrity ಗೆ ಬಳಸುತ್ತೇವೆ.
Password ಗೆ ಇದನ್ನು ಬಳಸುವುದಿಲ್ಲ (ಅದಕ್ಕೆ Argon2id).

### 1.7 What is file storage, and why not put bytes in the database?

**File storage** is the place the actual bytes live. This project keeps **metadata in the
database** and **bytes in storage**, one row per file:

```
evidence row:  file_name, file_type, file_size, checksum, storage_key -> "3/9f3c....pdf"
disk:          backend/storage/evidence/3/9f3c....pdf
```

Why not a `BLOB` column? Because a database is excellent at rows, indexes, joins and
transactions, and poor at multi-megabyte binaries: every backup grows, every `SELECT *` reads
more than you wanted, and streaming a blob out is awkward. Object storage is the opposite.
So each store does what it is good at, and `storage_key` is the single pointer between them.

**KANNADA:** Database ನಲ್ಲಿ ಫೈಲ್‌ನ ವಿವರ (ಹೆಸರು, ಗಾತ್ರ, ಪ್ರಕಾರ, checksum) ಮತ್ತು disk ನಲ್ಲಿ
ನಿಜವಾದ ಬೈಟ್‌ಗಳು. ದೊಡ್ಡ binary ಫೈಲ್‌ಗಳನ್ನು database ನಲ್ಲಿ ಇಡುವುದು backup ಮತ್ತು query
ಎರಡನ್ನೂ ನಿಧಾನ ಮಾಡುತ್ತದೆ.

### 1.8 What is local storage?

Bytes on the same machine as the application, under a folder the web server never serves:

```
backend/storage/evidence/<project_id>/<random-uuid><extension>
```

The layout earns its keep:

- `project_id` in the path is for **humans and disk accounting**, not for security. Every
  access is authorised in the database before a path is touched.
- the filename on disk is a **UUID**. The user's name never becomes part of a path, so no
  filename can influence where bytes land. Path traversal is impossible by construction,
  and `_resolve()` still refuses `..` as a second line of defence.

**KANNADA:** Local storage ಎಂದರೆ ಅದೇ machine ನ ಒಂದು folder. ಹೆಸರು random UUID - ಬಳಕೆದಾರರ
ಹೆಸರು ಎಂದಿಗೂ path ನ ಭಾಗವಾಗುವುದಿಲ್ಲ. ಹಾಗಾಗಿ `../../etc/passwd` ನಂತಹ ಹೆಸರು ಏನೂ ಮಾಡಲಾರದು.
### 1.9 What is AWS S3, and why design for it now?

**S3** (Simple Storage Service) is AWS's object store: you `PUT` bytes under a *key*, you
`GET` them back, you `DELETE` them. There are no folders - `evidence/3/x.pdf` is just a
string that contains slashes. Access is controlled by IAM, bucket policy, and short-lived
presigned URLs.

The point for Phase 6 is not S3 itself (that is Phase 15). The point is that **S3 has no
`Path`**. If the evidence service had called `open(settings.storage_dir / key, "wb")`, adding
S3 later would mean editing the service, the router, the tests and the deployment. So the
contract has no filesystem types in it:

```python
class StorageBackend(Protocol):
    def save(self, stream, *, project_id, extension, max_bytes) -> StoredObject: ...
    def iter_chunks(self, key: str) -> Iterator[bytes]: ...   # bytes, not a path
    def exists(self, key: str) -> bool: ...
    def delete(self, key: str) -> bool: ...
```

When S3 arrives, `get_storage()` grows two lines and nothing else changes:

```python
if settings.storage_backend == "s3":
    return S3Storage(bucket=settings.s3_bucket, region=settings.aws_region)
return LocalFileStorage(settings.absolute_storage_dir)
```

**KANNADA:** S3 ಎಂದರೆ AWS ನ object storage - key ಕೊಟ್ಟು ಬೈಟ್ ಇಡುತ್ತೇವೆ, ಪಡೆಯುತ್ತೇವೆ.
ಅಲ್ಲಿ folder ಎಂಬುದಿಲ್ಲ. ಹಾಗಾಗಿ ನಮ್ಮ storage contract ನಲ್ಲಿ `Path` ಇಲ್ಲ, ಬೈಟ್‌ಗಳ stream ಮಾತ್ರ.
ನಾಳೆ S3 ಸೇರಿಸಲು `get_storage()` ಒಂದೇ ಫಂಕ್ಷನ್ ಬದಲಿಸಿದರೆ ಸಾಕು.

### 1.10 What is a foreign key?

A column whose values must exist in another table's primary key. It is a **database-level**
promise, not a convention:

```python
project_id  -> migration_projects.id   ondelete="CASCADE"
uploaded_by -> users.id                ondelete="RESTRICT"
```

Two different answers to "what happens when the parent is deleted":

| Rule | Meaning here |
|------|--------------|
| `CASCADE` | delete a project → its evidence rows go with it (evidence without a project is meaningless) |
| `RESTRICT` | a user who has uploaded evidence cannot be deleted, so the audit trail always names a real person |

A subtlety that bit this project once: **SQLite ignores foreign keys unless
`PRAGMA foreign_keys=ON`** is set per connection. `app/db/session.py` sets it on the `Engine`
class, so every connection - including per-test engines - enforces them exactly as
PostgreSQL would.

**KANNADA:** Foreign key ಎಂದರೆ "ಈ ಬೆಲೆ ಇನ್ನೊಂದು table ನಲ್ಲಿ ಇರಲೇಬೇಕು" ಎಂಬ database ನಿಯಮ.
Project ಅಳಿಸಿದರೆ evidence ಸಹ ಹೋಗುತ್ತದೆ (CASCADE); evidence ಇರುವ user ಅನ್ನು ಅಳಿಸಲು
ಆಗುವುದಿಲ್ಲ (RESTRICT). SQLite ನಲ್ಲಿ ಇದು default ಆಗಿ ಕೆಲಸ ಮಾಡುವುದಿಲ್ಲ - PRAGMA ಬೇಕು.

### 1.11 What is a database relationship?

How two tables are connected, expressed in SQLAlchemy so Python can walk the link:

```python
# models/evidence.py
project:  Mapped[MigrationProject] = relationship(back_populates="evidence")
uploader: Mapped[User] = relationship("User", foreign_keys=[uploaded_by], lazy="joined")

# models/project.py
evidence: Mapped[list["Evidence"]] = relationship(
    back_populates="project", cascade="all, delete-orphan"
)
```

Cardinality here: one project → many evidence rows; one user → many evidence rows. The row
is the "many" side, so it holds the two foreign keys.

`lazy="joined"` matters for performance. The list endpoint returns `uploaded_by_username`, so
without it, showing 50 files would fire 50 extra `SELECT`s for 50 usernames - the **N+1
query problem**. A join makes it one statement.

**KANNADA:** Relationship ಎಂದರೆ ಎರಡು table ಗಳ ನಡುವಿನ ಸಂಬಂಧ. ಇಲ್ಲಿ ಒಂದು project ಗೆ ಅನೇಕ
evidence, ಒಬ್ಬ user ಗೆ ಅನೇಕ evidence. `lazy="joined"` ಇಲ್ಲದಿದ್ದರೆ ಪ್ರತಿ ಸಾಲಿಗೂ ಒಂದು
ಹೆಚ್ಚುವರಿ query ಹೋಗುತ್ತದೆ (N+1 ಸಮಸ್ಯೆ).

### 1.12 What is JWT authentication?

A **JWT** (JSON Web Token) is a signed token the server issues after login. It has three
dot-separated parts: header, payload (`sub`, `role`, `jti`, `iat`, `exp`, `iss`, `aud`), and
signature. The server can verify the signature without storing a session.

```
Authorization: Bearer eyJhbGciOiJIUzI1NiIs...
```

For Phase 6, every endpoint takes `CurrentUser`, `EngineerUser` or `AdminUser`, so an
unauthenticated request never reaches the service. The live run confirms it: anonymous
`GET`, `GET /download` and `GET /list` all returned **401**.

One deliberate detail: the **role inside the token is not trusted**. The dependency re-reads
the user from the database on every request (ADR-010), so demoting someone takes effect
immediately instead of when their token expires.

**KANNADA:** JWT ಎಂದರೆ login ಆದ ಮೇಲೆ ಸಿಗುವ signed token. ಪ್ರತಿ request ಗೆ
`Authorization: Bearer ...` header ಹೋಗುತ್ತದೆ. Token ಒಳಗಿನ role ಅನ್ನು ನಂಬುವುದಿಲ್ಲ -
ಪ್ರತಿ ಸಲ database ನಿಂದ ಓದುತ್ತೇವೆ.

### 1.13 What is RBAC?

**Role-Based Access Control**: permissions attached to roles (ADMIN / ENGINEER / VIEWER)
instead of to individuals. This project has two dimensions, and Phase 6 reuses both rather
than inventing a third:

```
effective permission = global role  AND  project access (owner or member)
```

| Action | VIEWER | ENGINEER | ADMIN |
|--------|:------:|:--------:|:-----:|
| list / details / download | assigned | owned + assigned | any |
| upload | - | owned + assigned | any |
| edit metadata | - | **own uploads only** | any |
| delete | - | - | yes |

"Engineer may edit their own upload" is not a role rule, it is a *row* rule, so it lives in
the service (`_require_metadata_editor`), not in a dependency.

**KANNADA:** RBAC ಎಂದರೆ role ಗೆ ಅನುಮತಿ ಕೊಡುವುದು. ಇಲ್ಲಿ ಎರಡು ಆಯಾಮ: ಜಾಗತಿಕ role ಮತ್ತು
project ಪ್ರವೇಶ. ಎರಡೂ ಇದ್ದರೆ ಮಾತ್ರ ಕೆಲಸ ನಡೆಯುತ್ತದೆ. Engineer ತಾನು upload ಮಾಡಿದ ಫೈಲ್
ಮಾತ್ರ edit ಮಾಡಬಹುದು.

### 1.14 What is IDOR?

**Insecure Direct Object Reference**: an endpoint that accepts an id and returns the object
without checking whether *this* caller may see it. `GET /api/v1/evidence/17` with no
authorisation is a textbook IDOR - an attacker just counts upward.

The defence is not "hide the ids", it is **authorise against the object's parent**:

```python
evidence = _evidence_or_404(db, evidence_id)          # the row exists?
if not project_service.can_view(db, evidence.project, actor):
    raise NotFoundError(f"Evidence {evidence_id} does not exist.")   # 404, not 403
```

Why `404` and not `403`? Because a `403` confirms the id exists - that is an existence
oracle, and enumerating ids becomes possible. A stranger and a non-existent id must be
indistinguishable. The live run shows exactly that:

```
stranger reads evidence by id  status=404 not_found "Evidence 1 does not exist."
stranger downloads by id       status=404
```

**KANNADA:** IDOR ಎಂದರೆ id ಬದಲಿಸಿ ಇನ್ನೊಬ್ಬರ ಮಾಹಿತಿ ಪಡೆಯುವ ದಾಳಿ. ಪರಿಹಾರ: id ಸರಿಯೇ ಎಂದು
ನೋಡುವುದಲ್ಲ, ಆ ಫೈಲ್‌ನ project ನೋಡಲು ಅನುಮತಿ ಇದೆಯೇ ಎಂದು ನೋಡುವುದು. ಇಲ್ಲದಿದ್ದರೆ 403 ಅಲ್ಲ,
404 - ಇಲ್ಲದ id ಮತ್ತು ನೋಡಲಾಗದ id ಎರಡೂ ಒಂದೇ ರೀತಿ ಕಾಣಬೇಕು.

### 1.15 What is a REST API?

A style for HTTP APIs where **URLs name resources** and **methods name actions**:

| Method + path | Meaning | Here |
|---------------|---------|------|
| `POST /projects/{id}/evidence` | create a child of a project | upload → 201 |
| `GET /projects/{id}/evidence` | read the collection | list → 200 |
| `GET /evidence/{id}` | read one | details → 200 |
| `GET /evidence/{id}/download` | read a sub-resource (the bytes) | → 200 stream |
| `PUT /evidence/{id}` | replace the editable part | metadata → 200 |
| `DELETE /evidence/{id}` | remove | → 204 |

Status codes are part of the contract: `201` created, `200` ok, `204` deleted with no body,
`404` not there / not visible, `409` conflicts with current state, `413` too large,
`422` understood but unacceptable, `503` retry later.

**KANNADA:** REST ಎಂದರೆ URL resource ಅನ್ನು ಸೂಚಿಸುತ್ತದೆ, method ಕ್ರಿಯೆಯನ್ನು ಸೂಚಿಸುತ್ತದೆ.
Status code ಕೂಡ ಒಪ್ಪಂದದ ಭಾಗ - 201 ಸೃಷ್ಟಿ, 204 ಅಳಿಸುವಿಕೆ, 404 ಸಿಗಲಿಲ್ಲ, 409 ಘರ್ಷಣೆ.

### 1.16 How does the frontend talk to the backend?

One JSON contract, one prefix (`/api/v1`), one error envelope:

```
{"error": {"code": "duplicate_evidence", "message": "...", "details": {"evidence_id": 1},
           "request_id": "3ca45a13907d", "timestamp": "..."}}
```

The single exception is upload/download: a file body cannot be JSON, so upload is
`multipart/form-data` and download is a byte stream with `Content-Disposition: attachment`.

`request_id` is the bridge that makes support possible: the user reads it off the error and
an engineer greps the log for that exact string.

**KANNADA:** Frontend ಮತ್ತು backend ನಡುವೆ ಒಂದೇ JSON ಒಪ್ಪಂದ, ಒಂದೇ error ರೂಪ. ಫೈಲ್
ವಿಷಯದಲ್ಲಿ ಮಾತ್ರ multipart (upload) ಮತ್ತು byte stream (download). `request_id` ಇದ್ದರಿಂದ
ದೋಷವನ್ನು log ನಲ್ಲಿ ಹುಡುಕಬಹುದು.

---

## 2. What happens on one upload request

```
POST /api/v1/projects/3/evidence   (multipart: file, category, description)

1. JWT + role ............ EngineerUser dependency -> 401 / 403 (role gate)
2. project visible? ...... get_project_for_view     -> 404 if invisible
3. may edit project? ..... can_edit (owner/member)  -> 403 read_only_project
4. declared size ......... > limit ?                -> 413 (fast refusal, advisory)
5. filename .............. normalise_filename       -> safe display name
6. extension + claim ..... resolve_declared_type    -> 422 blocked_extension /
                                                       unsupported_extension / mime_mismatch
7. real bytes ............ validate_signature       -> 422 signature_mismatch / not_text
8. type-specific ......... validate_archive / validate_json_document
9. stream to storage ..... save() hashes + enforces the limit while copying
                             -> 413 file_too_large, or 503 storage_unavailable
                             (the partial file is deleted in every failure path)
10. duplicate? ........... checksum already in this project
                             -> delete the new file, 409 duplicate_evidence
11. insert the row ....... UNIQUE(project_id, checksum) is the real guard
                             -> on IntegrityError: delete the file, 409
                             -> on other DB error: delete the file, 503
12. 201 with metadata, and no storage_key anywhere in the body
```

The order is the design. Expensive work happens last: **no byte is copied until every cheap
check has passed**, so a rejected upload costs a few hundred bytes of reading, not 10 MB of
disk I/O.

And the sentence that governs the whole pipeline: **two stores must agree**. There is no
transaction spanning a filesystem and a database, so every failure path is written by hand -
delete the file you just wrote if the row cannot be committed.

**KANNADA:** ಮೇಲಿನ ಕ್ರಮವೇ ವಿನ್ಯಾಸ. ಮೊದಲು ಎಲ್ಲಾ ಪರಿಶೀಲನೆ, ಕೊನೆಗೆ ಬೈಟ್ ಬರೆಯುವುದು.
ಒಂದು ಹಂತ ತಪ್ಪಿದರೂ ಈಗ ತಾನೇ ಬರೆದ ಫೈಲ್ ಅನ್ನು ಅಳಿಸುತ್ತೇವೆ - database ಸಾಲು ಮತ್ತು disk
ಎರಡೂ ಒಂದೇ ಸ್ಥಿತಿಯಲ್ಲಿ ಇರಬೇಕು.

---

## 3. File map

### New files

| File | Lines | Purpose |
|------|------:|---------|
| `backend/app/models/evidence.py` | 125 | the `evidence` table |
| `backend/app/services/file_validation.py` | 333 | decide whether an upload is acceptable |
| `backend/app/services/storage.py` | 274 | move bytes, behind an interface |
| `backend/app/services/evidence.py` | 382 | permissions, pipeline, two-store consistency |
| `backend/app/schemas/evidence.py` | 88 | what may enter, and what may leave |
| `backend/app/api/v1/evidence.py` | 228 | the 6 endpoints |
| `backend/migrations/versions/dc4239208469_evidence_table.py` | 86 | creates the table |
| `backend/tests/test_evidence.py` | ~900 | 61 tests |

### Modified files

| File | Change | Why it was safe |
|------|--------|-----------------|
| `app/core/enums.py` | added `EvidenceCategory` | additive - no existing enum touched |
| `app/core/errors.py` | added `FileValidationError`, `PayloadTooLargeError`, `StorageUnavailableError`, `HTTP_413_CONTENT_TOO_LARGE` | new classes only |
| `app/core/config.py` | `storage_dir`, `max_upload_size_mb`, `absolute_storage_dir`, `upload_limit_bytes` | new fields with defaults |
| `app/models/project.py` | `evidence` relationship | one new attribute |
| `app/models/user.py` | `evidence` relationship | one new attribute |
| `app/api/v1/router.py` | `include_router(evidence.router)` | one line |
| `app/main.py` | `evidence` tag in OpenAPI metadata | documentation only |
| `app/services/projects.py` | collects evidence `storage_key`s before deleting a project, removes files after commit | Phase 5 behaviour unchanged; verified by its own tests |
| `tests/conftest.py` | `isolated_storage` autouse fixture | test-only |
| `tests/test_db.py` | expects the `evidence` table | test-only |

Nothing was replaced. No Phase 1-5 endpoint changed its contract.

---

## 4. Code walkthrough

Read each block slowly. The comments in the source are longer than this guide, and that is
deliberate: six months from now, the comment is the only explanation that survives.

### 4.1 `app/models/evidence.py` - the row

```python
EVIDENCE_CATEGORY_TYPE = SAEnum(
    EvidenceCategory,
    name="evidence_category",
    native_enum=False,          # a VARCHAR + CHECK, not a PostgreSQL-only TYPE
    length=40,
    validate_strings=True,
    values_callable=lambda enum_class: [member.value for member in enum_class],
)
```

- `native_enum=False`: on PostgreSQL a native enum needs `ALTER TYPE` to add a value, which
  is a migration with lock implications. A `VARCHAR(40)` with the values validated in Python
  behaves the same on SQLite and PostgreSQL and is easy to extend.
- `values_callable`: without it SQLAlchemy stores the *member name* (`SOURCE_INFRASTRUCTURE`)
  instead of the *value* (`source_infrastructure`). Since the API contract is the lowercase
  value, storing the name would create two vocabularies for one idea.
- `validate_strings=True`: a value outside the enum is rejected at the Python layer before it
  reaches the database.

```python
__table_args__ = (
    UniqueConstraint("project_id", "checksum", name="uq_evidence_project_id_checksum"),
    Index("ix_evidence_project_id_created_at", "project_id", "created_at"),
)
```

Two constraints, two jobs:

- the **unique pair** is the duplicate guarantee. The service pre-checks and returns a
  friendly 409, but under two simultaneous uploads both pre-checks can pass, and only the
  database can decide. Note it is `(project_id, checksum)`, not `checksum` alone: the same
  PDF may legitimately be evidence for two different projects.
- the **composite index** serves the only list query that exists: "this project's evidence,
  newest first". One index, one query, no guessing.

```python
storage_key: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
```

`unique=True` here is not about duplicates - it is a safety property: two uploads can never
write to the same key, so one upload can never overwrite another's bytes.

```python
file_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
```

`BigInteger`, not `Integer`: 10 MB fits in both, but a column type should not need a migration
the day the limit changes.

```python
checksum: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
```

64 characters = a SHA-256 hex digest. Indexed because duplicate detection queries it, and
because a future report will look files up by hash.

```python
project:  Mapped[MigrationProject] = relationship(back_populates="evidence")
uploader: Mapped[User] = relationship("User", foreign_keys=[uploaded_by], lazy="joined")
```

`foreign_keys=[uploaded_by]` is required, not decorative: `User` has more than one path to
this table in the wider model, and SQLAlchemy refuses to guess which column means "the
uploader". `lazy="joined"` kills the N+1 described in §1.11.

### 4.2 `app/services/file_validation.py` - three checks and two content checks

**The table is the policy.**

```python
".pdf": FileTypeSpec(
    extension=".pdf",
    canonical_mime="application/pdf",
    accepted_claims=_claims("application/pdf"),
    magic=(b"%PDF-",),
)
```

Everything allowed is in `FILE_TYPES`; everything else is denied by default. Adding a type is
a code review, not a configuration change - which is the point.

```python
UNSPECIFIED_CLAIM: Final[str] = "application/octet-stream"

def _claims(*values: str) -> frozenset[str]:
    return frozenset({*values, UNSPECIFIED_CLAIM})
```

This is the **fix for the bug that live testing found** (§6, error 1). `octet-stream` is
added to every accepted set, because it is not a claim: it means "the client did not say".
A *specific* wrong claim (`.pdf` sent as `text/html`) is still refused, because that is
evidence of a file that is not what it says it is.

**Filename: a display string, never a path.**

```python
name = raw.replace("\\", "/").split("/")[-1]        # ../../etc/passwd -> passwd
name = "".join(c for c in name if c.isprintable())  # drop control characters and NULs
name = name.strip(".")
```

Discarding everything before the last separator means traversal is neutralised *by
construction*, not by pattern matching - there is no `..` left to detect. Then the extension
check runs on what remains, so `passwd` is refused as `unsupported_extension` on its own
merits.

**Extension + claim together.**

```python
extension = Path(file_name).suffix.lower()
if extension in BLOCKED_EXTENSIONS:   # .exe .dll .msi .bat .ps1 .sh .py .js .jar ...
    raise FileValidationError("Executable and script files are never accepted as evidence.",
                              details={"rule": "blocked_extension", "extension": extension})
spec = FILE_TYPES.get(extension)
if spec is None:
    raise FileValidationError("Unsupported file type. Allowed: ...",
                              details={"rule": "unsupported_extension", ...})
claim = _normalise_claim(claimed_mime)               # "text/csv; charset=utf-8" -> "text/csv"
if claim not in spec.accepted_claims:
    raise FileValidationError("A .pdf file must be sent as one of: ...",
                              details={"rule": "mime_mismatch", ...})
```

`BLOCKED_EXTENSIONS` is checked *before* the allow-list so the message can be specific:
"executables are never evidence" is more useful to a user than "unsupported type". Both are
`422 invalid_file`, but the `rule` tells them apart.

**The bytes - the check that cannot be fooled.**

```python
if spec.magic and not head.startswith(spec.magic):
    raise FileValidationError("The file content is not a valid .pdf file ...",
                              details={"rule": "signature_mismatch", ...})
if spec.is_text and not _looks_like_text(head):
    raise FileValidationError("The file is not readable text ...",
                              details={"rule": "not_text", ...})
```

Signatures used: `%PDF-`, `\x89PNG\r\n\x1a\n`, `\xff\xd8\xff` (JPEG), and three ZIP variants
(`PK\x03\x04` normal, `PK\x05\x06` empty, `PK\x07\x08` spanned). Text types have no magic, so
they get the weaker but still real check: must decode as UTF-8 and contain no NUL bytes. Up
to three trailing bytes are trimmed so a multi-byte character cut at the 512-byte boundary
does not reject a valid file.

**ZIP is the one type that can carry another file.**

```python
total_uncompressed = sum(member.file_size for member in members)
if total_uncompressed > MAX_ARCHIVE_UNCOMPRESSED_BYTES:   # 200 MB
    raise FileValidationError(..., details={"rule": "archive_too_large", ...})

for member in members:
    member_path = PurePosixPath(member.filename)
    if member_path.is_absolute() or ".." in member_path.parts:
        raise ... {"rule": "archive_path_traversal"}
    if member_path.suffix.lower() in BLOCKED_ARCHIVE_MEMBERS:
        raise ... {"rule": "archive_blocked_member"}
```

- the size check is against the **declared uncompressed** total, i.e. the zip-bomb guard. A
  3 KB archive that expands to 40 GB would pass any upload-size limit and fill the disk.
- member paths are checked because a ZIP entry may be named `../../app/main.py`; extracting
  such an archive is how "zip slip" works.
- `BLOCKED_ARCHIVE_MEMBERS` is `BLOCKED_EXTENSIONS` plus `.html`, `.htm`, `.svg` - the last
  three because those are content a browser renders, and stored HTML is a stored-XSS vector.
- `finally: stream.seek(0)` restores the stream so the caller can still store the bytes.

**JSON must parse.**

```python
json.loads(stream.read().decode("utf-8"))
```

A JSON file that does not parse is not evidence of anything - it is a truncated download or a
mislabelled file. Reading it in full is safe because the size limit is enforced in the same
request, and the file is only ever parsed as data, never executed.
### 4.3 `app/services/storage.py` - bytes, and nothing about HTTP

**The secret of the whole abstraction is that `save()` returns facts, not a path.**

```python
@dataclass(frozen=True)
class StoredObject:
    key: str        # opaque, relative, portable to S3
    size: int       # what actually landed, not what the client claimed
    checksum: str   # SHA-256 of exactly those bytes
```

**Path safety, twice.**

```python
def _resolve(self, key: str) -> Path:
    pure = PurePosixPath(key)
    if pure.is_absolute() or ".." in pure.parts:
        raise StorageFailureError("invalid storage key")
    candidate = (self.root / key).resolve()
    if not candidate.is_relative_to(self.root):
        raise StorageFailureError("storage key escapes the storage root")
    return candidate
```

Our own writer produces keys like `3/9f3c....pdf`, so this can never trigger today. It stays
because a future caller might pass a key that came from somewhere less trustworthy, and
`.resolve()` catches the case a string check misses: a symlink pointing outside the root.

**One pass over the bytes: hash, count, enforce, clean up.**

```python
key = f"{project_id}/{uuid4().hex}{extension}"
target = self._resolve(key)
target.parent.mkdir(parents=True, exist_ok=True)

digest, size = hashlib.sha256(), 0
try:
    with target.open("xb") as destination:          # "x" = exclusive create
        while chunk := stream.read(CHUNK_SIZE):     # 64 KiB at a time
            size += len(chunk)
            if size > max_bytes:
                raise StorageTooLargeError(f"upload exceeds {max_bytes} bytes")
            digest.update(chunk)
            destination.write(chunk)
except BaseException:
    target.unlink(missing_ok=True)                  # never leave half a file
    raise
```

Four decisions worth naming:

- `uuid4().hex` is the filename. It contains no user input, so a malicious name has nothing
  to influence.
- `"xb"` fails if the key exists. A collision is a bug; silently overwriting somebody else's
  evidence would be worse than an exception.
- the limit is enforced **during** the copy, so a 5 GB upload cannot fill the disk before
  being rejected at the end.
- `except BaseException`, not `except Exception`: it also catches `KeyboardInterrupt` and the
  `GeneratorExit` that arrives when a client disconnects mid-upload. Every one of those must
  still delete the partial file.

```python
if size == 0:
    target.unlink(missing_ok=True)
    raise StorageFailureError("refusing to store an empty file")
```

An empty file is almost always a broken client, and it would make every "duplicate" check
compare `e3b0c442...` (the hash of nothing) - the emptiest possible false positive.

```python
self._fsync(target)
```

Without `fsync`, a crash immediately after `commit()` can leave a committed row pointing at a
truncated file - the exact "broken promise" §2 is trying to avoid. `fsync` is best-effort: if
the platform does not support it, the upload still succeeds.

**Reading: a generator, so a download never sits in memory.**

```python
def iter_chunks(self, key: str) -> Iterator[bytes]:
    path = self._resolve(key)
    try:
        with path.open("rb") as handle:
            while chunk := handle.read(CHUNK_SIZE):
                yield chunk
    except FileNotFoundError as exc:
        raise StorageFailureError("stored object is missing") from exc
```

The `with` is *inside* the generator on purpose. If the client disconnects halfway, Starlette
closes the generator, `GeneratorExit` unwinds this block, and the file handle is released. A
`with` wrapped around the call site would leak descriptors under exactly that condition.

**Deleting: missing is not an error, and empty folders are pruned.**

```python
def delete(self, key: str) -> bool:
    try:
        path.unlink()
    except FileNotFoundError:
        return False            # already gone: the goal state, not a failure
    ...
    self._prune(path.parent)     # rmdir fails harmlessly if not empty
```

`rmdir` refuses a non-empty directory, which is the race-safe behaviour we want: a concurrent
upload simply keeps the folder. This keeps the storage tree an honest mirror of the database -
a folder exists only while it holds evidence.

**The factory is deliberately not cached.**

```python
def get_storage() -> StorageBackend:
    return LocalFileStorage(settings.absolute_storage_dir)
```

Constructing it costs one `mkdir`. Reading the setting on every call is what lets the test
suite point storage at `tmp_path` with `monkeypatch`, and what lets the dev/prod directories
differ without a restart.

### 4.4 `app/services/evidence.py` - permissions first, then the pipeline

**Permission, composed from Phase 5, never re-implemented.**

```python
def _project_for_upload(db, project_id, actor) -> MigrationProject:
    project = project_service.get_project_for_view(db, project_id, actor)   # 404 if invisible
    if not project_service.can_edit(db, project, actor):                    # 403 if read-only
        raise ForbiddenError("You can view this project but not add evidence to it.",
                             code="read_only_project")
    return project
```

Two calls, two different answers, and the order matters: existence before permission. An
invisible project is `404`, a visible read-only one is `403`.

**The IDOR guard.**

```python
def get_evidence_for_view(db, evidence_id, actor) -> Evidence:
    evidence = _evidence_or_404(db, evidence_id)
    if not project_service.can_view(db, evidence.project, actor):
        logger.info("evidence_access_denied evidence_id=%s user_id=%s reason=not_visible", ...)
        raise NotFoundError(f"Evidence {evidence_id} does not exist.")
    return evidence
```

Every read path goes through this one function - details, download, update. One chokepoint,
one place to get the authorisation right.

**Who may edit metadata.**

```python
def _require_metadata_editor(evidence, actor) -> None:
    if actor.role is UserRole.ADMIN:
        return
    if actor.role is UserRole.ENGINEER and evidence.uploaded_by == actor.id:
        return
    raise ForbiddenError("You can only edit evidence you uploaded yourself.",
                         code="not_your_evidence")
```

This cannot be a dependency: a dependency sees the token and the path, not *which row* the id
points at. Ownership-of-the-row is only knowable after the row is loaded, so it is checked
after loading.

**The upload pipeline, in the order the tests assume.**

```python
project = _project_for_upload(db, project_id, actor)                       # 1
if declared_size is not None and declared_size > settings.upload_limit_bytes:  # 2 (advisory)
    raise PayloadTooLargeError(..., details={"limit_bytes": ..., "received_bytes": ...})

safe_name = normalise_filename(filename)                                   # 3
spec = resolve_declared_type(safe_name, content_type)                      # 4
head = stream.read(HEAD_BYTES); stream.seek(0)                             # 5
validate_signature(head, spec)                                             # 6
if spec.is_archive: validate_archive(stream)                               # 7
if spec.extension == ".json": validate_json_document(stream)               # 8
stored = storage.save(stream, project_id=project.id,
                      extension=spec.extension, max_bytes=settings.upload_limit_bytes)  # 9
```

`read(HEAD_BYTES)` then `seek(0)` is the "peek and rewind" idiom: the signature check needs a
sample, but the storage layer needs the whole stream from byte zero.

**Duplicate detection runs *after* writing, on purpose.**

```python
existing_id = db.scalar(select(Evidence.id).where(
    Evidence.project_id == project.id, Evidence.checksum == stored.checksum))
if existing_id is not None:
    storage.delete(stored.key)          # do not keep the second copy
    raise ConflictError("This exact file has already been uploaded to this project.",
                        code="duplicate_evidence", details={"evidence_id": existing_id})
```

The checksum only exists once the bytes have been streamed (that is where it is computed), so
this check cannot come earlier - and the consequence is that the "tidy up after yourself"
discipline must be explicit. It is: the second copy is deleted before the exception is raised.

**The commit, and its two failure modes.**

```python
try:
    db.commit()
except IntegrityError as exc:
    db.rollback(); storage.delete(stored.key)
    raise ConflictError(..., code="duplicate_evidence") from exc    # two identical uploads raced
except SQLAlchemyError as exc:
    db.rollback(); storage.delete(stored.key)
    raise StorageUnavailableError("The evidence could not be recorded. Please try again.") from exc
```

`IntegrityError` here means the unique constraint fired - the case the pre-check cannot
catch, because two requests were in flight at the same moment. Any other database error means
the row will never exist, so the file must go, or it becomes an orphan that no API call can
reach and only `df` will ever notice.

**Delete: row first, bytes second.**

```python
if actor.role is not UserRole.ADMIN:
    raise ForbiddenError("Deleting evidence requires the admin role.",
                         code="delete_requires_admin")
evidence = _evidence_or_404(db, evidence_id)
storage_key = evidence.storage_key
db.delete(evidence); db.commit()
try:
    get_storage().delete(storage_key)
except StorageError:
    logger.error("evidence_file_orphaned id=%s storage_key=%s", evidence_id, storage_key)
```

That order is a judgement about which failure is cheaper:

| Order | If the second step fails |
|-------|--------------------------|
| row first, then bytes | an unreachable file on disk - invisible, cleanable later |
| bytes first, then row | the API keeps advertising evidence that can never be downloaded - a visible lie |

Prefer the invisible failure. The storage failure is logged, not raised: the delete has
already succeeded in the database, and returning `500` would invite the client to retry a
request that is already done.

**Download support: check `exists()` before the response starts.**

```python
if not storage.exists(evidence.storage_key):
    logger.error("evidence_file_missing ...")
    raise NotFoundError("The stored file for this evidence is missing. Contact an administrator.",
                        code="storage_missing")
```

A `StreamingResponse` sends its `200` headers before the first byte is read. Without this
check, a missing file would be a `200` with a truncated body - a corruption the client cannot
distinguish from success. With it, the answer is a clean `404 storage_missing`, which is what
the live run shows.
### 4.5 `app/schemas/evidence.py` - a whitelist going out, a blacklist coming in

```python
class EvidenceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    project_id: int
    file_name: str
    file_type: str
    file_size: int
    category: EvidenceCategory
    description: str | None
    checksum: str
    uploaded_by: int
    uploaded_by_username: str | None
    created_at: datetime
    updated_at: datetime
```

`storage_key` is **absent**, and absence is the mechanism. A response schema is a whitelist:
a field that is not declared cannot be serialised, whatever the ORM object contains. No
`path`, no `directory`, no `bucket`, no `url` - the API answers "what is this file?" and
"here are its bytes", never "where is it stored".

```python
class EvidenceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: EvidenceCategory | None = None
    description: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _at_least_one_change(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("send at least one of: category, description")
        return self
```

`extra="forbid"` turns an attempt to send `checksum`, `storage_key`, `uploaded_by`,
`project_id`, `file_name` or `file_size` into a `422`, not a silently ignored field. Silently
ignoring is worse: the client believes the change happened. The live run records the exact
response:

```
status=422 details=[{"field": "body.checksum", "message": "Extra inputs are not permitted",
                     "type": "extra_forbidden"}]
```

The empty-body validator exists because `PUT {}` returning `200` teaches a client that a
no-op is a success.

```python
def evidence_to_read(evidence) -> EvidenceRead:
    read = EvidenceRead.model_validate(evidence)
    read.uploaded_by_username = getattr(evidence.uploader, "username", None)
    return read
```

One small function, so the router does not repeat this and the `None` case is handled once.

### 4.6 `app/api/v1/evidence.py` - thin controllers, two gates each

```python
router = APIRouter(tags=["evidence"], responses=PROTECTED_RESPONSES)
```

No `prefix="/evidence"` here: this router owns **two** nesting styles, so the paths are
written in full.

```python
@router.post("/projects/{project_id}/evidence", response_model=EvidenceRead,
             status_code=status.HTTP_201_CREATED, ...)
def upload_evidence(
    actor: EngineerUser,                                   # gate 1: JWT + role
    project_id: int = Path(ge=1),
    file: UploadFile = File(...),
    category: EvidenceCategory = Form(...),
    description: str | None = Form(default=None, max_length=2000),
    db: Session = Depends(get_db),
) -> EvidenceRead:
    evidence = evidence_service.create_evidence(
        db, project_id=project_id, actor=actor, stream=file.file,
        filename=file.filename, content_type=file.content_type,
        category=category, description=description, declared_size=file.size)
    return evidence_to_read(evidence)
```

`actor: EngineerUser` looks like an unused parameter and is the opposite: the dependency runs
before the function body, so a VIEWER is refused before any part of the upload is read.
`stream=file.file` passes the *file object*, not `await file.read()` - that is what keeps a
10 MB upload out of memory.

```python
def _content_disposition(file_name: str) -> str:
    ascii_fallback = file_name.encode("ascii", "ignore").decode().replace('"', "") or "evidence"
    return f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{quote(file_name)}'
```

Three separate problems solved in two lines:

- `attachment` tells the browser to save, not render. An uploaded HTML or SVG file must never
  execute in the app's origin.
- `filename*` is the RFC 5987 UTF-8 form, so `ನಮೂನೆ.pdf` survives; the plain `filename` is the
  fallback for older clients.
- stripping `"` (and `quote()` encoding the rest) prevents **header injection** - a filename
  containing a newline could otherwise inject a second header.

```python
@router.get("/evidence/{evidence_id}/download", response_class=StreamingResponse, ...)
def download_evidence(actor: CurrentUser, evidence_id: int = Path(ge=1), db=Depends(get_db)):
    evidence, storage = evidence_service.resolve_download(db, evidence_id, actor)
    return StreamingResponse(
        storage.iter_chunks(evidence.storage_key),
        media_type=evidence.file_type,
        headers={
            "Content-Disposition": _content_disposition(evidence.file_name),
            "X-Content-Type-Options": "nosniff",
            "Content-Length": str(evidence.file_size),
        })
```

`StreamingResponse` takes the generator, not bytes: the file is read as it is sent.
`nosniff` stops a browser from second-guessing the declared type and rendering the bytes as
something executable. `Content-Length` comes from the database, so the client gets a progress
bar and a truncation detector.

### 4.7 The migration - the safest kind

```python
def upgrade() -> None:
    op.create_table('evidence',
        sa.Column('id', sa.Integer(), nullable=False),
        ...
        sa.ForeignKeyConstraint(['project_id'], ['migration_projects.id'],
                                name=op.f('fk_evidence_project_id_migration_projects'),
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['uploaded_by'], ['users.id'],
                                name=op.f('fk_evidence_uploaded_by_users'),
                                ondelete='RESTRICT'),
        sa.UniqueConstraint('project_id', 'checksum', name='uq_evidence_project_id_checksum'),
        sa.UniqueConstraint('storage_key', name=op.f('uq_evidence_storage_key')),
    )
    with op.batch_alter_table('evidence', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_evidence_category'), ['category'])
        ...
```

Autogenerated, then reviewed line by line. The review is the real deliverable: the file
states its own risk assessment at the top - **`CREATE TABLE` only, no `ALTER`, no `DROP`, no
backfill**, therefore no row can be lost. That is why Phase 6 did not need the ceremony Phase
5 needed (whose migration rewrote a column's meaning).

`batch_alter_table` is used even though the table is new: it is the portable pattern SQLite
requires for later `ALTER`s, and keeping one shape means the next migration is a copy-paste.

`downgrade()` drops the indexes and the table - honest, and only safe before anyone uploads
real evidence. It is documented as such rather than pretended to be data-preserving.

### 4.8 Three new error types, and why the status codes matter

```python
class FileValidationError(AppError):        # 422 invalid_file
class PayloadTooLargeError(AppError):       # 413 file_too_large
class StorageUnavailableError(AppError):    # 503 storage_unavailable
```

| Code | Status | Client behaviour it invites |
|------|--------|-----------------------------|
| `invalid_file` | 422 | do not retry - fix the file (and `details.rule` says how) |
| `file_too_large` | 413 | do not retry unchanged - shrink it |
| `storage_unavailable` | 503 | retry shortly - nothing is corrupt |
| `duplicate_evidence` | 409 | you already have this; `details.evidence_id` links to it |

A `500` for a full disk would tell the client "this will always fail", which is false, and it
would hide a real bug behind a legitimate condition. The 413/422/503 split is the difference
between an API a client can act on and one it can only give up on.

`FileValidationError` is deliberately distinct from Pydantic's `validation_error` 422: same
status, different `code`, different `details` shape (a `rule` object vs a per-field list). A
client can tell "your JSON body is malformed" from "your file is refused".

### 4.9 `tests/conftest.py` - the fixture that keeps tests out of your real storage

```python
@pytest.fixture(autouse=True)
def isolated_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    storage_root = tmp_path / "storage"
    storage_root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "storage_dir", storage_root)
    return storage_root
```

`autouse=True` because the failure without it is **silent**: one test would write into
`backend/storage/` - the developer's real evidence folder - and leave files nobody cleans up.
Same reasoning as giving every test its own SQLite file.

`mkdir(...)` on the next line is not cosmetic. Without it, the health probe correctly reported
storage as degraded and six unrelated tests (`test_api_v1`, `test_errors`, `test_probes`)
failed with `503`. The lesson: a fixture that redirects a real dependency must also create the
thing it points at, or it changes the behaviour it was supposed to leave alone.

---

## 5. Commands, and the output they really produce

Run these in **PowerShell** from `transitionproof\backend`, with the API running in another
terminal:

```powershell
# terminal 1 - from the project root
powershell -ExecutionPolicy Bypass -File .\scripts\run-backend.ps1
```

```powershell
# terminal 2
cd transitionproof\backend
$base = "http://127.0.0.1:8000"
```

The transcript below is the actual output of these commands against a live server (recorded in
`docs/PHASE-6-VERIFICATION.md`, Run B). Checksums and byte counts differ for your own files;
status codes and `rule` values will not.

### 5.1 Log in and create a project

```powershell
$login = Invoke-RestMethod "$base/api/v1/auth/login" -Method Post `
    -ContentType "application/json" `
    -Body (@{ email = "admin@example.com"; password = "correct-horse-battery" } | ConvertTo-Json)
$headers = @{ Authorization = "Bearer $($login.access_token)" }

$project = Invoke-RestMethod "$base/api/v1/projects" -Method Post -Headers $headers `
    -ContentType "application/json" -Body (@{
        project_name = "Checkout cutover evidence"
        source_environment = "on-prem-dc1"
        target_environment = "aws-ap-south-1"
        database_type = "postgresql"
    } | ConvertTo-Json)
$projectId = $project.id
```

```
logged in, token_type=bearer expires_in=3600
project id=3 owner=admin.demo status=draft
```

### 5.2 Upload a PDF

```powershell
$pdf = "C:\temp\source-inventory.pdf"
[IO.File]::WriteAllBytes($pdf, [Text.Encoding]::ASCII.GetBytes("%PDF-1.7`n1 0 obj<<>>endobj`ntrailer<<>>`n%%EOF`n"))

$r = Invoke-WebRequest "$base/api/v1/projects/$projectId/evidence" -Method Post -Headers $headers `
    -Form @{ file = Get-Item $pdf; category = "source_infrastructure"; description = "vmware export" } `
    -SkipHttpErrorCheck
$r.StatusCode
$r.Content
```

```
201
{"id":1,"project_id":3,"file_name":"source-inventory.pdf","file_type":"application/pdf",
 "file_size":45,"category":"source_infrastructure","description":"vmware export",
 "checksum":"fe9a7d44f4318fec2635607dcacc6755fafe3b997406abe640db9cec5f28ab08",
 "uploaded_by":1,"uploaded_by_username":"admin.demo","created_at":"..."}
```

`-SkipHttpErrorCheck` is not optional: without it PowerShell **throws** on a 4xx and you lose
the error body - the only part that explains what happened.

### 5.3 Prove the checksum is the file's checksum

```powershell
(Get-FileHash $pdf -Algorithm SHA256).Hash.ToLower()
```

```
fe9a7d44f4318fec2635607dcacc6755fafe3b997406abe640db9cec5f28ab08
```

Identical to `checksum` above. That is not a coincidence to be trusted - it is the definition
of the field.

### 5.4 The refusals

```powershell
# an executable
$exe = "C:\temp\cleanup.ps1"
"Write-Host 'this must never be stored'" | Set-Content -Encoding UTF8 -Path $exe
Invoke-WebRequest "$base/api/v1/projects/$projectId/evidence" -Method Post -Headers $headers `
    -Form @{ file = Get-Item $exe; category = "other" } -SkipHttpErrorCheck |
    Select-Object StatusCode, Content
```

```
StatusCode Content
---------- -------
       422 {"error":{"code":"invalid_file","message":"Executable and script files are never
           accepted as evidence.","details":{"rule":"blocked_extension","extension":".ps1"},...}}
```

```powershell
# text renamed to .pdf
$fake = "C:\temp\fake.pdf"
"not a pdf at all" | Set-Content -Encoding UTF8 -Path $fake
Invoke-WebRequest "$base/api/v1/projects/$projectId/evidence" -Method Post -Headers $headers `
    -Form @{ file = Get-Item $fake; category = "other" } -SkipHttpErrorCheck |
    Select-Object StatusCode, Content
```

```
       422 {"error":{"code":"invalid_file","message":"The file content is not a valid .pdf file
           (its signature does not match its extension).","details":{"rule":"signature_mismatch",
           "extension":".pdf"},...}}
```

```powershell
# the same PDF twice
Invoke-WebRequest "$base/api/v1/projects/$projectId/evidence" -Method Post -Headers $headers `
    -Form @{ file = Get-Item $pdf; category = "other" } -SkipHttpErrorCheck |
    Select-Object StatusCode, Content
```

```
       409 {"error":{"code":"duplicate_evidence","message":"This exact file has already been
           uploaded to this project.","details":{"evidence_id":1},...}}
```

Read the three `rule` values in order: `blocked_extension`, `signature_mismatch`,
`duplicate_evidence`. Each refusal names one specific rule, so a user can fix the thing that
is actually wrong.

### 5.5 List, download, update, delete

```powershell
$list = Invoke-RestMethod "$base/api/v1/projects/$projectId/evidence?limit=10" -Headers $headers
$list.total
$list.items | Format-Table id, file_name, file_type, file_size, category, uploaded_by_username
```

```
2

id file_name            file_type       file_size category              uploaded_by_username
-- ---------            ---------       --------- --------              --------------------
 2 hosts.csv            text/csv               19 database_migration    admin.demo
 1 source-inventory.pdf application/pdf        45 source_infrastructure admin.demo
```

```powershell
$out = "C:\temp\downloaded.pdf"
$d = Invoke-WebRequest "$base/api/v1/evidence/1/download" -Headers $headers -OutFile $out -PassThru
$d.StatusCode
$d.Headers["Content-Disposition"]
$d.Headers["X-Content-Type-Options"]
(Get-FileHash $out -Algorithm SHA256).Hash.ToLower()
```

```
200
attachment; filename="source-inventory.pdf"; filename*=UTF-8''source-inventory.pdf
nosniff
fe9a7d44f4318fec2635607dcacc6755fafe3b997406abe640db9cec5f28ab08
```

```powershell
# update only the two editable fields
Invoke-WebRequest "$base/api/v1/evidence/1" -Method Put -Headers $headers `
    -ContentType "application/json" `
    -Body (@{ description = "re-exported after patching"; category = "target_infrastructure" } |
           ConvertTo-Json) -SkipHttpErrorCheck | Select-Object StatusCode, Content
```

```
200 {"id":1,...,"file_size":45,"category":"target_infrastructure",
     "description":"re-exported after patching",
     "checksum":"fe9a7d44f4318fec2635607dcacc6755fafe3b997406abe640db9cec5f28ab08",...}
```

The checksum is unchanged: editing metadata does not touch bytes.

```powershell
# try to rewrite an immutable field
Invoke-WebRequest "$base/api/v1/evidence/1" -Method Put -Headers $headers `
    -ContentType "application/json" -Body (@{ checksum = "0000" } | ConvertTo-Json) `
    -SkipHttpErrorCheck | Select-Object StatusCode, Content
```

```
422 {"error":{"code":"validation_error","message":"Request validation failed.",
     "details":[{"field":"body.checksum","message":"Extra inputs are not permitted",
     "type":"extra_forbidden"}],...}}
```

```powershell
# delete
(Invoke-WebRequest "$base/api/v1/evidence/1" -Method Delete -Headers $headers -SkipHttpErrorCheck).StatusCode
(Invoke-WebRequest "$base/api/v1/projects/$projectId" -Method Delete -Headers $headers -SkipHttpErrorCheck).StatusCode
```

```
204
204
```

`204` means "done, and there is deliberately nothing to return".

### 5.6 The developer commands

```powershell
cd transitionproof\backend
.\.venv\Scripts\python.exe -m pytest -q
```

```
209 passed in 86.78s (0:01:26)
```

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_evidence.py -q
```

```
61 passed in 25.66s
```

```powershell
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\alembic.exe check
.\.venv\Scripts\alembic.exe current
```

```
All checks passed!
No new upgrade operations detected.
dc4239208469 (head)
```

`alembic check` compares the models to the database and reports any difference. "No new
upgrade operations detected" is the machine-checkable version of "the migration matches the
code".

### 5.7 Look at what is actually on disk

```powershell
cmd /c dir /s /b storage
```

```
...\backend\storage\evidence
...\backend\storage\evidence\3
...\backend\storage\evidence\3\9f3c1a....pdf
```

Random names, one folder per project, nothing that resembles the uploaded filename - and no
way for a client to learn any of it.

---

## 6. Common errors, and how to fix them

These are the errors this phase actually produced - the first two were found by running the
API by hand, not by the test suite, which is exactly why §10 of the brief insists on a live
run.

### Error 1 - every upload returns `422 mime_mismatch` (PowerShell or curl)

**Symptom.** The file is a perfectly good PDF. The response says:

```
A .pdf file must be sent as one of: application/pdf. The request declared 'application/octet-stream'.
```

**Cause.** `Invoke-WebRequest -Form` and `curl -F` send `Content-Type: application/octet-stream`
for **every** part, regardless of the file. The first version of the validator treated that
label as a claim, so it refused all of them - while 58 tests were green, because `TestClient`
sends the type you tell it to.

**Fix (in the code, not in your command).** `application/octet-stream` is not a claim, it means
"unspecified". It is now accepted for every type, and the byte-signature check becomes the sole
authority:

```python
UNSPECIFIED_CLAIM = "application/octet-stream"
def _claims(*values: str) -> frozenset[str]:
    return frozenset({*values, UNSPECIFIED_CLAIM})
```

A *specific* wrong claim (`.pdf` sent as `text/html`) is still refused. Two regression tests
guard both halves: `test_generic_content_type_is_treated_as_unspecified` and
`test_unspecified_content_type_still_requires_the_right_bytes`.

**Why it is safe.** An attacker can send any `Content-Type`; refusing this value stops no
attacker and blocks real clients. The check that cannot be lied to is the signature check, and
it still runs.

### Error 2 - six unrelated tests fail with `503`

**Symptom.** After adding the `isolated_storage` fixture, `test_api_v1`, `test_errors` and
`test_probes` fail: the health endpoint reports `degraded` and the storage check is not `ok`.

**Cause.** The fixture pointed `settings.storage_dir` at `tmp_path / "storage"` but never
created the directory. The probe then correctly reported "storage not writable" - the probe was
right and the fixture was wrong.

**Fix.**

```python
storage_root = tmp_path / "storage"
storage_root.mkdir(parents=True, exist_ok=True)
```

**Lesson.** A fixture that redirects a real dependency must also create the thing it points at,
or it changes the behaviour it was meant to leave alone.

### Error 3 - `duplicate_evidence` on files that are obviously different

**Symptom.** Uploading three different files in a row: the second returns `409`.

**Cause.** They were not different - three test fixtures all used the same literal bytes
(`b"%PDF-1.7..."`), so they had the same SHA-256. The server was correct.

**Fix.** Make each fixture's bytes distinct (append an index, or a random suffix).

**Lesson for your own testing:** a checksum identifies *bytes*, not *files*. Two files with the
same name and different content are different; two files with different names and identical
content are the same evidence.

### Error 4 - `409 conflict` when creating the project again

**Symptom.** A re-run of a script fails at step 1 with `project_name` already exists.

**Cause.** `project_name` is unique, and the previous run's project was still there (a crashed
run never reached its cleanup).

**Fix.** Either delete the leftover project, or include a random suffix in the name. Never
"fix" it by making the name non-unique - the constraint is a feature.

### Error 5 - a test that should be anonymous returns `200`

**Symptom.** `test_anonymous_is_refused_everywhere` passes `headers={}` and gets `200`.

**Cause.** The `admin_client` fixture **mutates the shared client's headers**. Passing
`headers={}` to a request does not clear headers already set on the client, so the "anonymous"
call was authenticated.

**Fix.** Build the data with explicit headers and make the anonymous call the first one:

```python
admin_headers = auth_headers(make_user(UserRole.ADMIN))
project = _create_project(client, headers=admin_headers)
response = client.get(f"{EVIDENCE}/{evidence_id}")     # no headers argument at all
assert response.status_code == 401
```

### Error 6 - `413` first, then `422` on the same file

**Symptom.** The same 11 MB file reports `file_too_large` in one test and `invalid_file` in
another.

**Cause.** Two different guards. The *declared* size (`UploadFile.size`) is checked first and
gives `413`; the *streaming* guard inside `storage.save()` also gives `413`; but a file whose
declared size is small yet whose bytes are not a valid PDF is refused at the signature check
before either.

**Fix.** Decide which rule you are testing. Each refusal has a `code` and a `rule`; assert on
those, not only on the status code.

### Error 7 - `Cannot safely rewrite deletion to recycle-bin` (PowerShell)

**Symptom.** A cleanup script fails when deleting a variable path.

**Cause.** PowerShell refuses `Remove-Item $var -Recurse -Force` in some hosts because it
cannot prove the path is literal, and it will not auto-route it to the recycle bin.

**Fix.** Use a literal path: `Remove-Item -LiteralPath "C:\temp\x" -Force`, and prefer deleting
files individually over recursive wildcards.

### Error 8 - downloaded file is 0 bytes or truncated

**Symptom.** `Invoke-WebRequest -OutFile` produces a short or empty file.

**Cause.** One of three things: (a) you returned a `StreamingResponse` without a generator that
actually yields; (b) the row's file was removed under you (now a `404 storage_missing`);
(c) you forgot `-PassThru` and misread the object.

**Fix.** Compare hashes, do not eyeball sizes:

```powershell
(Get-FileHash .\original.pdf -Algorithm SHA256).Hash -eq (Get-FileHash .\downloaded.pdf -Algorithm SHA256).Hash
```

`True` is the only acceptable answer.

---

## 7. Practical exercises

Each one is small, and each one teaches something the phase deliberately built.

### Exercise 1 - watch the three checks fire (5 min)

Upload these four files to the same project, in this order, and record the `rule` each one
returns.

1. `notes.txt` containing `hello`
2. `notes.pdf` containing `hello`
3. `notes.pdf` that is a real PDF
4. the same real PDF again

```powershell
Invoke-WebRequest "$base/api/v1/projects/$projectId/evidence" -Method Post -Headers $headers `
    -Form @{ file = Get-Item "C:\temp\notes.pdf"; category = "other" } -SkipHttpErrorCheck |
    Select-Object StatusCode, Content
```

Expected: `201`, `422 signature_mismatch`, `201`, `409 duplicate_evidence`.

**Question to answer for yourself:** which check would have caught each failure if the previous
one did not exist? (Answer: extension catches nothing here - the name is valid every time. That
is the point.)

### Exercise 2 - prove the traversal defence, twice (5 min)

```powershell
# 1. a name with path separators
# 2. a name with backslashes, which is the Windows form
```

Expected: the stored `file_name` is just `passwd.pdf`, the file on disk is a UUID, and nothing
was written outside `storage\evidence\`.

Then read `normalise_filename` again and notice there is no `if ".." in name` branch - the
defence is structural, not a blocklist.

### Exercise 3 - break the two-store consistency on purpose (10 min)

1. Upload a file, note its `storage_key` from the database (`python inspect_db.py` prints the
   table list; use SQLite or `SELECT storage_key FROM evidence`).
2. Delete that file from disk with `Remove-Item -LiteralPath`.
3. `GET /download` → expect `404 storage_missing` (**not** a `200` with zero bytes).
4. `DELETE /evidence/{id}` → expect `204`, even though the file was already gone.

**Why:** "gone" is a goal state, and a missing file must never be allowed to block the cleanup
of the row. If step 3 returned `200`, the streaming response was starting before the file was
checked.

### Exercise 4 - a ZIP that should be refused (10 min)

```powershell
# build an archive that contains a script
Compress-Archive -Path "C:\temp\cleanup.ps1" -DestinationPath "C:\temp\logs.zip" -Force
```

Upload it. Expected: `422`, `rule: archive_blocked_member`, naming the member.

Then build an archive with a nested `..\` path (any zip tool that lets you; or write one with
Python's `zipfile` using `writestr("../../evil.txt", ...)`) and expect
`rule: archive_path_traversal`.

### Exercise 5 - add a permitted type, and see what it costs (15 min)

Add `.log` (plain text) to `FILE_TYPES`:

```python
".log": FileTypeSpec(
    extension=".log",
    canonical_mime="text/plain",
    accepted_claims=_claims("text/plain", "text/x-log"),
    is_text=True,
),
```

Then: upload a `.log` (expect `201`), upload a binary file renamed to `.log` (expect
`422 not_text`), and run the suite. Nothing else should change.

**The lesson:** the allow-list is a single table, so extending the product is one reviewable
diff - and every new type immediately inherits all three checks.

### Exercise 6 - read the SQL the download endpoint runs (5 min)

Set `SQL_ECHO=true` in `.env`, restart, and download a file. You should see one `SELECT` for
the evidence row (with a `JOIN` to `users` for the uploader, thanks to `lazy="joined"`) - and
then **no** SQL while the bytes stream, because the bytes are not in the database.

Compare it with the list endpoint at `limit=50`: it should still be one page query plus one
count query. If you ever see 50 extra `SELECT`s, the `lazy="joined"` was lost.

---

## 8. Interview preparation

### 8.1 Fifteen questions on file upload and storage

**1. Walk me through what happens when a user uploads a file.**
The browser sends `multipart/form-data` with three parts: the file bytes, a filename, and a
`Content-Type`. The server authenticates the request, authorises it against the parent project,
validates the file three ways (extension, declared type, real signature), streams it to storage
while computing SHA-256 and enforcing the size limit, checks for a duplicate checksum in that
project, then inserts the metadata row. If the insert fails, the file is deleted. The response
is metadata only - never the storage location.

**2. Why not store files as blobs in the database?**
Databases are good at rows, indexes and transactions and poor at multi-megabyte binaries:
backups grow with every file, `SELECT *` drags bytes you did not ask for, and streaming out of
a blob is awkward. Object storage is built for exactly that. The split gives each store the job
it is good at, with one pointer (`storage_key`) between them.

**3. What is `multipart/form-data` and why is it used?**
A body format that carries several parts, each with its own headers and a random boundary
between them. It is used for uploads because it can be streamed - the server reads one part at
a time - and because base64-in-JSON inflates the payload by ~33% and forces the whole document
into memory before parsing.

**4. How do you validate an uploaded file?**
Never trust the client. Three independent checks: (1) an extension allow-list, deny by
default; (2) the declared `Content-Type` must be consistent with the extension; (3) the actual
leading bytes must match the file's real signature (`%PDF-`, `\x89PNG`, `\xff\xd8\xff`,
`PK\x03\x04`). Plus type-specific checks: a ZIP's members and uncompressed size, and JSON must
parse. Each rejection names the rule that fired.

**5. What is a MIME type, and can you trust it?**
A `type/subtype` label describing the data. It is a *claim* made by the client, so it is
evidence about the uploader, not about the bytes. `application/octet-stream` is special: it
means "unspecified", not "unknown binary", and several mainstream clients send it for every
file - treat it as "no claim" and let the signature decide.

**6. What is SHA-256 used for here?**
A 64-character fingerprint of the exact bytes. Three uses: duplicate detection inside a project
(same bytes → same checksum), provenance for later reports (which exact file a verdict was
based on), and integrity (re-hash a download and compare). It is computed while streaming, so
the file is read once. It is *not* used for passwords - it is fast on purpose, which is exactly
wrong there.

**7. How do you handle duplicate uploads?**
A `UNIQUE(project_id, checksum)` constraint plus a service pre-check. The pre-check gives a
friendly `409 duplicate_evidence` with `details.evidence_id`; the constraint is what makes it
true when two uploads race, because both pre-checks can pass before either insert commits. The
second copy of the bytes is deleted before the error is returned.

**8. What is path traversal and how do you prevent it?**
A filename like `../../etc/passwd` that tries to escape the storage directory. Prevention here
is structural: the stored name is `uuid4()`, and the original name is reduced to its last path
component for display only. `_resolve()` additionally rejects absolute keys and any `..`, and
verifies the resolved path is inside the storage root (which also catches symlinks).

**9. Where do uploaded files live, and how does the client reach them?**
Under `storage/evidence/<project_id>/<uuid><ext>`, outside any directory a web server serves.
The client never addresses the filesystem: it calls `GET /evidence/{id}/download`, which
re-authorises, then streams the bytes. `storage_key` is not in any response schema.

**10. How do you serve a download safely?**
`Content-Disposition: attachment` so the browser saves instead of rendering, `filename*` in the
RFC 5987 form for non-ASCII names (with an ASCII fallback), `X-Content-Type-Options: nosniff`
so the browser does not reinterpret the bytes, and an explicit `Content-Length`. The generator
is streamed, so a 10 MB file never sits in memory.

**11. What happens if the database insert fails after the file is written?**
The file is deleted in the same code path, because there is no transaction spanning a
filesystem and a database. The alternative is an orphan file that no API call can reach and
only `df` will ever notice. `IntegrityError` (duplicate) and `SQLAlchemyError` (anything else)
both delete the file and roll back.

**12. What happens if the file is deleted but the row is not?**
The download returns `404 storage_missing` rather than a truncated `200`, because `exists()` is
checked before the streaming response starts - a `StreamingResponse` sends its headers before
the first byte. The row itself stays readable, so the mismatch is visible instead of invisible.

**13. Delete order: row first or bytes first?**
Row first, then bytes. If the byte deletion fails you have an invisible orphan file; if the row
deletion failed after the bytes were gone you would advertise evidence that can never be
downloaded - a visible broken promise. Prefer the invisible failure, and log it for
reconciliation.

**14. How would you move this to S3?**
`StorageBackend` already has `save / iter_chunks / exists / delete`, none of which mention a
path - `iter_chunks` yields bytes precisely because S3 has no paths. So it is: write
`S3Storage`, add `storage_backend`/`bucket`/`region` settings, and change `get_storage()` to
return one or the other. The evidence service, the router and the tests stay unchanged.

**15. What is the biggest risk in this feature, in your opinion?**
Not a clever exploit - the honest answer is *silent divergence between the two stores*, which
is why every failure path is explicit. The second risk is refusing legitimate uploads: the
`octet-stream` bug blocked 100% of real PowerShell and curl uploads while every unit test was
green. That taught me that a validation rule must be tested with a real client, not only with
`TestClient`.

### 8.2 Ten backend security questions

**1. Authentication vs authorisation?**
Authentication answers "who are you" (`401` if it cannot). Authorisation answers "may you do
this" (`403` if you may not). This API authenticates with a JWT dependency and then authorises
in two dimensions: global role and project access.

**2. What is IDOR, and what is the fix here?**
Insecure Direct Object Reference: accepting an id and returning the object without checking
that this caller may see it. The fix is to authorise against the object's **parent**, not the
id: load the evidence, then `can_view(evidence.project, actor)`. One chokepoint function
(`get_evidence_for_view`) is used by every read path.

**3. Why return 404 instead of 403 for something you may not see?**
A `403` confirms the object exists - an existence oracle that makes enumeration possible.
`404` for both "does not exist" and "not yours" makes the two indistinguishable. This project
applies the same reasoning to login failures (`401` for both unknown email and wrong password).

**4. Where do you enforce permissions - frontend or backend?**
Backend, always. The frontend may hide a button, but hiding is a UI convenience, not a
security control: anyone can call the endpoint directly with `curl`. Every write endpoint has a
role dependency *and* a service-level check, and the service-level check is what a test asserts.

**5. What is the difference between a role check and an ownership check?**
A role check answers "may an ENGINEER ever do this" and can run from the token alone. An
ownership check answers "may *this* engineer edit *this row*" and needs the row loaded. That is
why `_require_metadata_editor` lives in the service, not in a dependency.

**6. How do you stop someone from editing the checksum of evidence?**
The input schema is `extra="forbid"` and declares only `category` and `description`. Sending
`checksum` is a `422 extra_forbidden`, not a silently ignored field. Silent ignoring is worse,
because the client believes it succeeded. The response schema is a whitelist that never
includes `storage_key`.

**7. Why keep the role out of the token's authority?**
A token lives for an hour (default). If the role inside it were trusted, demoting someone would
take effect only when their token expired. The dependency re-reads the user row on every
request, so revocation and demotion are immediate; the token only proves *identity*.

**8. How do you prevent stored XSS through an uploaded file?**
Three layers: HTML/SVG are not in the accepted types at all; ZIP members with `.html`, `.htm`
or `.svg` are refused; and downloads are served with `attachment` plus `nosniff`, so a browser
saves the bytes instead of rendering them in the app's origin. The files also live outside any
served static directory.

**9. What stops a zip-bomb or a huge upload?**
Two independent limits: the declared size is refused early (`413`), and the copy loop counts
bytes as it writes, aborting and deleting the partial file the moment the limit is exceeded -
so a lying client cannot fill the disk. For archives, the sum of declared uncompressed member
sizes is capped at 200 MB, which no upload-size check could catch.

**10. How do you avoid leaking internal paths in errors and logs?**
`storage_key` is not in any response schema; the only place it appears is a structured log line
for a reconciliation job. Error `details` carry the *rule* (`signature_mismatch`,
`blocked_extension`) and sometimes the extension - never a filesystem path, never a stack
trace. A `500` returns the generic envelope with a `request_id`, and the detail stays in the
log.
### 8.3 Five questions about this actual codebase

**1. Why is `storage_key` missing from `EvidenceRead`, and how is that enforced?**
`EvidenceRead` is a whitelist: only declared fields serialise, so an undeclared `storage_key`
cannot leak even though the ORM row has it. Enforcement is structural, not a `del` in a
serialiser, so a future field added to the model still will not appear. The live run asserts it
explicitly (`"storage_key" in json.dumps(row)` is `False`), and a test does the same.

**2. `create_evidence` validates the file *before* writing it, but detects duplicates *after*
writing. Why that asymmetry?**
Because each check needs something the earlier one produces. Extension and signature need only
the first 512 bytes, so they cost nothing and run first. The checksum does not exist until the
bytes have been streamed - that is where it is computed - so duplicate detection can only happen
afterwards, which is precisely why the "delete what you just wrote" branch is mandatory there.
The alternative was hashing the stream twice, or buffering the file in memory.

**3. What happens to a project's files when the project is deleted?**
`projects.delete_project` collects the `storage_key`s of the project's evidence **before** the
database delete, because `ON DELETE CASCADE` removes the rows and with them the keys. The files
are removed after the commit, and `_prune` removes the now-empty per-project folder. The live
run ends with `files left in storage: 0` and `directories left in storage: []`.

**4. Why is `get_storage()` not cached with `lru_cache`, unlike `get_settings()`?**
Settings are read-only once loaded, so caching is free. The storage backend reads
`settings.storage_dir` on construction, and the test suite redirects that per test with
`monkeypatch`; a cached instance would keep pointing at the previous test's directory. Caching
would also imply a shared connection pool, which a filesystem does not have.

**5. Two different 422s come out of this API. How does a client tell them apart?**
By `code` and `details`. Pydantic's is `code: "validation_error"` with `details` as a list of
`{field, message, type}`. Ours is `code: "invalid_file"` with `details` as an object carrying
`rule` (`blocked_extension`, `signature_mismatch`, `mime_mismatch`, `not_text`,
`archive_too_large`, `archive_path_traversal`, `archive_blocked_member`, `bad_archive`,
`invalid_json`, `empty_file`, `unsupported_extension`). Status codes are deliberately identical
because HTTP has no finer distinction; the body carries the meaning.

### 8.4 How to describe Phase 6 in a technical interview

A 60-90 second answer, then stop and let them ask. Do not recite the file list.

> "Phase 6 of TransitionProof adds evidence upload: users attach the artefacts a migration
> produces - firewall exports, CSV inventory, PDFs, screenshots, log archives - to a project,
> and the platform stores them with a SHA-256 so a later verification run can prove which exact
> file a verdict came from.
>
> The interesting part is not the upload, it's that two stores have to agree: a database row and
> a file on disk, with no transaction spanning them. So the pipeline is ordered - permission,
> then extension, then declared MIME, then the real magic bytes, then stream to storage while
> hashing and enforcing the size limit, then the duplicate check on the checksum, then the
> insert. Every failure path deletes the file it just wrote, and delete goes row-first so the
> worst case is an invisible orphan instead of a row pointing at nothing.
>
> Security is where most of the work went. Files are never addressed by their user-supplied
> name - storage names are UUIDs - and `storage_key` is absent from every response schema.
> Reads authorise against the evidence's parent project, and return 404 rather than 403 so an
> id cannot be enumerated. The update schema forbids every immutable field, so a checksum cannot
> be rewritten. Storage sits behind a four-method interface with no filesystem types in it, so
> S3 is a new class and one factory change.
>
> Two things I'd highlight as judgement calls. First, `application/octet-stream` is treated as
> 'the client did not say' rather than a lie - a live run with PowerShell showed that refusing
> it blocked every real upload while stopping no attacker, so the signature check is the
> authority. Second, verification wasn't only pytest: the permission matrix, the refusals and
> the byte-identical download were all exercised against a running server, and that is what
> caught the octet-stream bug."

**Follow-ups you should expect, and where the answer is:**

| They ask | Answer in |
|----------|-----------|
| "Why not store in the DB?" | §1.7, §8.1 Q2 |
| "How does S3 fit?" | §1.9, §8.1 Q14 |
| "What about IDOR?" | §1.14, §8.2 Q2-3 |
| "Race conditions on duplicate upload?" | §4.4 (unique constraint vs pre-check), §8.1 Q7 |
| "What did you get wrong?" | §6 error 1 - the honest answer, with the fix and the regression test |
| "What's not done?" | §11 - no UI, no verification engine, no virus scanning |

### 8.5 Mock interview

One question at a time. The first question is at the end of the Phase 6 completion report in
this conversation - answer it in your own words and I will respond as an interviewer would,
then ask the next one.

---

## 9. Phase 6 exit criteria

| Requirement (brief §4-§10) | Status | Evidence |
|----------------------------|--------|----------|
| Evidence model with all 12 fields | Done | `models/evidence.py`, `test_db.py` |
| FKs to project and user, indexes, constraints | Done | migration + `test_evidence.py` |
| Alembic migration, compatibility verified | Done | `alembic check` → "No new upgrade operations detected", `alembic current` → `dc4239208469 (head)` |
| Existing records preserved | Done | live run §1: the two Phase 5 projects still listed; 5 users unchanged |
| Allowed types enforced (8 extensions) | Done | `FILE_TYPES`, `test_unsupported_type_is_refused` |
| 10 MB limit, 413 | Done | live run (413, `limit_bytes: 10485760`) |
| Extension + MIME + size + signature validation | Done | 3 rules, 3 distinct `rule` values in the live run |
| Secure filenames, unique storage names, traversal protection | Done | live run §4c, `test_path_traversal_filename_is_neutralised` |
| SHA-256 generation | Done | three independent comparisons in the live run |
| Duplicate handling | Done | 409 with `evidence_id`, `test_duplicate_upload_returns_409_and_keeps_one_copy` |
| Storage failure handling, DB consistency | Done | `test_storage_removes_a_partial_file_when_the_limit_is_hit`, `test_database_row_and_file_agree_after_delete` |
| Storage abstraction, S3-ready | Done | `StorageBackend` protocol, no `Path` in the contract |
| Config in environment variables | Done | `STORAGE_DIR`, `MAX_UPLOAD_SIZE_MB` |
| 6 endpoints | Done | `api/v1/evidence.py` |
| Only description + category writable | Done | `extra="forbid"`, live run 422 |
| Reuse of Phase 5 permissions | Done | `project_service.can_view` / `can_edit` |
| IDOR prevented | Done | 404 for stranger read/download/list |
| Frontend | **Not built** | `frontend/` holds only `README.md`; see §11 |
| 24 test items (§10) | Done | 61 tests in `test_evidence.py`, mapped in the report |
| All Phase 1-5 tests re-run | Done | 209 passed, whole suite, one run |
| No Phase 7 work | Respected | no verification engine, drift, risk or scoring code exists |

---

## 10. What is honestly still missing in the UI

`frontend/` contains only `README.md`. No React page, no mock data, no fake upload widget was
created - a screenshot of invented evidence would contradict the product's own rule that
unverified is not verified.

When the UI is built (Phase 11), each screen has an exact contract already:

| Screen | Calls |
|--------|-------|
| Evidence dashboard | `GET /api/v1/projects/{id}/evidence?limit=&offset=&category=` → `items[]`, `total` |
| Upload | `POST /api/v1/projects/{id}/evidence` (FormData: `file`, `category`, `description`) |
| Details | `GET /api/v1/evidence/{id}` |
| Download button | `GET /api/v1/evidence/{id}/download` (anchor or blob, never a raw path) |
| Edit metadata | `PUT /api/v1/evidence/{id}` with `{category?, description?}` |
| Delete | `DELETE /api/v1/evidence/{id}` (admin only) |

Role-based visibility: hide upload/edit/delete for VIEWER, but the backend refuses them anyway -
the UI rule is convenience, the API rule is the guarantee.

---

## 11. What Phase 6 deliberately does not do

- **No verification engine.** Files are stored, not yet interpreted. That is Phase 7.
- **No drift, risk or readiness scoring.** Out of order by design.
- **No virus scanning.** Documented honestly: validation prevents executables and mislabelled
  files; it is not malware analysis. A production deployment would add ClamAV or an S3
  scanning hook in front of `storage.save()`.
- **No S3 backend.** The interface exists; the implementation is Phase 15.
- **No presigned URLs.** Downloads always pass through the API so permission is re-checked on
  every byte request.
- **No text extraction from PDFs.** Phase 7 may add it; today the file is metadata plus bytes.
