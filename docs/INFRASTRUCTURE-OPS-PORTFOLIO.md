# Infrastructure Operations Portfolio — TransitionProof

How this project maps to an Infrastructure Specialist / Infrastructure Operations role
(Kyndryl-style: Linux and Windows basics, IP/DNS/DHCP, SSH, server health monitoring,
CPU/RAM/disk alerts, cloud fundamentals, IAM, storage, backup and restore, incident
troubleshooting, SOPs, monitoring tools), plus the interview material to present it.

> What this is: a real, tested web application (FastAPI + React + PostgreSQL) with real
> infrastructure around it — container images, Terraform, CI, and hands-on operations labs.
> What it is not: a production service. The AWS stack has been planned and validated, never
> applied; the incidents are constructed teaching cases.

---

## 1. Skill → evidence map

| Responsibility | Where it is demonstrated | What you can show in 60 seconds |
|---|---|---|
| Linux administration | `labs/linux-ops/` (4 bash scripts), backend/frontend Dockerfiles, compose | `health_check.sh` reading `/proc/stat` twice for a real CPU %, `MemAvailable` for memory; `process_top.sh`; `bash -n` + `shellcheck` clean |
| Windows basics | `labs/networking/README.md` command sheet (ipconfig, tracert, netstat, Test-NetConnection, Resolve-DnsName, Task Scheduler note); the project runs and is tested on Windows | Side-by-side Linux/Windows commands for address, route, port and DNS checks |
| IP / DNS / DHCP networking | `labs/networking/README.md`: subnet table (/24, /25, /30), private ranges, gateway, DNS record types, DHCP DORA, ports, firewall; 6 exercises with answers | Explain why a 169.254.x.x address means DHCP failed; /25 has 126 usable hosts |
| SSH | `labs/linux-ops/README.md` (ssh-keygen, ssh-copy-id, 700/600 permissions, sshd -t, troubleshooting order); INC-006 | Diagnose "Permission denied (publickey)" from `journalctl -u ssh`: StrictModes on a 777 home |
| Server health monitoring | `labs/linux-ops/health_check.sh`; `labs/monitoring/` Grafana dashboard | Four-panel host view: API reachable, node_exporter up, probe latency, CPU/memory/disk time series |
| CPU / RAM / disk alerts | `labs/monitoring/prometheus/alerts.yml` (9 rules with `for:` durations and severities); `README.md` runbooks | Show `HostHighCpuLoad` rule and walk the runbook: confirm → top process → renice/kill → verify alert clears |
| Cloud fundamentals | `terraform/` (VPC, subnets, NAT, ALB, ECS Fargate, RDS, S3, KMS, Secrets Manager, CloudWatch, ACM/Route 53, ECR) — validated with `fmt`/`validate`/offline plans, never applied | Point at the plan output and the module table; explain why NAT and ALB dominate the bill |
| IAM | `terraform/modules/compute/main.tf`: execution role vs task role; `app_secrets` module; `terraform/modules/security` | Least privilege example: execution role reads one secret ARN + `kms:Decrypt`; task role has S3 + KMS only, no Secrets Manager |
| Storage | `backend/app/services/s3_storage.py` + `config.py` (`S3_ENDPOINT_URL`, `S3_REGION=auto`, path style); Terraform bucket (versioning, SSE-KMS, public access block) | Same S3 code runs on AWS S3, Cloudflare R2 and a local S3-compatible server; `tests/test_s3_storage.py` (37 tests) |
| Backup and restore | `labs/backup-restore/` (backup.py, verify_backup.py, restore_drill.py); README with `pg_dump`/`pg_restore` and 3-2-1 | Run the drill live: backup → verify → tamper detected → restore refuses non-empty target |
| Incident troubleshooting | `labs/incidents/` six tickets; `labs/monitoring/README.md` runbooks | Walk INC-003 (disk 96 %): df → du → lsof +L1 → truncate live log → max-size limit |
| SOPs / documentation | `labs/*/README.md`, runbooks in monitoring README, incident template, this document, `docs/TRANSITIONPROOF-COMPLETE-GUIDE.md` §12–§14 | Show an alert's runbook link from `alerts.yml` to the README anchor |
| Monitoring tools | Prometheus, Grafana provisioning, node_exporter, blackbox_exporter, PromQL panels | Explain `probe_success`, `rate(node_cpu_seconds_total{mode="idle"}[5m])`, `up` |
| Automation / CI | `.github/workflows/ci.yml` (7 read-only jobs + optional publish), `labs` job, `scripts/secret_scan.py`, `check_setup.py` | Show the labs job: bash -n, shellcheck, pytest for configs and the backup drill |
| Application background | FastAPI, SQLAlchemy/Alembic, React/TS, PostgreSQL, Playwright | 445 backend tests, 81 frontend tests, 12 E2E — evidence the app is not a mock |

