# Incident tickets — sample register

Short form of the six incidents in this directory. "Opened/Closed" are simulated timestamps
for the exercise; "Time to resolve" is detect-to-verified-fix.

| Ticket | Opened | Closed | Severity | Impact | Status | Time to resolve | Resolution notes |
|---|---|---|---|---|---|---|---|
| INC-001 | 2026-12-18 09:12 | 2026-12-18 09:34 | SEV-2 | API returning 502 for all users; sign-in impossible | Resolved | 22 min | Stale `api.env` with placeholder `SECRET_KEY` refused at startup. Restored real key from secret store, `check_setup.py` clean, service restarted, `/api/v1/health` 200, probe back to 1. |
| INC-002 | 2026-12-19 02:06 | 2026-12-19 02:37 | SEV-2 | CPU 97 %; API latency 4–6 s; PDF exports timing out | Resolved | 31 min | `gzip -9` backup overlapped report jobs. Reniced, waited for completion, moved job to 01:00 with `nice -n 10 ionice -c 2 -n 7` and `gzip -1`. CPU back to 6 %. |
| INC-003 | 2026-12-21 14:05 | 2026-12-21 14:53 | SEV-2 | `/var` at 96 %; uploads and logging about to fail | Resolved | 48 min | Crash-looping container with unlimited json-file logs grew 29 GB. Stopped loop, truncated live log, added `max-size 50m`/`max-file 3`, vacuumed journal. Disk 61 %. |
| INC-004 | 2026-12-22 11:02 | 2026-12-22 11:28 | SEV-1 | API could not resolve DB hostname; all writes failed | Resolved | 26 min | Hand-edited `/etc/resolv.conf` pointed at an old-network forwarder. Set DNS via netplan/resolved, flushed caches, `getent hosts` returned the DB IP, health endpoint OK. |
| INC-005 | 2026-12-14 08:10 | 2026-12-14 08:50 | SEV-2 | No backups for 12–13 Dec (found by restore drill); production data unaffected | Resolved | 40 min | `/backup` 100 % full because `find … -delete` hit EACCES after a `chown root` rebuild. Fixed ownership, freed duplicate archives, re-ran backup, restored to scratch and compared hashes/row counts. |
| INC-006 | 2026-12-23 10:15 | 2026-12-23 10:30 | SEV-3 | One host unreachable by SSH for ops; no user impact | Resolved | 15 min | A copy into `/home/priya` left the home `777 root:root`; sshd StrictModes rejected `authorized_keys`. Restored `750/700/600` ownership priya:priya; login verified. |

## Fields explained

- **Severity** — set from the scale in [README.md](README.md#severity-scale-used), not from
  the effort involved.
- **Impact** — who or what is affected, in user terms ("sign-in impossible"), not in
  component terms.
- **Status** — Resolved here; a live register would use New → Acknowledged → In Progress →
  Monitoring → Closed, and an incident may be Reopened if the fix does not hold.
- **Resolution notes** — root cause in one sentence + what was changed + the proof it
  worked. Written for the next person on call, not for the person who fixed it.
