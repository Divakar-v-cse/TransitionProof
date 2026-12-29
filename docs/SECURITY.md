# TransitionProof — Security Considerations

This document covers the controls that exist today, what the new Migration Assurance
modules add, and the limits that remain. It describes an educational/portfolio platform; it
does not claim a certification.

## Authentication and authorisation

- JWT bearer tokens (`Authorization: Bearer …`) with revocation support; Argon2id password
  hashing; production refuses a placeholder `SECRET_KEY` at startup (`Settings` guard).
- Roles: `admin`, `engineer`, `viewer`. Every write endpoint of the new modules uses the
  existing `EngineerUser` dependency (admin or engineer) → 403 for viewers.
- Project scoping: every new endpoint resolves the project through the existing
  `get_project_for_view` / `get_project_for_edit`, so a user who is not the owner or a
  member gets 404 (no existence leak) — verified by tests.
- Child resources (`/infrastructure/{id}`, `/dependencies/{id}`, `/backups/{id}/…`) resolve
  the parent project first and authorise against it (IDOR guard).

## Input validation and injection safety

- All request bodies are Pydantic models with type, length and range constraints
  (`cpu_cores` 0–4096, `ram_gb`/`storage_gb` ≥ 0, names ≤ 150 chars, text fields capped).
- Database access uses SQLAlchemy parameter binding everywhere. Table names in row-count
  queries are quoted identifiers from `sqlite_master` / the stored manifest — never strings
  from a request.
- CSV import validates every cell (enum membership, numeric ≥ 0, boolean vocabulary) and
  reports the first bad row with `422`; rows above 2000 are rejected; unknown columns are
  ignored; duplicate `(side, name)` rows are skipped, not overwritten.
- Checksums must be 64 hex characters; invalid values are rejected with 422 before storage.

## Uploads and evidence (existing, unchanged)

Three-layer file validation on upload, 10 MB limit, opaque `storage_key` (never derived
from the user's filename), SHA-256 stored per file, duplicate `(project, checksum)`
constraint, downloads only through the authorised API. The new modules do not accept file
uploads; they store metadata and reference existing evidence rows.

## Path traversal

- Evidence storage keys are server-generated (`evidence/<project_id>/<uuid>.<ext>`); the
  original filename is metadata only.
- The lab restore script (`labs/backup-restore/restore_drill.py`) rejects manifest entries
  that are absolute or contain `..`, and refuses to restore into a non-empty directory.
- CSV import never writes to disk.

## Audit trail

Every new write endpoint records an `audit_logs` row (actor, project, entity, description):
resource created/updated/deleted, inventory imported, dependency created/deleted, backup
recorded/verified/restore-tested, rollback assessed, pre/post validation executed,
executive report generated. The dashboard exposes the ten most recent rows.

## Secure defaults in the engines

- Missing data is reported as **unverified**, never as passed (three-state columns).
- A critical risk forces NO-GO.
- Backups carry a SHA-256 and a restore-test flag; verification requires the caller to
  supply the recomputed digest and fails with 409 on mismatch.
- Rollback readiness is a checklist only; the platform never executes a rollback, and
  neither module touches real infrastructure.

## Secrets and configuration

- No credential is stored in the new code, tests, seed data or documentation. The demo
  seeder generates a random password at runtime for its demo user and prints it once.
- Existing protections remain: `.env` gitignored, `scripts/secret_scan.py` in CI,
  `pip-audit` with one documented Pillow exception, `npm audit`.

## Known limitations / residual risks

- Login rate limiting and MFA are not implemented (pre-existing).
- The new modules have no dedicated rate limit; they inherit the app's.
- The frontend pages for the new modules are not built yet; the API is the only interface.
- Simulation flag: `is_simulated` is metadata, not a hard barrier — do not load simulated
  records into a real assessment without labelling.
