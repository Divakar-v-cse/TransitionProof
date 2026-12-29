# Advanced Assurance Capabilities (Phase K)

Eight capabilities layered on top of the Migration Assurance modules. Everything is
rules-based and explainable: least-squares trend, z-score anomaly, fixed thresholds and
weighted tables. **Nothing here executes a command, changes a configuration, performs a
recovery action or creates a cloud resource.** Predictions are estimates, never confirmed
failures.

Code: `backend/app/migration/advanced.py` · API: `backend/app/api/v1/advanced.py`
Tables (Alembic `c9d4e2f6a8b1`): `resource_metrics`, `alerts`, `incidents`, `dr_test_runs`,
`security_assessments`.

| # | Capability | Endpoints (prefix `/api/v1`) |
|---|---|---|
| 1 | Dependency intelligence & failure simulation | `GET /projects/{id}/dependency-intelligence`, `POST /projects/{id}/dependency-intelligence/simulate-failure` |
| 2 | Predictive failure detection | `POST /projects/{id}/metrics`, `GET /projects/{id}/predictions` |
| 3 | Alert correlation | `POST /projects/{id}/alerts`, `POST /projects/{id}/alerts/correlate`, `GET /projects/{id}/alerts`, `GET /projects/{id}/incidents`, `GET /incidents/{id}`, `PATCH /incidents/{id}/status` |
| 4 | DR simulator | `POST /projects/{id}/dr-simulations`, `GET /projects/{id}/dr-simulations` |
| 5 | Security assessment | `POST /projects/{id}/security-assessment`, `GET /projects/{id}/security-assessment` |
| 6 | Cost optimisation | `POST /projects/{id}/cost-analysis` |
| 7 | Troubleshooting assistant | `GET /incidents/{id}/troubleshooting`, `POST /incidents/{id}/troubleshooting/approvals` |
| 8 | Migration confidence score | `GET /projects/{id}/migration-confidence` |

Authorisation follows the existing rules: reads need project visibility, writes need
engineer/admin edit rights; non-members get 404.

---

## 1. Infrastructure dependency intelligence

Builds on the directed graph `source_id → target_id` ("source depends on target").

- **Critical components**: for each node, `affected_count` = number of transitive
  dependents, `production_affected` = of those, how many are production;
  `criticality_score = affected_count + 2 × production_affected`. `single_point_of_failure`
  is true when at least three components depend on it transitively.
- **Cycles / missing dependencies**: DFS colouring and "application has no path to a
  database or storage" (see `docs/RISK_ENGINE.md`).
- **Failure simulation** (`simulate-failure`): returns every downstream dependent with side
  and environment; `severity_estimate` is `critical` when ≥5 production resources or a
  production database are affected, `high` for ≥2 production resources, `medium` for one,
  else `low`. Response states `executed_actions: []`.

## 2. Predictive failure detection

Historical samples per resource and metric (`cpu_percent`, `memory_percent`,
`disk_percent`, `availability_percent`; 0–100) are stored in `resource_metrics`.

Per series (needs ≥3 samples):

| Signal | Method | Output |
|---|---|---|
| Trend | least-squares slope over time (units per hour) | `trend_per_day`, projected hours to threshold |
| Anomaly | `z = (last − mean) / population_stddev`; anomaly when `|z| ≥ 3` | `anomaly_detected`, `z_score` |
| Threshold | CPU ≥ 80, memory ≥ 85, disk ≥ 85, availability ≤ 99 | `threshold_breached_now` |
| Forecast | only when moving toward the threshold and within 14 days | `forecast_hours_to_threshold`, `forecast_days_to_threshold` |
| Confidence | low < 12 samples, medium < 48, high ≥ 48 | `confidence` |

`predicted_risk`: **high** if already breached or forecast within 72 h; **medium** if
forecast within 14 days or a statistical anomaly without breach; otherwise **low**;
fewer than 3 samples → `insufficient_data` / `unknown`.

Every prediction carries `prediction: true` and a note that it is a statistical estimate,
not a confirmed failure. Recorded incidents and validated checks remain the only source of
"confirmed" state.

## 3. Intelligent alert correlation

`POST /alerts/correlate` processes alerts that have no incident yet, in time order:

1. **Window**: 30 minutes between an alert and the incident's last alert.
2. **Connectivity**: an alert joins an incident if its resource is the same as, upstream of
   or downstream of any resource already in that incident (dependency graph). Disconnected
   alerts form a new incident.
3. **Duplicates**: same resource + same alert type inside an incident within 15 minutes →
   `is_duplicate = true`. Duplicates stay stored and counted in `alert_count`, but not in
   `unique_alert_count`.
4. **Business impact**: highest environment weight in the incident (production 5, staging 3,
   testing 2, development 1).
5. **Priority score** = `severity_rank × 25 + business_impact × 8 + min(affected_dependents, 10) × 2`
   with severity ranks low 1 … critical 4. Incidents are listed highest priority first.
6. **History**: alerts are never deleted; `GET /projects/{id}/alerts` returns the original
   alert history with `incident_id` and `is_duplicate` flags. Correlation is idempotent:
   alerts already linked are skipped.

## 4. Disaster recovery simulator

`POST /dr-simulations` evaluates a **simulated** test:

- `measured_rto_minutes` = supplied value, or the sum of step durations.
- `measured_rpo_minutes` = supplied recovery-point age (optional).
- Checks: `rto_within_target` (measured ≤ target), `rpo_within_target` (when RPO supplied),
  `steps_verified` (every step marked verified).
- Outcome: `failed` if any check is false; `unverified` if RTO passed but RPO or step
  verification is missing; `passed` only when RTO, RPO and all step verifications pass.
