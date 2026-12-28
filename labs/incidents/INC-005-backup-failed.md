# INC-005 — Nightly backup failed for two nights; nobody noticed until the restore drill

| Field | Value |
|---|---|
| Severity | SEV-2 (High) — recoverability at risk, no outage yet |
| Status | Resolved |
| Impact | No backup for 2 consecutive nights (12–13 Dec); production data itself unaffected |
| Detected by | Weekly restore drill verification, not by monitoring (that is the lesson) |
| Time to detect / resolve | ~36 hours / 40 minutes |

## Symptoms

- The restore drill failed: `verify` reported the newest backup archive was from
  `2026-12-11`, two days older than expected.
- The cron/systemd job history shows the 02:00 run on 12 and 13 Dec exited with status 1.
- No alert fired, because nothing watched backup exit codes or backup age.

## Investigation

```bash
# 1. What does the job's own log say? (systemd timer in this example)
systemctl list-timers --all | grep backup
journalctl -u nightly-backup -n 60 --no-pager | tail -n 30
#   tar: /backup/daily/app-2026-12-12.tar.gz: Cannot write: No space left on device
#   tar: Exiting with failure status due to previous errors
#   nightly-backup.service: Main process exited, code=exited, status=2/INVALIDARGUMENT
#   nightly-backup.service: Failed with result 'exit-code'.

# 2. Disk on the backup volume
df -h /backup
#   /dev/nvme1n1  100G  99G  0  100%  /backup

# 3. Why is it full? Retention was supposed to delete archives older than 14 days
ls -lh /backup/daily | tail -n 8
#   oldest file is 2026-09-02  ← retention never ran successfully

# 4. Retention command and its error
grep -n 'find .*delete' /usr/local/bin/nightly-backup.sh
#   find /backup/daily -name '*.tar.gz' -mtime +14 -delete
sudo -u backup find /backup/daily -name '*.tar.gz' -mtime +14 -print | head
#   works for the owner... but the job ran as a different user via cron and got EACCES (see log)
journalctl -u nightly-backup -n 80 --no-pager | grep -i 'denied' | head -n 3
#   find: '/backup/daily/app-2026-09-02.tar.gz': Permission denied

# 5. Space usage breakdown
sudo du -sh /backup/daily /backup/weekly /backup/tmp 2>/dev/null
```

## Root cause

Two independent faults:

1. **Retention never deleted anything.** `backup` user lost write/delete rights on
   `/backup/daily` after ownership was changed during a server rebuild (a `chown` to root),
   so `find … -delete` failed silently inside the script (its stderr went to the journal but
   `set -e` was not on). Archives accumulated since September.
2. **No monitoring of backups.** The failures exited non-zero, but nothing turned "exit
   code ≠ 0" or "newest archive older than 26 hours" into an alert.

## Resolution

1. Freed space safely: verified the oldest archives were duplicated in `/backup/weekly`,
   then deleted only those (never delete the only copy).
2. Restored ownership: `sudo chown -R backup:backup /backup/daily` and re-ran retention.
3. Re-ran the backup job manually: `sudo systemctl start nightly-backup.service`, exit 0.
4. Verified the new archive by **restoring it to a scratch directory** and comparing row
   counts and file hashes (see `labs/backup-restore/`), not just by checking its size.
5. Added `set -euo pipefail` and a lock file to the script so a failed step is loud.

## Verification

```bash
ls -lh /backup/daily | tail -n 3              # tonight's archive present, ~expected size
systemctl status nightly-backup.service      # inactive (dead), Result=success
journalctl -u nightly-backup -n 10 --no-pager # "backup ok: 148 MB, sha256 ..."
python labs/backup-restore/verify_backup.py --backup /backup/daily/app-<timestamp>
# manifest verified: 3 files, sha256 match, sqlite integrity ok
```

## Prevention

- Alert on **absence**: "newest backup older than 26 hours" (`time() - backup_last_success_timestamp > 93600`),
  and on the job's exit code (`systemctl` `OnFailure=` or a dead-man's-switch style check).
- Keep retention and backup in the same ownership domain, or run the whole job as one
  dedicated user; test retention right after any ownership change.
- Restore drills weekly — a backup is only a backup after a successful restore.
- 3-2-1 rule for real data: 3 copies, 2 media, 1 off-site. This lab's local archive covers
  only the first copy.
