# Incident Management Lab

Six simulated infrastructure incidents written as real tickets: symptoms first, then the
investigation commands and what their output means, then root cause, resolution,
verification and prevention. They are the rehearsal ground for the interview demonstration
and for the monitoring lab's runbooks.

In every scenario the *service* is TransitionProof or the Linux host it runs on; the
commands come from the labs in this directory. The incidents are constructed teaching cases
(real patterns, controlled numbers), not logs copied from a production outage — say so when
you present them.

## Incident register

| ID | Title | Severity | Impact | Status | Detection | Resolution |
|---|---|---|---|---|---|---|
| [INC-001](INC-001-api-service-unavailable.md) | API unavailable after config change (502) | SEV-2 | All users blocked 22 min | Resolved | Uptime probe | Restored real `SECRET_KEY`, config check, restart |
| [INC-002](INC-002-high-cpu.md) | Web server CPU 97 % | SEV-2 | API 80 ms → 4–6 s, PDF timeouts | Resolved | CPU alert | Renice/ionice backup, reschedule to 01:00, `nice`/`ionice` in job |
| [INC-003](INC-003-disk-full.md) | `/var` 96 % — container logs 29 GB | SEV-2 | Uploads/logs about to fail | Resolved | Disk critical alert | Fixed crash loop, truncated live log, `max-size`/`max-file` limits, journal vacuum |
| [INC-004](INC-004-dns-failure.md) | Names fail to resolve; API cannot reach DB | SEV-1 | All writes failed | Resolved | User report + app log | Corrected DNS servers through netplan/resolved, flushed caches |
| [INC-005](INC-005-backup-failed.md) | Backups failed 2 nights, undetected | SEV-2 | No backup for 12–13 Dec | Resolved | Weekly restore drill | Ownership fix, retention re-run, verified by restore, alert on backup age |
| [INC-006](INC-006-ssh-login-failure.md) | SSH "Permission denied (publickey)" | SEV-3 | Ops lost SSH to one host 15 min | Resolved | Engineer | Fixed home/`.ssh` ownership and modes (sshd StrictModes) |

## Severity scale used

| Severity | Definition | Target first response | Examples here |
|---|---|---|---|
| SEV-1 Critical | Service down or data unavailable for all users; data loss possible | 15 min | INC-004 |
| SEV-2 High | Major function degraded or a critical safeguard (backup, disk) at risk | 30 min | INC-001, 002, 003, 005 |
| SEV-3 Medium | One host/administrative function affected, users unaffected | 4 business hours | INC-006 |
| SEV-4 Low | Cosmetic or single-user issue, workaround exists | next business day | (none) |

## How each ticket is structured

Symptoms → Investigation (commands + expected output) → Root cause → Resolution →
Verification → Prevention. The same headings an interviewer expects when they ask "walk me
through an incident you handled". The one-line rule behind every ticket: **verify before
you close** — a command whose output shows the symptom is gone, not "it should be fine now".

## How to rehearse one (tabletop, 20 minutes)

1. Pick a ticket and read only the **Symptoms** section aloud (or trigger the matching
   alert in `../monitoring/`).
2. On a Linux VM or WSL, run the investigation commands yourself, one at a time, and say
   what each output tells you before moving on.
3. State the root cause in one sentence ("the app refused to start because production
   requires a real SECRET_KEY").
4. Apply the resolution, then show the **Verification** commands and the alert clearing.
5. Read the **Prevention** list and add one thing this project actually does about it
   (e.g. `check_setup.py` runs in CI, the Dockerfile has a HEALTHCHECK, the disk alert is
   at 85 %).

## Tickets (short form)

A compact register with severity, impact, status and resolution notes is in
[tickets.md](tickets.md).