- Stored in `dr_test_runs` as recovery-test evidence with `is_simulated` and
  `executed_actions: []`; the response repeats that no recovery action was executed.

## 5. Security and compliance assessment

`POST /security-assessment` runs fixed rules over the project and stores the result:

| Code | Control category | Severity | Condition |
|---|---|---|---|
| SEC-ENC-001 | Data Protection | high | production resource `encryption_at_rest=false` |
| SEC-ENC-002 | Data Protection | medium | production resource encryption null |
| SEC-NET-001 | Network Security | high | target resource `network_verified=false` |
| SEC-NET-002 | Network Security | medium | target resource connectivity null |
| SEC-BK-001 | Backup and Recovery | high | production resource needs backup, none valid |
| SEC-BK-002 | Recovery Testing | medium | backup not checksum-verified or not restore-tested |
| SEC-OS-001 | Patch and Vulnerability Management | high | out-of-support OS marker |
| SEC-EVD-001 | Audit and Logging Evidence | medium | no evidence uploaded |
| SEC-RB-001 | Business Continuity | medium | rollback not ready / not assessed |

Score = `max(0, 100 − Σ weights)` with weights low 3, medium 8, high 20, critical 40;
severity = worst finding. Control categories are **generic discussion labels**, not mapped
to any certification; the response carries an explicit "not a certification, attestation or
audit opinion" disclaimer.

## 6. Cloud cost optimisation

`POST /cost-analysis` (optional `pricing` overrides). Defaults are clearly labelled
**sample pricing**: CPU $28/core-month, RAM $7/GB-month, storage $0.10/GB-month, target
utilization 60 %, over-provisioning threshold 30 %.

For each target resource with metrics:
`current_monthly_cost = cpu×price_cpu + ram×price_ram + storage×price_storage`.
For each dimension whose **average** utilisation is below the threshold:
`recommended = max(1, ceil(capacity × avg_util / target_utilization))`,
`savings = (capacity − recommended) × unit price`. Nothing is resized; the response lists
current cost, utilisation, recommendation, savings and a note that figures are planning
estimates, not a billing quote. Resources without metrics are counted as skipped.

## 7. Infrastructure troubleshooting assistant

`GET /incidents/{id}/troubleshooting` maps the incident's alert types (`high_cpu`,
`high_memory`, `disk_full`, `service_down`, `network_issue`, `dns_issue`, `backup_failed`,
or a generic fallback) to a numbered plan. Every step has:

- `command` — a concrete Linux/network command template (`<service>`, `<target>` placeholders)
- `reason` — why the step helps
- `read_only` — true for observation commands (`ps`, `free`, `df`, `du`, `lsof`, `ss`,
  `systemctl status`, `journalctl`, `ping`, `nc -vz`, `nslookup`, `ip route`)
- `requires_approval` — true for anything that changes the system (`systemctl restart/stop`,
  `truncate`, re-running a backup)
- `executed` — always `false`

`POST /incidents/{id}/troubleshooting/approvals` records a human decision for a mutating
step in the audit log (`troubleshooting.approval_recorded`). It rejects read-only steps
(no approval needed) and **never runs the command** — the response says `executed: false`.

## 8. Migration confidence score

`GET /projects/{id}/migration-confidence` recomputes the pre-cutover validation and turns
its ten checks into six weighted categories:

| Category | Weight | Checks |
|---|---|---|
| Backup readiness | 20 | `backup_availability` |
| Security posture | 15 | `security_configuration`, `network_connectivity` |
| Dependency integrity | 20 | `application_dependencies` |
| Configuration and evidence | 15 | `source_inventory_completeness`, `target_infrastructure_readiness`, `migration_evidence_completeness` |
| Capacity headroom | 15 | `cpu_ram_capacity`, `storage_capacity` |
| Rollback readiness | 15 | `rollback_plan_availability` |

Per-check score: `passed = 1.0`, `warning = 0.5`, `failed = 0`, `unverified = 0` — missing
data is never treated as successful validation. Category earned = `weight × mean(check
scores)`; total = sum, rounded to one decimal. Bands: high ≥ 90, medium ≥ 75, low ≥ 50,
otherwise very low. `go_blocked` is true when any check failed or the pre-cutover outcome is
`no_go`; `recommendation` mirrors the pre-cutover decision (`go`, `conditional`, `no_go`);
`blocking_checks` and `unverified_checks` name the responsible codes.

A project where every check passes scores 100.0 / high / `go`; removing the backups drops
the backup category to 0 and blocks GO.

## Testing

`backend/tests/test_advanced_assurance.py` (10 tests) covers dependency intelligence and
failure simulation, metric ingestion and all three prediction paths (forecast, anomaly,
breach), correlation grouping/duplicates/priority/history, DR pass/fail/unverified, security
findings and control categories, cost recommendations with sample and user pricing,
troubleshooting approvals without execution, confidence breakdown and GO blocking, RBAC for
viewers, and alert history retention.

## Honest limits

- Metrics arrive through `POST /metrics`; no collection agent is bundled. Any exporter or
  script may feed it, and the statistics do not depend on the source.
- Predictions are simple, transparent statistics on purpose; they are not a capacity
  planning model and do not extrapolate beyond 14 days.
- Cost figures use sample pricing unless you pass your own; they are not a provider quote.
- A seeder for the advanced capabilities is not included; tests build their data through the
  API. The earlier `scripts/seed_migration_demo.py` remains the SIMULATED base demo.
- The new endpoints are API-first; the React UI has not been extended for them.
- No commands or recovery actions are executed, by design; the approval endpoint is an audit
  record only.