---

## 2. The 2-minute project explanation

*(~280 words, about 2 minutes at a calm pace. Adapt the first sentence to the role.)*

"TransitionProof is a web platform that answers one question for infrastructure migrations:
is this environment ready for production, and what evidence proves it? Users create a
migration project, upload the evidence — server inventories, configuration exports — and
the application runs verification rules, detects drift, scores readiness and produces a PDF
report.

I built it end to end: a FastAPI backend with PostgreSQL and 445 tests, a React and
TypeScript frontend with 81 tests, and Docker images built in CI.

For this infrastructure role, the part I want to highlight is the operations side. The
application has real infrastructure around it: Terraform for VPC, ECS Fargate, RDS, S3,
KMS, IAM and ALB, with least-privilege roles — the task execution role can read exactly
one secret and decrypt with one key; the application role cannot read secrets at all. A
GitHub Actions pipeline with a real PostgreSQL service validates code, migrations, security
audits, Terraform plans and both Docker images.

Around it I built labs I actually use to practise: bash scripts that measure CPU from
/proc/stat and memory from MemAvailable with warning and critical exit codes; a local
Prometheus and Grafana stack with eight alert rules — CPU, memory, disk, API availability —
each wired to a written runbook; six incident tickets, from a 502 after a bad config to a
disk at 96 % because of container logs, each with the investigation commands, root cause,
verified resolution and prevention; a networking cheat sheet with exercises; and a
backup-and-restore drill that hashes every file, checks SQLite integrity and row counts, and
refuses to overwrite a non-empty directory.

Everything is in the repository — labs folder, runbooks, and the CI job that checks them. I
can walk through any incident live."

---

## 3. Ten technical interview questions with answers

**Q1. A user opens `https://app.example.com` — what happens at the infrastructure level?**
DNS resolves the name (A/AAAA record, cached per TTL) → the client opens a TCP connection to
port 443 (routing, security group/firewall must allow it) → TLS handshake presents the
certificate and negotiates encryption → HTTP request reaches the load balancer, which forwards
to a healthy target (ECS task / uvicorn) → the app queries the database and answers.
Troubleshooting follows the same order: name, port, TLS, HTTP status, application log.
*In this project:* ALB listener 443 → target group health check `/api/v1/health`; blackbox
exporter probes the same endpoint from outside the process.

**Q2. CPU on a Linux server is at 97 %. Walk me through it.**
Confirm it is sustained, not a spike (`uptime` load average, `vmstat 1 5`, Grafana panel over
5 m). Find the process: `ps -eo pid,%cpu,%mem,etime,args --sort=-%cpu | head` or the lab's
`process_top.sh`. Look at parent and age (`ps -o pid,ppid,etime,args -p <pid>`) to tell a
batch job from a runaway loop. Reduce impact with `renice`/`ionice` if it is legitimate; stop
the parent service cleanly and `kill` (SIGTERM) the PID if it is not. Verify CPU falls and
the alert resolves after its `for:` period. Prevention: systemd `CPUQuota=`, container CPU
limits, scheduling, and a warning at 80 % before the 95 % critical.
*In this project:* INC-002 (`gzip -9` backup during business hours), `HostHighCpuLoad` rule.

**Q3. The disk is 96 % full. What do you do?**
`df -h` to see which filesystem, `du -xh --max-depth=1 / | sort -h | tail` to find the growth,
`lsof +L1` for deleted files still held open (space shows in df but not du). Common causes:
application or container logs, journald, old backups, package cache. Fix the cause (e.g. a
restart loop writing logs), free space safely — *truncate* a live log, never `rm` it — then
verify `df` and the alert. Prevention: log rotation / Docker `max-size`, journal
`SystemMaxUse`, retention on backups, an alert at 85 %.
*In this project:* INC-003, `HostDiskSpaceLow` (85 %) and `HostDiskSpaceCritical` (95 %).

