# Monitoring Lab — Prometheus + Grafana, fully local

A docker-compose stack that watches this project (availability and latency) and the Linux
host it runs on (CPU, memory, disk). No cloud account, no paid service, nothing external.

```
backend /api/v1/health  ◀── HTTP probe ──  blackbox-exporter :9115
                                                   ▲ scrapes
host /proc, /sys, /  ──►  node-exporter :9100 ──►  Prometheus :9090 ──► Grafana :3000
                                                        │
                                                        └── alerts.yml (rules evaluated here)
```

| File | Purpose |
|---|---|
| `docker-compose.yml` | Prometheus, Grafana, node_exporter, blackbox_exporter, health checks, named volumes |
| `prometheus/prometheus.yml` | scrape jobs: Prometheus, node-exporter, blackbox HTTP probe of the backend |
| `prometheus/alerts.yml` | 9 alert rules (availability, latency, exporter, CPU ×2, memory, disk ×2) |
| `blackbox/blackbox.yml` | `http_2xx` module (GET, 2xx only) and `tcp_connect` |
| `grafana/provisioning/…` | Prometheus datasource and dashboard provider, loaded at startup |
| `grafana/dashboards/transitionproof-overview.json` | 8 panels: 4 stat tiles + CPU / memory / disk / probe latency |

## Run it

Prerequisites: Docker Desktop or Docker Engine with Compose v2, and the backend reachable on
the host's port 8000.

```bash
# 1. Start the backend so the probe has something to check (terminal 1, repository root)
docker compose up -d backend           # or: cd backend && uvicorn app.main:app --port 8000

# 2. Start the monitoring stack (terminal 2)
cd labs/monitoring
export GRAFANA_ADMIN_PASSWORD='choose-a-local-password'   # local placeholder default is not for shared machines
docker compose up -d
docker compose ps

# 3. Open
#    Prometheus  http://localhost:9090            Status → Targets, Alerts
#    Grafana     http://localhost:3000            admin / the password above
#                Dashboards → TransitionProof → "TransitionProof - Infrastructure overview"
```

Stop with `docker compose down` (keeps volumes) or `docker compose down -v` (removes them).

Quick checks without a browser:

```bash
curl -s "http://localhost:9090/api/v1/query?query=up" | head -c 400
curl -s "http://localhost:9090/api/v1/query?query=probe_success" | head -c 400
curl -s "http://localhost:9090/api/v1/rules" | head -c 400
# config and rule syntax, using the same image as the service:
docker run --rm --entrypoint promtool -v "$PWD/prometheus:/etc/prometheus:ro" \
  prom/prometheus:v3.1.0 check config /etc/prometheus/prometheus.yml
docker run --rm --entrypoint promtool -v "$PWD/prometheus:/etc/prometheus:ro" \
  prom/prometheus:v3.1.0 check rules /etc/prometheus/alerts.yml
```

## What each panel shows

| Panel | PromQL | Healthy looks like |
|---|---|---|
| TransitionProof API reachable | `probe_success{job="blackbox-http"}` | 1 (green) |
| node_exporter up | `up{job="node-exporter"}` | 1 |
| API health probe duration | `probe_duration_seconds{job="blackbox-http"}` | well under 1 s |
| Prometheus up | `up{job="prometheus"}` | 1 |
| CPU busy % | `100 - avg(rate(node_cpu_seconds_total{mode="idle"}[5m]))*100` | under 80 |
| Memory used % | `(1 - MemAvailable/MemTotal)*100` | under 85 |
| Disk used % per mount | `100*(1 - avail/size)` excluding tmpfs/overlay | under 85 |
| API probe latency | `probe_duration_seconds{job="blackbox-http"}` | flat, under 2 s |

## Firing the alerts on purpose (safe simulations)

| Alert | Safe way to trigger it (local lab only) | Revert |
|---|---|---|
| `TransitionProofApiDown` | stop the backend: `docker compose stop backend` (or Ctrl-C the uvicorn window) | start it again |
| `TransitionProofApiSlow` | pause the backend process: `docker compose pause backend` | `docker compose unpause backend` |
| `HostHighCpuLoad` / critical | `stress-ng --cpu 0 --timeout 6m` or, without stress-ng: `for i in $(seq "$(nproc)"); do yes > /dev/null & done`, wait for the rule to hold 5 minutes | `pkill yes` (or Ctrl-C the jobs) |
| `HostHighMemoryUsage` | `python3 -c "x=bytearray(2*1024**3)"` in a throwaway shell on a small VM | close it |
| `HostDiskSpaceLow` | create a *temporary* file: `fallocate -l 5G /tmp/lab-fill.bin`, watch `/` cross 85 %, then delete | `rm /tmp/lab-fill.bin` — never fill the real root to 100 % |
| `NodeExporterDown` | `docker compose stop node-exporter` | `docker compose start node-exporter` |

