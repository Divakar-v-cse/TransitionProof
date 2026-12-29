# Migration Risk Intelligence Engine

The engine is a **rules table**, not a model. There is no training, no probability, no
randomness: the same project data always produces the same findings. Every finding names
the rule, the severity, a plain-language explanation, a recommended remediation and the
evidence it read. This is what makes the result defensible in a change review.

Code: `backend/app/migration/risk_rules.py` · API: `GET /api/v1/projects/{id}/migration-risk`

## Scoring

| Severity | Weight per finding |
|---|---|
| low | 3 |
| medium | 8 |
| high | 20 |
| critical | 40 |

`score = min(100, sum(weights))`. Overall severity is never lower than the worst finding:

- any critical finding → **critical**
- any high finding, or score ≥ 40 → **high**
- any medium finding, or score ≥ 12 → **medium**
- otherwise → **low**

## The ten rules

| # | Code | What it checks | Severity | Example remediation |
|---|---|---|---|---|
| 1 | `missing_backup` | every production source server / VM / database / storage has at least one backup with status `valid` | high | take and verify a backup for each listed resource |
| 2 | `configuration_mismatch` | paired source/target resources (same name) differ in OS, CPU or RAM | medium | confirm the difference is intended or correct the target |
| 3 | `unsupported_os` | OS name matches an out-of-support marker (CentOS ≤8, Windows Server 2008/2012, Ubuntu 16/18, RHEL ≤7) | high | upgrade or record an approved exception |
| 4 | `missing_application_dependency` | an application has no dependency path to any database or storage resource | high | add the missing edges and re-run the graph |
| 5 | `incomplete_migration_evidence` | 0 evidence items (high) or fewer than 3 (medium) | high / medium | upload the remaining evidence |
| 6 | `storage_capacity_mismatch` | target storage smaller than source (high) or target storage unrecorded (medium) | high / medium | resize target or record its size |
| 7 | `security_configuration_issue` | any production resource `encryption_at_rest=false` (high) or target value null (medium) | high / medium | enable encryption, record it |
| 8 | `network_connectivity_issue` | target production `network_verified=false` (high) or null (medium) | high / medium | fix firewall/routing, re-test |
| 9 | `incomplete_rollback_plan` | no rollback assessment, or latest status not `ready` | high | complete the six rollback items |
| 10 | `unverified_data_integrity` | a `valid` backup without checksum, `verified_at` or restore test | high | verify checksum, run a restore test |

## Inputs it reads

`infra_resources`, `infra_dependencies`, `migration_backups`, the count of `evidence` rows
for the project, and the latest `rollback_assessments` row. It never invents data: a field
that is null produces at most a *medium, unverified* finding, not a pass.

## How it feeds the GO / NO-GO decision

`POST /api/v1/projects/{id}/pre-cutover-validation` runs the engine alongside its ten
checks. If the risk severity is `critical`, the decision is forced to `no_go` even when
every individual check passed — "critical unresolved risks must prevent GO".

## Worked example (SIMULATED scenario 2)

12 source servers backed up, database and storage without backups, evidence ×3, rollback
ready:

- `missing_backup` — high, evidence `{count: 2, resources: ["sim-db-01", "sim-san-01"]}`,
  score 20, overall **high**.
- Pre-cutover: 9 passed, 1 failed (`backup_availability`), decision **NO-GO**.

## Extending a rule

Add a function to `evaluate()` that appends `_finding(code, title, severity, explanation,
remediation, evidence)` and add the code/title to `RULES_CHECKED`. Keep the pure
`evaluate(...)` signature: it has no database access, which is why it can be unit-tested
and reasoned about without a running system.
