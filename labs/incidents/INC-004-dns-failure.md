# INC-004 — Names fail to resolve: the API cannot reach the database by hostname

| Field | Value |
|---|---|
| Severity | SEV-1 (Critical) |
| Status | Resolved |
| Impact | API could not resolve the database hostname after a network change; all writes failed |
| Detected by | User reports + application log `could not translate host name "db.internal.example"` |
| Time to detect / resolve | 8 min / 26 min |

## Symptoms

- The process is running and `/api/v1/health` answers only partially (database check fails).
- Application log: `psycopg.OperationalError: could not translate host name "db.internal.example" to address: Name or service not known`.
- `ping db.internal.example` fails with "unknown host", but `ping 10.20.4.15` (the same
  database by IP) works and port 5432 is reachable with `nc -vz 10.20.4.15 5432`.

## Investigation

```bash
# 1. Does the name resolve at all, and through which server?
getent hosts db.internal.example            # (no output)
resolvectl status | sed -n '/DNS Servers/,+3p'
#   DNS Servers: 168.63.129.16  ← an address that belonged to the old network, not this one

# 2. Ask the configured resolver directly
nslookup db.internal.example
#   Server:  168.63.129.16
#   ** server can't find db.internal.example: SERVFAIL

# 3. Is DNS reachable on the wire? (UDP 53)
nc -vzu 168.63.129.16 53
#   Connection to 168.63.129.16 53 port [udp/domain] succeeded!  ← wait: ICMP-unreachable from a firewall may still say succeeded;
#   the reliable check is the query result above plus firewall logs.

# 4. What changed? Compare resolv.conf and the network profile
cat /etc/resolv.conf
#   nameserver 168.63.129.16          ← stale value, written by hand during migration
ls -l /etc/resolv.conf                 # symlink? (systemd-resolved would own it)

# 5. Prove the rest of the path is healthy by IP
nc -vz 10.20.4.15 5432                  # succeeded
curl -s http://localhost:8000/api/v1/health | head -c 300
```

## Root cause

During a network migration the server's resolver was set by hand in `/etc/resolv.conf` to a
DNS forwarder from the old environment. The new network cannot route to it, so every query
returned SERVFAIL. Because the application connects to the database by name
(`db.internal.example`), the name failure looked like a database outage. Nothing was wrong
with the database, the firewall on 5432, or the application.

## Resolution

1. Set the correct DNS servers for the new network through the network configuration (not by
   editing the generated file): `netplan`/NetworkManager or `resolvectl dns <iface> 10.20.0.2 10.20.0.3`.
2. Made `/etc/resolv.conf` the link managed by the resolver again (so a reboot does not
   revert it).
3. Flushed caches: `resolvectl flush-caches`.
4. Restarted the API only after resolution was confirmed.

## Verification

```bash
getent hosts db.internal.example       # 10.20.4.15 db.internal.example
nslookup db.internal.example           # Server 10.20.0.2, Address: 10.20.4.15
curl -fsS http://localhost:8000/api/v1/health
# Grafana: blackbox probe back to 1; the database error disappears from the log.
```

## Prevention

- Configuration management owns DNS settings; no hand-edited `/etc/resolv.conf`.
- The symptom "unknown host" is different from "connection refused": the first is name
  resolution, the second is reachability. Teach the difference; it cuts MTTR.
- Add a synthetic check that resolves a known internal name from each host, not only an
  external one.
- Follow-up: migration checklist item "DNS servers", verified with `resolvectl status` on
  every host before sign-off.
