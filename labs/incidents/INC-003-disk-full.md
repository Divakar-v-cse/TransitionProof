# INC-003 — Disk almost full: `/var` at 96 % on the application server

| Field | Value |
|---|---|
| Severity | SEV-2 (High) — data-loss risk if it reaches 100 % |
| Status | Resolved |
| Impact | New evidence uploads and log writes about to fail; database on another host unaffected |
| Detected by | Alert `HostDiskSpaceCritical` (95 % on `/var`) at 14:05 |
| Time to detect / resolve | 1 min / 48 min |

## Symptoms

- Grafana "Disk used % by mount point" for `/var` rises from 71 % to 96 % over six hours.
- `df -h` reports `/var` 96 % used, 1.1G available on a 40G volume.
- A crash-looping container writes a 90-line stack trace every restart; its JSON log file
  under `/var/lib/docker/containers/<id>/<id>-json.log` is 29 GB.

## Investigation

```bash
# 1. Which filesystem and how much is left?
df -h /var /var/lib/docker
#   /dev/nvme0n1p3  40G  38G  1.1G  97%  /var

# 2. Where did the space go? (top-level directories, biggest last)
sudo du -xh --max-depth=1 /var 2>/dev/null | sort -h | tail -n 8
#   12G  /var/lib/docker/containers
#   29G  /var/lib/docker/containers/<id>
#   ...

# 3. If Docker is involved, its own accounting agrees
sudo docker system df -v | head -n 15

# 4. Deleted files still held open by a process would NOT show in du but do in df
sudo lsof +L1 2>/dev/null | head
#   (empty here — so the space really is live files, not "phantom" deleted ones)

# 5. What is filling that container's log?
sudo tail -n 5 "/var/lib/docker/containers/<id>/<id>-json.log"
#   repeated "ERROR: SECRET_KEY is still the placeholder" stack trace

# 6. Journal size as a second suspect
sudo journalctl --disk-usage
#   Archived and active journals take up 380.0M
```

## Root cause

Two problems stacked:

1. A container with a configuration error restarted in a loop for six hours, and Docker's
   default `json-file` logging has **no size limit**, so one file grew to 29 GB.
2. The host had no log-rotation setting for container logs and no alert below 95 %, so the
   growth was only noticed when the disk was nearly full.

## Resolution

1. Fixed the root configuration of the container so the loop stopped (see INC-001 pattern),
   which stopped the growth.
2. Truncated the live log (safe while the process holds it open):
   `sudo truncate -s 0 /var/lib/docker/containers/<id>/<id>-json.log` → space returned at once.
3. Added log limits to the compose file / daemon defaults:
   ```yaml
   logging:
     driver: json-file
     options:
       max-size: "50m"
       max-file: "3"
   ```
4. `sudo journalctl --vacuum-time=7d` to cap the journal.

## Verification

```bash
df -h /var                                   # 15G used, 61 % — below the 85 % warning
labs/linux-ops/health_check.sh | grep Disk   # [OK] Disk / used is ...
docker compose ps                            # container Up (not Restarting)
# Grafana disk panel falls; HostDiskSpaceCritical resolves after 2 min, then the warning.
```

## Prevention

- Cap container logs by default (`max-size`/`max-file`), set `SystemMaxUse=` in
  `/etc/systemd/journald.conf`, and keep logrotate on `/var/log`.
- The 85 % warning alert exists for a reason: at 15 % free an operator has time to look,
  at 1 % they have minutes.
- Never `rm` a log file a process still holds open — space is not freed until the process
  closes it; truncate instead.
- Follow-up: add `predict_linear(node_filesystem_avail_bytes[1h], 4*3600) < 0` to warn hours ahead.
