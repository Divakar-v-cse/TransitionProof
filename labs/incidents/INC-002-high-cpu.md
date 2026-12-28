# INC-002 — Web server CPU at 97 %, API responses slow

| Field | Value |
|---|---|
| Severity | SEV-2 (High) |
| Status | Resolved |
| Impact | API latency rose from 80 ms to 4–6 s; PDF exports timed out for users |
| Detected by | Alert `HostHighCpuLoad` (80 % for 5 min) then `HostCriticalCpuLoad` |
| Time to detect / resolve | 6 min / 31 min |

## Symptoms

- Grafana "CPU busy %" panel climbs from 12 % to 97 % at 02:00 and stays there.
- `uptime` on the host shows load average `7.90, 6.40, 3.10` on 4 CPUs.
- Users report slow pages and timeouts on report download.

## Investigation

```bash
# 1. Who is using the CPU right now?
labs/linux-ops/process_top.sh 10
#   PID    USER   %CPU   RSS      TIME  COMMAND
#   48211  root   392    1.2G  02:10:44  gzip -9 /backup/archive-2026-12-27.log

# 2. Parent and age of the process
ps -o pid,ppid,etime,args -p 48211
#   48211 48190  01:58:12  gzip -9 /backup/archive-2026-12-27.log

# 3. What is the parent?
ps -o pid,args -p 48190
#   48190 /bin/bash /usr/local/bin/nightly-backup.sh

# 4. A live view for a few samples
pidstat -u 1 3 2>/dev/null | tail -n 8      # 48211 steady ~390 % CPU

# 5. Is the disk also busy? (compression + I/O)
iostat -xz 1 2 2>/dev/null | tail -n 12

# 6. Confirm the alert rule is really what fired
curl -s http://localhost:9090/api/v1/alerts | head -c 600
```

## Root cause

`nightly-backup.sh`, previously scheduled at 01:00, was moved to 02:00 to "avoid the
database window". It compresses a 40 GB monthly log archive with `gzip -9` (single-threaded
but pegged to one core per shard, four shards here) and runs with no `nice`/`ionice`. It
overlapped the batch of morning PDF report jobs, so the API starved for CPU for 25 minutes.

## Resolution

1. Let the backup finish rather than kill it mid-compression — killing a backup is how
   corrupt archives happen. (If it had to be stopped: `kill -TERM 48190` stops the wrapper,
   then confirm no `gzip` remains.)
2. Lower the impact immediately: `renice +19 -p 48211` and `ionice -c 3 -p 48211`.
3. After it finished, rescheduled the job to 01:00, added `nice -n 10 ionice -c 2 -n 7`,
   and used `gzip -1` (compression ratio matters less than the window).
4. Documented the maintenance window in the run calendar.

## Verification

```bash
uptime                                  # load average falling (1 min < 5 min)
labs/linux-ops/health_check.sh | head -5 # [OK] CPU busy is 6.1%
ps -eo pid,args | grep '[g]zip'          # nothing left running
# Grafana CPU panel below 20 % at 03:00; alerts resolved after their `for:` periods.
```

## Prevention

- Schedule heavy work outside business hours and protect interactive services with
  `nice`/`ionice` (or systemd `CPUQuota=` on the batch unit).
- Two alerts at different severities (80 % warning for 5 min, 95 % critical for 2 min) give
  time to look before users are impacted.
- Record CPU impact in the change request for any new scheduled job.
- Follow-up: add a `predict_linear` disk-growth alert and a dashboard annotation for backup jobs.
