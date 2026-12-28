# INC-006 — SSH login fails with "Permission denied (publickey)" after a file copy

| Field | Value |
|---|---|
| Severity | SEV-3 (Medium) — no service impact; administrative access lost on one host |
| Status | Resolved |
| Impact | Ops could not SSH to `app01` for 15 minutes; console access (out-of-band) worked |
| Detected by | Engineer report during a change window |
| Time to detect / resolve | 1 min / 15 min |

## Symptoms

- `ssh priya@app01` answers `priya@app01: Permission denied (publickey).` — no password
  prompt (password auth is disabled, correctly).
- The same key works to other hosts; the account and key were working an hour earlier.
- Nothing user-facing is affected; the host is reachable (`ping` works, port 22 accepts).

## Investigation

```bash
# 1. Ask the client where it fails (authentication stage, not connection)
ssh -vvv priya@app01 2>&1 | grep -E 'Connecting|Offering|Server accepts|Permission denied' | tail -n 8
#   debug1: Offering public key: /home/priya/.ssh/id_ed25519 ED25519 SHA256:...
#   debug1: Server accepts key: /home/priya/.ssh/id_ed25519 ED25519 SHA256:...   (server saw the key)
#   priya@app01: Permission denied (publickey).

# 2. On the server (console/session that is still open), what did sshd log?
journalctl -u ssh -n 20 --no-pager | tail -n 6
#   sshd[2211]: Authentication refused: bad ownership or modes for directory /home/priya

# 3. Check the permissions sshd enforces (StrictModes yes by default)
stat -c '%a %U:%G %n' /home/priya /home/priya/.ssh /home/priya/.ssh/authorized_keys
#   777 root:root   /home/priya                    ← wrong owner and world-writable
#   755 priya:priya /home/priya/.ssh
#   644 priya:priya /home/priya/.ssh/authorized_keys

# 4. Effective server policy (rules out a config change)
sshd -T | grep -E '^(strictmodes|pubkeyauthentication|passwordauthentication|permitrootlogin) '
#   strictmodes yes
#   pubkeyauthentication yes
#   passwordauthentication no
#   permitrootlogin no
```

## Root cause

A deployment helper copied the application directory into `/home/priya/` with
`rsync -a --chmod=Du=rwx,Dg=rwx,Do=rwx …` (or an extraction as root followed by
`chmod -R 777` "to fix permissions"). The home directory became owned by root and
world-writable. OpenSSH's `StrictModes` then refused to use `authorized_keys` — a safety
feature that stops other local users from injecting keys into a world-writable directory.
The key itself was fine; the server said "no" to the permissions.

## Resolution

```bash
# On the server, as root / via console:
sudo chown -R priya:priya /home/priya
sudo chmod 750 /home/priya
sudo chmod 700 /home/priya/.ssh
sudo chmod 600 /home/priya/.ssh/authorized_keys
# Nothing had to be restarted: sshd re-checks permissions on each login attempt.
```

## Verification

```bash
# Client
ssh priya@app01 'id; hostname'
#   uid=1001(priya) gid=1001(priya) groups=1001(priya),27(sudo)
#   app01

# Server
stat -c '%a %U:%G %n' /home/priya /home/priya/.ssh /home/priya/.ssh/authorized_keys
#   750 priya:priya /home/priya
#   700 priya:priya /home/priya/.ssh
#   600 priya:priya /home/priya/.ssh/authorized_keys
journalctl -u ssh -n 3 --no-pager        # Accepted publickey for priya from 10.0.0.25
```

## Prevention

- Never `chmod -R 777` or copy files into a user's home as root. Deployments go to
  `/srv`/`/opt` under a service account, never into a person's home.
- `user_audit.sh` (linux-ops lab) plus this `stat` line are part of the quarterly access
  review; a home directory that is not owned by its user is a finding.
- Keep an out-of-band console (cloud serial console / hypervisor console / break-glass
  account) so an auth mistake never locks the team out.
- Read the sshd log line literally: "bad ownership or modes" is not "wrong key".