**Q4. How do you check whether a service is running and which port it listens on?**
`systemctl status <unit>` (state, last exit, recent log lines) and `systemctl is-active`;
`journalctl -u <unit> -n 50` for why it failed; `ss -ltnp 'sport = :8000'` to see whether
anything listens and which process owns the port. "Connection refused" means reachable host
but nothing listening; a timeout usually means firewall/security group. Windows equivalents:
`Get-Service`, `Get-NetTCPConnection -LocalPort 8000`. *In this project:* `service_check.sh`,
INC-001.

**Q5. Explain Linux permissions 640 and 750, and why SSH refuses a key with "bad ownership or modes".**
640 = owner read/write, group read, others none; 750 = owner rwx, group rx, others none; 700
for `~/.ssh`, 600 for `authorized_keys`. OpenSSH's StrictModes refuses `authorized_keys` when
the home directory or `.ssh` is group/world-writable or not owned by the user — that protects
against another local user adding a key. The sshd log says
`Authentication refused: bad ownership or modes for directory /home/priya`; fix with
`chown -R priya:priya /home/priya`, `chmod 750 /home/priya`, `700 .ssh`, `600 authorized_keys`,
no restart needed. *In this project:* INC-006, `linux-ops/README.md`.

**Q6. What is a subnet mask and a default gateway? How many hosts fit in a /25?**
The mask splits the 32-bit address into network and host parts; a /25 keeps 25 bits for the
network, leaving 7 bits = 128 addresses; minus the network and broadcast addresses that is
**126 usable hosts**. The default gateway is the router packets go to when the destination is
outside the host's subnet (`ip route` → `default via …`). Private ranges: 10/8, 172.16/12,
192.168/16. A 169.254.x.x address means DHCP failed.

**Q7. "The app works by IP but not by name." How do you troubleshoot?**
That isolates name resolution. `nslookup` / `Resolve-DnsName` on the client; check the
resolver (`resolvectl status`, `/etc/resolv.conf`, `ipconfig /all`); `getent hosts <name>`;
confirm the record on the DNS server. Distinguish "unknown host" (name resolution) from
"connection refused" (reachability). Common causes: wrong DNS server IP after a network
change, expired/incorrect record, firewall blocking UDP/TCP 53. *In this project:* INC-004
(stale resolver in `/etc/resolv.conf`), `blackbox-http` probe.

**Q8. How do you know a backup is good?**
Because a restore was tested, not because the job said "success". A backup is verified by
restoring into a clean environment and comparing data — checksums and row counts, not just
file size. Define RPO (how much data you can lose — backup frequency) and RTO (how fast you
must be back). Keep 3 copies on 2 media with 1 off-site. Monitor backup **age** and exit
code; a silent failure is the classic incident.
*In this project:* `labs/backup-restore/` (manifest with SHA-256, `PRAGMA integrity_check`,
per-table row counts, verify, restore drill; refusal to overwrite non-empty target) and INC-005.

