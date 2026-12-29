# Migration Workflow — from inventory to signed-off cutover

A migration runs through six stages in TransitionProof. Each stage is a real API call and
each result is stored, so the history is auditable.

```
 inventory ──► dependencies ──► risk ──► rollback readiness ──► pre-cutover ──► (cutover) ──► post-cutover ──► executive report
   (Module A)     (Module B)   (Module C)     (Module G)          (Module D)                  (Module E)           (Module J)
```

## Stage 0 — Project and evidence

Create the migration project (`POST /api/v1/projects`), then upload evidence
(`POST /api/v1/projects/{id}/evidence`). Existing evidence handling is unchanged: SHA-256
checksum on upload, duplicate detection, type validation, download through the API only.
Evidence count feeds the risk rules and both validations.

## Stage 1 — Infrastructure inventory (Module A)

`POST /api/v1/projects/{id}/infrastructure` adds one record; `POST .../import` accepts a CSV
with the column order documented in `API_DOCUMENTATION.md`. Both estates live in one
project: `side=source` for the estate as it is today, `side=target` for the destination.
The same `name` on both sides is how the validators pair them.

Minimum useful fields: `name`, `resource_type`, `environment`, `side`; for servers/VMs add
`os_name`, `cpu_cores`, `ram_gb`, `storage_gb`; on target resources set
`encryption_at_rest`, `network_verified` and `health_status` once you have actually checked
them. Leave them null until then — null is reported as *unverified*.

## Stage 2 — Dependency mapping (Module B)

`POST /api/v1/projects/{id}/dependencies` with `source_id` (the component that depends) and
`target_id` (what it depends on). `GET .../dependency-graph` returns nodes, edges, cycles,
missing dependencies, the top high-impact components and the edges for drawing a diagram.
`GET /api/v1/infrastructure/{id}/impact` answers "if this fails, what depends on it?"

## Stage 3 — Risk assessment (Module C)

`GET /api/v1/projects/{id}/migration-risk` runs the ten rules over inventory, dependencies,
backups, evidence count and rollback status. Response: score, severity, findings with
explanation, remediation and evidence, and the full list of rules checked.

## Stage 4 — Backup and rollback readiness (Modules F, G)

For every production source resource that needs a backup (server, VM, database, storage):

1. `POST /api/v1/projects/{id}/backups` record (`backup_name`, `checksum_sha256`,
   `taken_at`, `restore_tested`).
2. `POST /api/v1/backups/{backup_id}/verify` with the SHA-256 you recomputed from the
   artifact. A mismatch returns 409; a match stamps `verified_at`.
3. `POST /api/v1/backups/{backup_id}/restore-test` once a restore has actually been tried.
4. `GET /api/v1/projects/{id}/backup-alerts` lists missing, failed, unverified, untested
   and stale backups.

Rollback readiness: `POST /api/v1/projects/{id}/rollback-assessments` with six booleans
(plan documented, previous configuration available, backup available, recovery procedure
documented, dependencies identified, recovery verified). `ready` only when all six are true.
Nothing is executed by this module: it is a readiness record, not an action.

## Stage 5 — Pre-cutover validation (Module D)

`POST /api/v1/projects/{id}/pre-cutover-validation` evaluates ten checks:

| Check | Fails when | Stays unverified when |
|---|---|---|
| source_inventory_completeness | no source resources, or a production resource lacks CPU/RAM/storage (OS for servers/VMs) | — |
| target_infrastructure_readiness | a production source resource has no target counterpart | — |
| cpu_ram_capacity | target CPU or RAM smaller than source | target values missing |
| storage_capacity | target storage smaller than source | no storage recorded / target missing |
| network_connectivity | any target production resource `network_verified=false` | any is null |
| application_dependencies | cycles, or an application with no path to database/storage | — |
| backup_availability | a required resource has no valid backup | — (unverified/untested backup = warning) |
| security_configuration | target resource `encryption_at_rest=false` | any is null |
| migration_evidence_completeness | zero evidence items | — (1–2 items = warning) |
| rollback_plan_availability | no assessment, or status not ready | — |

Decision: any **failed** check → `no_go`. Otherwise any warning/unverified →
`go_with_conditions`. All passed → `go`. A risk severity of `critical` forces `no_go` even
if the checks alone would allow a conditional GO. The response includes `decision_reason`,
per-check `detail` and `evidence`, and counts.

The demo project for the 100-server scenario returns **GO** with 10/10 checks passed; the
missing-backup scenario returns **NO-GO** with `backup_availability=failed`.

## Stage 6 — Cutover, then post-cutover validation (Module E)

After the target estate is live, update target records with observed `health_status`
(`healthy`/`degraded`/`down`), `network_verified`, and target backup records. Then
`POST /api/v1/projects/{id}/post-cutover-validation` evaluates eight checks: configuration
consistency, application availability, service health, data integrity (target backups
verified and restore-tested), storage availability, network connectivity, dependency
availability (no target→source dependencies, no cycles), required security settings.

Outcome: any failed → `failed`; else any unverified → `unverified`; else any warning →
`passed_with_warnings`; else `passed`. **An unverified check never produces `passed`.**

## Stage 7 — Executive report (Module J)

`GET /api/v1/projects/{id}/executive-report?format=json|csv|pdf` contains: project
overview, inventory summary, risk assessment, pre-cutover results, post-cutover results,
backup verification, rollback readiness, evidence summary, outstanding high/critical risks
and recommended next steps.

## Guarantees along the whole workflow

- Every validation run is appended to `cutover_validations`; nothing is overwritten, so a
  later GO does not erase an earlier NO-GO.
- Every write endpoint records an audit row (`audit_logs`).
- Access control is inherited from the project: viewers read, engineers write, outsiders
  see 404.
