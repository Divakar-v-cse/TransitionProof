# Infrastructure Operations Labs

Hands-on infrastructure practice built around TransitionProof: shell tooling for Linux
hosts, a Prometheus + Grafana monitoring stack, six incident tickets, networking notes and
exercises, a working backup/restore drill, and the automation/CI notes that tie it
together. Everything runs locally and free; nothing here touches AWS.

| Lab | Directory | What is inside | Executed here? |
|---|---|---|---|
| Linux operations | [`linux-ops/`](linux-ops/README.md) | 4 read-only bash scripts (health, processes, services/ports, accounts+SSH), user/permission and SSH runbooks | `bash -n` and `shellcheck 0.12.0` clean on all four scripts; scripts target Linux `/proc`, `systemctl`, `ss` (not run on the Windows authoring machine) |
| Monitoring | [`monitoring/`](monitoring/README.md) | Docker Compose: Prometheus, Grafana (provisioned dashboard), node_exporter, blackbox_exporter; 8 alert rules with runbooks | YAML/JSON parsed and asserted by `labs/tests` (22 tests); not started here because Docker is not installed on this machine — first start is the acceptance test |
| Incidents | [`incidents/`](incidents/README.md) | 6 full tickets (502 outage, high CPU, disk full, DNS failure, failed backup, SSH permission denied) + register with severities, impact, status, resolution | Documented scenarios; rehearsed via the monitoring runbooks and commands in each ticket |
| Networking | [`networking/`](networking/README.md) | IP/subnet/gateway, DNS, DHCP, ports, firewall notes; Linux + Windows command sheet; 6 exercises with answers | Read-only commands; answers included |
| Backup and restore | [`backup-restore/`](backup-restore/README.md) | `backup.py`, `verify_backup.py`, `restore_drill.py` — SQLite online backup + files, SHA-256 manifest, verified restore into a new directory | **Executed** end-to-end by `test_backup_restore.py` (4 tests: round trip, refusal to overwrite, tamper detection, files-only) |
| Automation and CI | [`automation/`](automation/README.md) | Review of Dockerfiles, Compose, Terraform and GitHub Actions; what the `labs` CI job checks; what was deliberately not changed | `actionlint` 1.7.7 exit 0 on the workflow; the new `labs` job has not run on GitHub yet (push pending) |
| Tests | [`tests/`](tests/test_labs.py) | pytest: shell syntax/shellcheck, monitoring config + alert runbooks, incident completeness, networking coverage, backup drill | **`python -m pytest labs/tests -q` → 22 passed** |

## Quick start

```bash
# 1. Static + real checks that need no Docker or Linux
python -m pip install pytest pyyaml shellcheck-py       # shellcheck-py only if you want the lint
python -m pytest labs/tests -q

# 2. The backup / restore drill (runs anywhere Python 3.12 runs)
python labs/backup-restore/backup.py --source <app-data-dir> --dest <backup-root>
python labs/backup-restore/verify_backup.py --backup <backup-dir>
python labs/backup-restore/restore_drill.py --backup <backup-dir> --target <new-empty-dir>

# 3. Linux scripts (on a Linux VM or WSL)
cd labs/linux-ops && chmod +x *.sh && ./health_check.sh && ./process_top.sh 10
./service_check.sh --ports 22,443 ssh nginx && sudo ./user_audit.sh

# 4. Monitoring demo (needs Docker; backend on the host port 8000)
cd labs/monitoring && GRAFANA_ADMIN_PASSWORD='local-only' docker compose up -d
# http://localhost:9090 (Prometheus)  and  http://localhost:3000 (Grafana)
```

## How the labs connect to the application

- The monitoring blackbox probe hits the real `GET /api/v1/health` of the FastAPI backend;
  the alert `TransitionProofApiDown` is about this application, not a toy service.
- INC-001 and INC-002 reference real project controls: `check_setup.py`, the production
  `SECRET_KEY` guard, the Dockerfile `HEALTHCHECK`, the `alerts.yml` thresholds.
- The backup drill mirrors the deployment's data shape (SQLite + evidence files in dev;
  `pg_dump` + object storage in deployment — see `backup-restore/README.md`).
- The `labs` job in `.github/workflows/ci.yml` runs these checks on every push.

## Honest scope notes

- The incidents are constructed teaching cases with illustrative command output, not
  captured production logs; the README of each lab says so.
- The monitoring stack was validated statically here, not launched — Docker is not installed
  in the authoring environment. Its README includes `promtool` commands and a smoke checklist
  for the first run.
- The Linux scripts are lint-verified and targeted at Linux; they were not executed on
  Windows (they read `/proc` and call `systemctl`/`ss`).
