# Phase 6 - live verification record

Raw output from a real uvicorn process, not from `pytest` and not from a mock.

Two runs are recorded here:

| Run | What it is | Why it matters |
|-----|-----------|----------------|
| A | A full permission/validation matrix driven by an HTTP client | proves the *refusals*, which are the security claims |
| B | The same endpoints driven from **Windows PowerShell** with `-Form` | proves the commands in the guide actually work, including the `octet-stream` case |

Both runs pointed at a **copy** of the development database
(`Copy-Item transitionproof.db .verify6\verify6.db`) with a separate storage root, so the
real development database was never modified. At the end of this page: proof that it still
holds its two pre-existing projects and zero evidence rows.

Nothing below was hand-edited. Response bodies are what the server returned.

---

## Run A - the full matrix

Harness: a throwaway `httpx` script (`_verify_phase6.py`, deleted after the run) against
`http://127.0.0.1:8026`. Exit code `0` = every assertion passed.

### 0-1. It is the real server, and Phase 5 data survived

```
=== 0. the server is the real thing ===
  health status=200 body={"status": "ok", "service": "TransitionProof", "version": "0.1.0",
  "environment": "development", "uptime_seconds": 11.204, "checks": [... {"name": "storage",
  "status": "ok", "detail": "evidence directory is writable"} ...

=== 1. existing Phase 5 data is still there (migration preserved rows) ===
  total projects before Phase 6 work: 2
  names: ['Viewer attempt', 'E-Commerce Infrastructure Migration']
  PASS pre-existing projects still readable: True
```

The health probe already knows about storage (`evidence directory is writable`) - that
check was added before Phase 6 existed, and Phase 6 is what finally justified it.

### 2-3. Uploads, and the checksum is the real one

```
=== 2. create a project to hold the evidence ===
  status=201 id=3 status=draft owner=admin.demo

=== 3. upload a PDF, a CSV and a ZIP (declared MIME types) ===
  status=201 id=1 name=source-inventory.pdf size=54 type=application/pdf category=source_infrastructure
  server checksum = b92690c3a046fc6557ed7fe2f82548fbbc33e08a1a9f5e796da140ffebd3b441
  local  checksum = b92690c3a046fc6557ed7fe2f82548fbbc33e08a1a9f5e796da140ffebd3b441
  PASS SHA-256 matches the bytes we sent
  PASS storage path is not in the response: False
  csv status=201 id=2 type=text/csv
  zip status=201 id=3 size=143
  PASS zip accepted after archive validation
```

`storage path is not in the response: False` means `"storage_key" in json.dumps(row)` was
`False` - the pointer to the disk never leaves the server.

### 3b. `application/octet-stream` is "unspecified", not a lie

```
=== 3b. the same upload with an unspecified Content-Type (octet-stream) ===
  status=201 type stored=application/pdf
  PASS application/octet-stream is treated as 'unspecified', not a lie
```

This case exists because of a real failure. A previous live run rejected **every** upload
with `422 mime_mismatch` while all unit tests were green: PowerShell's
`Invoke-WebRequest -Form` and plain `curl -F` label every file `application/octet-stream`.
The fix accepts that value as "the client did not say", and lets the signature check decide.
Two regression tests were added (`test_generic_content_type_is_treated_as_unspecified`,
`test_unspecified_content_type_still_requires_the_right_bytes`).

### 4. The refusals, each naming its rule

```
=== 4. the refusals (each one names the rule it broke) ===
  --- executable extension ---
  status=422
  code=invalid_file message=Executable and script files are never accepted as evidence.
  details={"extension": ".ps1", "rule": "blocked_extension"}

  --- text renamed to .pdf (signature) ---
  status=422
  code=invalid_file message=The file content is not a valid .pdf file (its signature does not match its extension).
  details={"extension": ".pdf", "rule": "signature_mismatch"}

  --- pdf sent as text/html (mismatch) ---
  status=422
  code=invalid_file message=A .pdf file must be sent as one of: application/octet-stream, application/pdf. The request declared 'text/html'.
  details={"claimed": "text/html", "extension": ".pdf", "rule": "mime_mismatch"}

  --- 11 MB file ---
  status=413
  code=file_too_large message=Files must be 10 MB or smaller.
  details={"limit_bytes": 10485760, "received_bytes": 11534390}

  --- same bytes, different name (duplicate) ---
  status=409
  code=duplicate_evidence message=This exact file has already been uploaded to this project.
  details={"evidence_id": 1}
```

Three independent checks, three different `rule` values: a client (and a support engineer)
can tell *which* defence fired without reading the code.

### 4b-4c. Nothing was left behind, and a malicious filename is inert