Alerts are visible at `http://localhost:9090/alerts` (Pending → Firing after the `for:`
duration). There is no Alertmanager in this lab, so nothing is emailed or paged — that is
deliberate; the lab is about detection, triage and recovery.

## Runbooks (what to do when the alert fires)

### Runbook: TransitionProof API down
1. Confirm it is not just the probe: `curl -i http://localhost:8000/api/v1/health` from the
   host; check the Prometheus Targets page for `blackbox-http`.
2. `docker compose ps` (or `systemctl status` on a real host) — is the container running?
   `docker compose logs --tail 100 backend`.
3. Common causes in order of likelihood: the process crashed on start (bad env var —
   `SECRET_KEY`, `DATABASE_URL`, storage config), the database is unreachable, port already
   in use (`ss -ltnp | grep :8000`), host out of memory (see the memory runbook).
4. Fix the cause, restart, then verify: `/api/v1/health` returns 200 and `probe_success`
   returns to 1 within one scrape interval; the alert clears after the next evaluation.
5. Prevention: restart policy (`unless-stopped` in compose, ECS circuit breaker in AWS), a
   startup health check, and a post-incident note of the exact error line.

### Runbook: slow API
1. Look at the probe latency graph and the host CPU/memory panels at the same time.
2. `curl -w '%{time_total}\n' -o /dev/null -s http://localhost:8000/api/v1/health` — health is
   cheap; if it is slow the host or database is slow, not the endpoint logic.
3. Check for a running backup or report export (`ps aux | grep -E 'pg_dump|backup|report'`),
   disk pressure (iowait: `vmstat 1 5`), and database connections.
4. Fix the competing workload or add capacity; verify latency returns under 2 s.

### Runbook: exporter down
1. `docker compose ps node-exporter` and `docker compose logs node-exporter`.
2. Usually the container was stopped or the host restarted; start it.
3. If it runs but is not scraped, check `up{job="node-exporter"}` and the Prometheus Targets
   page for the scrape error text.
4. The host is not necessarily unhealthy — the monitoring is blind. Say so in the ticket.

### Runbook: high CPU
1. Which process? `labs/linux-ops/process_top.sh 10`; for a live view `top -o %CPU`, or
   `pidstat -u 1 5`.
2. Legitimate batch job or a loop? `ps -o pid,ppid,etime,args -p <pid>` and its parent.
3. If it is a runaway loop: stop the parent service cleanly first (`systemctl stop …`), then
   kill the PID with SIGTERM (`kill <pid>`), escalate to `kill -9` only if it ignores it.
4. Verify: CPU panel falls below threshold; alert resolves after `for: 5m`.
5. Prevention: limits (systemd `CPUQuota=`, container `cpus:`), scheduling of batch jobs,
   and an alert threshold tied to the host's role.

### Runbook: high memory
1. `labs/linux-ops/process_top.sh 10` — RSS column; `free -m` for available memory.
2. Check `dmesg -T | grep -i 'killed process'` for OOM kills already happening.
3. Restart the leaking service under supervision; do not reboot first — you lose the evidence.
4. Verify memory recovers; note the process and its growth rate in the ticket.
5. Prevention: memory limits, a restart policy that is not a substitute for a fix, and a
   memory alert at 85 % so there is time to act before the OOM killer.

### Runbook: disk almost full
1. `df -h` then `du -xh --max-depth=1 / | sort -h | tail` to find the big directory.
2. Usual suspects: application logs (`/var/log`, Docker `json-file` logs — set
   `logging.options.max-size`), journal (`journalctl --disk-usage`,
   `sudo journalctl --vacuum-time=3d`), old backups, package cache (`apt-get clean`), a
   deleted file still held open (`lsof +L1`).
3. Free space or grow the volume; deleting without finding the growth means the alert comes
   back tomorrow.
4. Verify: `df -h` below threshold, alert resolves.
5. Prevention: log rotation, retention on backups, a disk-usage alert at 85 % and a growth
   check (`predict_linear` is the natural next rule).

## Limits of this lab

- It was written and statically checked in the repository environment where Docker was not
  installed (compose YAML parsed and asserted by `labs/tests/test_labs.py`; Prometheus rules
  checked for required fields and metric names, not executed by `promtool`). Run the two
  `promtool` commands above on first start — they are the acceptance check.
- On Docker Desktop (Windows/macOS) node_exporter sees the **Linux VM** that hosts Docker,
  not the Windows desktop's CPU/RAM. For desktop metrics run node_exporter for Windows as a
  service; the same queries work.
- No Alertmanager, no long-term storage (Prometheus keeps 7 days here), single instance.
- Grafana admin password defaults to a placeholder for a local throwaway lab; override it
  and never expose port 3000 to a network you do not trust.
