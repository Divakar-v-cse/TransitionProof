# Demo Guide — five SIMULATED migration scenarios

The demonstration is an enterprise migrating **100 servers from an on-premises datacenter to
a hybrid cloud**. Every record is fictional: names carry `[SIMULATED]` and every resource,
backup and evidence row has `is_simulated=true`. Nothing is a real customer environment.

## 1. Prepare

```bash
cd backend
python -m venv .venv && .venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt -r requirements-s3.txt
# configure .env from .env.example (ENVIRONMENT=development is fine locally)
python -m alembic upgrade head                          # applies 11 revisions incl. b7e3f1c9a2d4
python scripts/seed_migration_demo.py --reset           # seeds the 5 scenarios (idempotent with --reset)
uvicorn app.main:app --reload --port 8000
```

The seeder prints the demo user (created only if no user exists) and a summary table.
Sign in at `/docs` (Authorize) or `POST /api/v1/auth/login`, then call the API below.

## 2. What the seeder builds

| Scenario | Records | What is deliberately wrong | Expected result |
|---|---|---|---|
| 1. Successful migration of 100 servers | 100 source + 100 target servers, app, database, storage, network on both sides; 102 source backups; target backups; 3 evidence items; rollback ready | nothing | pre-cutover **GO**, post-cutover **PASSED**, 10/10 pre checks passed |
| 2. Blocked — missing backup | 12 servers + app/db/storage/network, servers backed up only | database and storage have no backup | pre-cutover **NO-GO**, 9 passed / 1 failed (`backup_availability`), risk `missing_backup` high |
| 3. Configuration drift on targets | 8 servers | target OS CentOS 7 (unsupported), one target 2 vCPU / 8 GB instead of 4/16, another 50 GB instead of 100 GB | pre-cutover **NO-GO**, 8 passed / 2 failed (capacity, storage), risk includes `configuration_mismatch`, `unsupported_os`, `storage_capacity_mismatch` |
| 4. Application dependency missing | 6 servers | target application has no dependency edges to database or storage | pre-cutover **NO-GO**, 9 passed / 1 failed (`application_dependencies`), risk `missing_application_dependency` high |
| 5. Post-cutover data integrity failure | 10 servers | target database backup recorded with status `failed` | pre-cutover **GO**; post-cutover **FAILED** (`data_integrity`), not passed |

Measured output of the last seed run on a scratch SQLite database: 312 resources (all
`is_simulated=1`), 27 dependencies, 148 backup records, 7 validation rows; the summary table
matched the expectations above exactly.

## 3. Walk one scenario end to end (scenario 2)

Replace `$PID` with the project id from `GET /api/v1/projects`.

```bash
# 1. Inventory (100-server scenario is large; scenario 2 is 17 resources)
curl "$BASE/projects/$PID/infrastructure?limit=5"  -H "Authorization: Bearer $TOKEN"

# 2. Dependency map: nodes, edges, no cycles, high impact = storage
curl "$BASE/projects/$PID/dependency-graph" -H "Authorization: Bearer $TOKEN" | jq '{cycles, missing_dependencies, high_impact}'

# 3. Risk: why is this blocked?
curl "$BASE/projects/$PID/migration-risk" -H "Authorization: Bearer $TOKEN" | jq '{score, severity, findings: [.findings[] | {code, severity, remediation}]}'

# 4. Backups: the two resources without one
curl "$BASE/projects/$PID/backup-alerts" -H "Authorization: Bearer $TOKEN" | jq '.alerts[] | {code, resource_name, message}'

# 5. Pre-cutover decision
curl -X POST "$BASE/projects/$PID/pre-cutover-validation" -H "Authorization: Bearer $TOKEN" | jq '{outcome, decision_reason, summary}'

# 6. Executive report (JSON / CSV / PDF)
curl "$BASE/projects/$PID/executive-report?format=pdf" -H "Authorization: Bearer $TOKEN" -o scenario2-report.pdf

# 7. Dashboard across all scenarios
curl "$BASE/migration-ops/dashboard" -H "Authorization: Bearer $TOKEN" | jq '.metrics'
```

What to point out in an interview: the NO-GO is produced by an explicit failed check, not
by a score; the finding names the rule (`missing_backup`) and the exact resources; the same
data re-assessed after adding the two backups returns GO; the report lists the remediation.

## 4. Prove a fix and watch the decision change

On scenario 2, after noting the two missing backups:

```bash
# target staging ids from the infrastructure list (db-01 and san-01 on the source side)
curl -X POST "$BASE/projects/$PID/backups" -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"resource_id": <src-db-id>, "backup_name": "fixed-db-backup", "checksum_sha256": "<64-hex>", "restore_tested": true}'
curl -X POST "$BASE/backups/<backup_id>/verify" -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{"checksum": "<64-hex>"}'
# repeat for the storage resource, then:
curl -X POST "$BASE/projects/$PID/pre-cutover-validation" -H "Authorization: Bearer $TOKEN" | jq '.outcome'   # expect "go"
```

## 5. Demo checklist

- [ ] Seeder ran, all five projects prefixed `[SIMULATED]`
- [ ] Dashboard shows ready / at-risk projects, failed checks, critical risks, recent incidents
- [ ] Scenario 1: GO + PASSED, scenario 2–4: NO-GO, scenario 5: GO then FAILED post-cutover
- [ ] Executive PDF opens and lists risks, both validations, backups, rollback, next steps
- [ ] Say explicitly: "all demonstration data is labelled SIMULATED in the database and in the reports"
