# Linux Operations Lab

Four read-only shell scripts used in the incident lab, plus the account/permission and SSH
notes an infrastructure fresher is expected to be able to explain.

## Scripts

| Script | What it answers | Exit codes |
|---|---|---|
| `health_check.sh` | CPU busy %, memory used %, disk used % on one mount, load average per CPU, uptime | `0` OK · `1` WARN · `2` CRIT |
| `process_top.sh [n]` | Which processes use the most CPU and the most resident memory | `0`, `64` on bad usage |
| `service_check.sh [--ports 22,80,443] unit...` | Are systemd units active, are the given TCP ports listening | `0` all good · `1` something down |
| `user_audit.sh` | Human accounts, sudo/wheel members, password status, effective `sshd` settings, last logins | `0` |

```bash
chmod +x *.sh
./health_check.sh
CPU_WARN=70 DISK_WARN=80 DISK_PATH=/var ./health_check.sh   # thresholds are env vars
./process_top.sh 15
./service_check.sh --ports 22,443 ssh nginx
sudo ./user_audit.sh
```

How `health_check.sh` measures, so the numbers can be defended in an interview:

- **CPU** is not `top`'s first reading. It reads `/proc/stat` twice, one second apart, and
  reports `1 - Δ(idle+iowait)/Δ(all)` — a real interval measurement.
- **Memory** is `1 - MemAvailable/MemTotal`, not `free`'s "buff/cache" arithmetic.
  `MemAvailable` is the kernel's own estimate of what can be given to applications.
- **Disk** is the `Use%` column of `df -P` for one mount point, so a full `/var` is caught
  even when `/` has space.
- **Load** is divided by the CPU count: load 4.00 is idle on four cores and saturated on one.

Example (healthy host):

```
== TransitionProof host health: web01 @ 2026-12-28T09:00:00Z ==
uptime :  09:00:00 up 12 days,  3:14,  1 user,  load average: 0.21, 0.18, 0.12
[OK  ] load average (1m) 0.21 on 4 CPU(s) = 0.05 per CPU
[OK  ] CPU busy is 3.4% (warn 80%, crit 95%)
[OK  ] Memory used is 41.2% (warn 85%, crit 95%)
[OK  ] Disk / used is 52% (warn 85%, crit 95%)
```

Schedule it with cron (`*/5 * * * * /opt/labs/linux-ops/health_check.sh >> /var/log/health.log 2>&1`)
or a systemd timer, and alert on a non-zero exit. The same checks in Prometheus form are in
`../monitoring/`.

## Users and permissions — commands worth knowing cold

| Task | Command |
|---|---|
| Add a person | `sudo useradd -m -s /bin/bash priya` then `sudo passwd priya` |
| Add to sudo (Debian) | `sudo usermod -aG sudo priya` (RHEL: `wheel`). `-a` matters: without it the user's other groups are replaced |
| Confirm groups | `id priya`, `groups priya` |
| Force a password change at next login | `sudo chage -d 0 priya`; password ageing with `sudo chage -l priya` |
| Lock / unlock (leaver, absence) | `sudo usermod -L priya` / `-U`; `sudo usermod -e 2027-01-31 priya` expires the account |
| Remove | `sudo userdel -r priya` (the `-r` removes the home directory — check its files first) |
| Change owner / group | `sudo chown priya:developers /srv/app/upload` |
| Mode in numbers | `chmod 640 file` = owner read+write, group read, others nothing; `750 dir` = owner rwx, group rx, others nothing |
| Setgid directory (files inherit the group) | `chmod 2770 /srv/shared` |
| Default permissions for new files | `umask` (022 gives 644/755; 027 gives 640/750) |
| ACL for one extra user | `setfacl -m u:priya:rx /srv/reports`, `getfacl /srv/reports` |
| Run a command as another user | `sudo -u postgres psql` |
| Edit sudo rules safely | `sudo visudo` (it refuses to save a syntax error; never edit `/etc/sudoers` directly) |

Rule of thumb: least privilege. A service account needs a home-less, shell-less user
(`useradd -r -s /usr/sbin/nologin appsvc`), and a person who only reads logs belongs in a
`logs` group, not in `sudo`.

## SSH — setup and troubleshooting

**Server setup**

```bash
sudo apt install openssh-server            # RHEL: sudo dnf install openssh-server
sudo systemctl enable --now ssh            # unit name is ssh on Debian, sshd on RHEL
sudo sshd -t                               # syntax check before every reload
sudo systemctl reload ssh
sudo ufw allow from 10.0.0.0/24 to any port 22 proto tcp   # restrict, do not open to the world
```

**Key login, step by step**

```bash
ssh-keygen -t ed25519 -C "priya@laptop"    # on the client; default ~/.ssh/id_ed25519
ssh-copy-id priya@server                   # appends the public key to ~/.ssh/authorized_keys
```

Permissions the server enforces (it silently falls back to passwords if they are wrong):
`~/.ssh` 700, `~/.ssh/authorized_keys` 600, home directory not group/world-writable,
`~/.ssh` owned by the user. On the server `sshd -T | grep -E 'pubkey|password|root'` shows
the effective values; in `/etc/ssh/sshd_config.d/*.conf` set `PubkeyAuthentication yes`,
`PasswordAuthentication no` (after a key works), `PermitRootLogin no`.

**Troubleshooting order** (run the relevant side)

1. `ssh -vvv priya@server` on the client — the last line before failure names the stage
   (connect, banner exchange, authentication).
2. `nc -vz server 22` / `Test-NetConnection server -Port 22` — is the port reachable at all?
   Timeout usually means firewall/security group; "connection refused" means sshd is down or
   listening elsewhere (`ss -ltnp | grep :22`).
3. `systemctl status ssh` and `journalctl -u ssh -n 50 --no-pager` on the server.
4. `Authentication refused: bad ownership or modes` in the log → the 700/600 rules above.
5. `Permission denied (publickey)` with a good key → is the key in the *right user's*
   `authorized_keys`? `ssh-add -l` is the agent holding it? `ssh-copy-id` again.
6. `Host key verification failed` after a rebuild → `ssh-keygen -R server` then reconnect and
   confirm the new fingerprint with a second channel. Never disable `StrictHostKeyChecking`
   globally.