**Q9. What does least privilege look like in practice? Give an AWS example from this project.**
Give each identity only the actions and resources it needs. In this project the ECS
**execution role** (used by the agent, not the app) has the AWS-managed ECS policy plus one
inline policy: `secretsmanager:GetSecretValue` on one secret ARN and `kms:Decrypt` on one key.
The **task role** (the application's own identity) has only S3 object actions on its bucket
and KMS for SSE — deliberately no Secrets Manager permission, because the agent injects
`DATABASE_URL` and `SECRET_KEY` at task start. The database secret stays for operators only.
*In this project:* `terraform/modules/compute/main.tf`, `modules/app_secrets/main.tf`.

**Q10. What would you monitor on a production Linux server, and how would you respond?**
Host: CPU (user/system/iowait), memory available, per-mount disk usage and growth, load
average per CPU, network errors, filesystem read-only. Service: up/down, latency, error rate,
process restarts. Logs: error rate, OOM kills. Alerts have a severity, a `for:` duration to
avoid flapping, and a runbook link. Response: acknowledge, confirm the alert is real, check
the dashboard and logs, mitigate (restore service, free resource), verify the alert clears
and the service is healthy, then write the incident ticket with root cause and prevention.
*In this project:* `labs/monitoring/alerts.yml` (8 rules), Grafana dashboard, six runbook
sections and six sample tickets (INC-001…006).

---

## 4. Troubleshooting demonstration guide (15 minutes, screen-share)

Prepare once: run `labs/tests` (proves the drill), and on Linux/WSL have `labs/linux-ops`
executable. Say what you are about to do, then narrate each command's purpose before its
output. The goal is a calm, repeatable method — not speed.

### Demo A — "CPU is high" (5 minutes)

1. Show the alert rule in `labs/monitoring/prometheus/alerts.yml` (`HostHighCpuLoad`, `for: 5m`,
   `severity: warning`) and open the matching runbook (`monitoring/README.md#runbook-high-cpu`).
2. Generate load safely: `for i in $(seq "$(nproc)"); do yes > /dev/null & done; sleep 15`.
3. `./health_check.sh` — point out its wording `[WARN] CPU busy is …%` and exit code `$?` = 1
   (a script that cron can alert on). Then `./process_top.sh 5` shows the `yes` processes.
4. "Mitigation": `pkill yes`, re-run `health_check.sh` → `[OK]`, `echo $?` = 0.
5. Say the prevention line: scheduling, `nice`/`ionice`, CPU limits, 80 % warning ahead of 95 % critical.
   Mention INC-002 as the real-shaped version.

### Demo B — "The service is down" (5 minutes)

1. Stop the backend (Ctrl-C the uvicorn window or `docker compose stop backend`).
2. Show the probe failing: `curl -i http://localhost:8000/api/v1/health` → connection
   refused; in Prometheus `probe_success` → 0, alert `TransitionProofApiDown` pending/firing at
   `http://localhost:9090/alerts`.
3. Walk the triage: `service_check.sh --ports 8000 …` / `docker compose ps` /
   `docker compose logs --tail 50 backend`. On a real host `systemctl status` + `journalctl -u`.
   Name the likely causes: config refused at start (INC-001: production needs a real
   `SECRET_KEY` — show `check_setup.py`), database unreachable, port in use (`ss -ltnp`).
4. Restart, show `/api/v1/health` 200 and `probe_success` = 1; explain the alert clears after
   its `for:` window, and that monitoring measured what users feel (a black-box probe), not
   just "is the process alive".

### Demo C — "Is the backup restorable?" (5 minutes)

1. Create a small sandbox (commands in `labs/backup-restore/README.md`) or just run
   `python -m pytest labs/tests/test_backup_restore.py -v` and narrate the four tests.
2. Live: `backup.py` → show `manifest.json` (sha256 per file, `integrity: ok`, row counts,
   Alembic revision). `verify_backup.py` → `VERIFY OK`.
3. Tamper: append a byte to a backed-up file → `verify_backup.py` → `VERIFY FAILED … sha256
   mismatch` (tamper detection).
4. `restore_drill.py` into a new directory → `RESTORE OK`; run it again against the same
   directory → `RESTORE REFUSED … non-empty directory` (protects live data).
5. Close with INC-005: the backup that "succeeded" for two nights by failing silently, and
   the alert you would add: newest backup older than 26 hours.

### If asked "have you done this on a real server?"

Be exact: the application, its tests, CI, Terraform plans, the backup/restore drill and the
lab tests were executed; the monitoring stack needs Docker (not present on the authoring
machine, validated statically and ready with `docker compose up`); the AWS stack was planned
and never applied; the incident tickets are simulated. Then offer to run Demo A on a WSL/VM
you control.

### Screenshots to capture on your machine (not committed here)

Take them yourself when you run the labs, so they show your environment:

| File to save under `docs/screenshots/` | What it should show |
|---|---|
| `grafana-overview.png` | Grafana "TransitionProof - Infrastructure overview": API reachable green, CPU/memory/disk graphs |
| `prometheus-alerts-firing.png` | `http://localhost:9090/alerts` with `HostHighCpuLoad` or `TransitionProofApiDown` Firing |
| `health-check-output.png` | Terminal running `health_check.sh` (one OK run, one WARN run with `echo $?` = 1) |
| `incident-ticket.png` | Your incident notes or ticketing tool for INC-003 written as the template |
| `backup-restore-drill.png` | Terminal: `backup.py` → `verify_backup.py` → `restore_drill.py` → refusal message |

Guidelines: terminal font ≥ 14 pt, hide hostnames/usernames you do not want public, crop to
the relevant panel, and caption each image with what the viewer should notice. Do not
fabricate a screenshot; an honest "Docker was not available here, here is my run on X" is
stronger than a mocked one.