```
=== 4b. the stored copy of a duplicate is deleted, not left on disk ===
  files on disk: 4 (four accepted uploads)
  PASS rejected uploads left no file behind: 4

=== 4c. a traversing filename cannot influence the path ===
  status=201 stored name=passwd.pdf
  disk names: ['5d10de2fcb6f49d08a1655bd4b0bc6d5.pdf', '65c303a4ea7b40d094741418e47ed876.zip',
               '85555b41ea6945268c8d7f277371f2d6.pdf', '8efbd37c17014c25b5298844b2a857eb.csv',
               '953a0c5e573941b29f309fb9453504d8.pdf']
  PASS original name kept as metadata only: 'passwd.pdf'
  PASS every disk name is a random key: True
```

Four rejections, four files on disk: the refused uploads removed their own bytes. The
traversing name `../../etc/passwd.pdf` was reduced to `passwd.pdf` for display and stored
under a UUID, so it never took part in a path.

### 5-6. Listing, filtering, and a byte-identical download

```
=== 5. list + filter ===
  status=200 total=5 returned=5
  newest first: ['passwd.pdf', 'octet-check.pdf', 'logs.zip', 'hosts.csv', 'source-inventory.pdf']
  category=database_migration total=1
  limit=2 returned=2 total still=5
  PASS total ignores paging: 5

=== 6. download returns the exact bytes, as an attachment ===
  status=200
  content-disposition: attachment; filename="source-inventory.pdf"; filename*=UTF-8''source-inventory.pdf
  content-type: application/pdf
  x-content-type-options: nosniff
  content-length: 54 actual bytes: 54
  PASS download is byte-identical
  PASS download is an attachment
  PASS nosniff is set: 'nosniff'
```

`total` is the count of matching rows, not the size of the page - the classic pagination
bug, checked in the response rather than trusted.

### 7. Only the two mutable fields are mutable

```
=== 7. metadata update: description and category only ===
  status=200 description=re-exported after maintenance window category=target_infrastructure
  PASS checksum survives an edit
  PASS file size survives an edit
  --- trying to rewrite the checksum ---
  status=422
  code=validation_error message=Request validation failed.
  details=[{"field": "body.checksum", "message": "Extra inputs are not permitted", "type": "extra_forbidden"}]
```

### 8. ENGINEER: role is not access

```
=== 8. engineer: needs project access, then may only edit their own ===
  promoted user 6 -> role=engineer
  --- engineer without access uploads ---
  status=404
  code=not_found message=Project 3 does not exist.
  grant status=201
  engineer upload status=201 id=6 uploaded_by=6
  engineer edits own upload status=200
  --- engineer edits the admin's upload ---
  status=403
  code=not_your_evidence message=You can only edit evidence you uploaded yourself.
  --- engineer deletes their own upload ---
  status=403
  code=insufficient_role message=This action requires one of: admin.
```

Being an engineer was not enough: the first upload attempt got `404`, because the project
was invisible to that user. After the grant it worked - and even then, the admin's file
was `403 not_your_evidence`.

The delete answer came from the `AdminUser` **dependency**, before the service ran; the
service has its own second gate (`delete_requires_admin`) behind it. Two independent
checks, neither of which trusts the other.

### 9-10. VIEWER, stranger, anonymous

```
=== 9. viewer: read-only, exactly as documented ===
  viewer list status=200 total=6
  viewer download status=200 bytes=29
  viewer uploads      status=403 insufficient_role "This action requires one of: admin, engineer."
  viewer edits        status=403 insufficient_role
  viewer deletes      status=403 insufficient_role

=== 10. guessing ids gets you nothing ===
  stranger reads evidence by id  status=404 not_found "Evidence 1 does not exist."
  stranger downloads by id       status=404
  stranger lists the project     status=404 not_found "Project 3 does not exist."
  stranger uploads               status=403 insufficient_role

=== 10b. missing ids and missing tokens ===
  unknown evidence id 404   unknown project id 404
  anonymous GET details 401   anonymous download 401   anonymous list 401
```

A viewer with a grant can read and download - that is what read access means. A stranger
holding a valid token and a correct id gets `404`, identical to a non-existent id: knowing
an id is not permission, and the answer must not confirm the id exists.

### 11-13. When the database and the disk disagree

```
=== 11. a row whose file vanished answers 404, not a broken 200 ===
  removed the file for evidence id=6 from disk
  --- download after the file disappeared ---
  status=404
  code=storage_missing message=The stored file for this evidence is missing. Contact an administrator.
  metadata still readable (the row is intact): status=200

=== 12. delete: row first, then bytes ===
  status=204 (deleting a row whose file was already missing)
  re-read after delete status=404
  delete zip status=204
  files on disk before=5 after=4
  PASS one row deleted, one file removed: 1

=== 13. cleanup: delete the project, its evidence cascades ===
  project delete status=204
  files left in storage: 0
  directories left in storage: []
  project re-read status=404
  projects that existed before this run: ['Viewer attempt', 'E-Commerce Infrastructure Migration']
  verification engineer demoted back: 200

================ SUMMARY ================
every live assertion passed
```

Deleting an already-orphaned row returned `204`, not `500`: "gone" is the goal state, and a
missing file is not a reason to refuse to remove the record. Cascading the project removed
every file and pruned the empty per-project folder.

---

## Run B - the same API from Windows PowerShell

`Invoke-WebRequest -Form` is what a beginner will actually type. Raw output:

```
logged in, token_type=bearer expires_in=3600
project id=3 owner=admin.demo status=draft
=== 1. upload a PDF ===
status=201
{"id":1,...,"file_name":"source-inventory.pdf","file_type":"application/pdf","file_size":45,
 "category":"source_infrastructure","description":"vmware export",
 "checksum":"fe9a7d44f4318fec2635607dcacc6755fafe3b997406abe640db9cec5f28ab08",...}

=== 2. does the server's checksum match the file on disk? ===
server: fe9a7d44f4318fec2635607dcacc6755fafe3b997406abe640db9cec5f28ab08
disk  : fe9a7d44f4318fec2635607dcacc6755fafe3b997406abe640db9cec5f28ab08

=== 3. upload a CSV ===
status=201
{...,"file_name":"hosts.csv","file_type":"text/csv","file_size":19,"category":"database_migration",...}

=== 4. .ps1 file ===
status=422
{"error":{"code":"invalid_file","message":"Executable and script files are never accepted as evidence.",
 "details":{"rule":"blocked_extension","extension":".ps1"},...}}

=== 5. text renamed to .pdf ===
status=422
{"error":{"code":"invalid_file","message":"The file content is not a valid .pdf file (its signature does not match its extension).",
 "details":{"rule":"signature_mismatch","extension":".pdf"},...}}

=== 6. the same PDF uploaded twice ===
status=409
{"error":{"code":"duplicate_evidence","message":"This exact file has already been uploaded to this project.",
 "details":{"evidence_id":1},...}}

=== 7. list ===
total=2 returned=2

id file_name            file_type       file_size category              uploaded_by_username
-- ---------            ---------       --------- --------              --------------------
 2 hosts.csv            text/csv               19 database_migration    admin.demo
 1 source-inventory.pdf application/pdf        45 source_infrastructure admin.demo

=== 8. download ===
status=200
content-disposition: attachment; filename="source-inventory.pdf"; filename*=UTF-8''source-inventory.pdf
x-content-type-options: nosniff
sha256 of downloaded file: fe9a7d44f4318fec2635607dcacc6755fafe3b997406abe640db9cec5f28ab08

=== 9. update description + category ===
status=200
{...,"file_size":45,"category":"target_infrastructure","description":"re-exported after patching",
 "checksum":"fe9a7d44f4318fec2635607dcacc6755fafe3b997406abe640db9cec5f28ab08",...}
checksum unchanged: True

=== 10. send an immutable field ===
status=422
{"error":{"code":"validation_error","message":"Request validation failed.",
 "details":[{"field":"body.checksum","message":"Extra inputs are not permitted","type":"extra_forbidden"}],...}}

=== 11. delete evidence ===
status=204
=== 12. delete the demo project ===
status=204
temp files removed
```

The downloaded file's SHA-256 equals the uploaded file's SHA-256: what came back is
byte-for-byte what went in.

---

## The development database after all of this

```
dev projects: [(1, 'E-Commerce Infrastructure Migration'), (2, 'Viewer attempt')]
dev evidence: 0
storage tree: storage\evidence  (no per-project folders left)
```

Both runs used a copy, the copy's storage root was inside `.verify6\`, and the whole folder
was deleted afterwards. The two projects created in earlier phases are untouched, and no
evidence rows or stray files were created in development.

---

## What this proves, in one table

| Claim | Evidence |
|-------|----------|
| SHA-256 of stored bytes is correct | Run A §3, Run B §2 and §8 (three independent comparisons) |
| Storage path never leaves the server | Run A §3 (`storage_key` absent) |
| Executables refused | Run A §4, Run B §4 (`blocked_extension`) |
| Extension alone is not trusted | Run A §4 (text renamed to `.pdf`) |
| Declared MIME is not trusted, but a wrong claim is still caught | Run A §4 (`mime_mismatch`) + §3b (`octet-stream` accepted) |
| 10 MB limit is a `413`, not a `422` | Run A §4 (`limit_bytes: 10485760`) |
| Duplicate bytes are refused per project, and the second copy is deleted | Run A §4, §4b, Run B §6 |
| A traversing filename cannot influence the path | Run A §4c |
| Only `category` and `description` are writable | Run A §7, Run B §10 |
| Engineer without project access gets 404 | Run A §8 |
| Engineer may edit only their own upload | Run A §8 (`not_your_evidence`) |
| Engineer may not delete | Run A §8 (`insufficient_role` from the dependency) |
| Viewer reads and downloads, cannot write | Run A §9 |
| Guessing an id does not grant access | Run A §10 (404 for read/download/list) |
| Missing token is 401 | Run A §10b |
| A missing file is a clean 404, never a truncated 200 | Run A §11 (`storage_missing`) |
| Delete keeps the two stores consistent, and prunes the folder | Run A §12-13 |
| PowerShell's `-Form` uploads work | Run B §1, §3 |
| Phase 5 rows survived | Run A §1 and the final database check |
