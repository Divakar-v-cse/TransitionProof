# Networking Lab

A reference for the networking questions an infrastructure interview starts with, the safe
commands on Linux and Windows, and six troubleshooting exercises. Every command here is
read-only or diagnostic; nothing changes configuration.

## 1. Addresses, subnets, gateway

An IPv4 address is 32 bits written in four octets. The **subnet mask** (or CIDR prefix)
splits it into the network part and the host part.

| CIDR | Mask | Addresses | Usable for hosts | Typical use |
|---|---|---|---|---|
| /24 | 255.255.255.0 | 256 | 254 | one office LAN or small subnet |
| /25 | 255.255.255.128 | 128 | 126 | splitting a /24 |
| /26 | 255.255.255.192 | 64 | 62 | small server subnet |
| /30 | 255.255.255.252 | 4 | 2 | point-to-point link between two routers |
| /32 | 255.255.255.255 | 1 | 1 | a single host route (or load balancer target) |

In every subnet of size > 2 the first address is the **network** and the last is the
**broadcast** — they cannot be assigned to a host. A /24 contains 256 addresses, minus
network and broadcast leaves 254 usable; that "minus 2" is the most common interview slip.

Private ranges (RFC 1918) are not routable on the internet and are what internal networks
use: `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`. `169.254.0.0/16` is link-local — an
address in that range almost always means **DHCP failed** and the OS self-assigned one.
`127.0.0.1` is loopback ("this host").

The **default gateway** is the router address a host sends packets to when the destination
is not in its own subnet. In `ip route` it is the entry with `default via`.

## 2. DNS

DNS turns a name into an address (and other records). Resolution order on Linux:
`/etc/nsswitch.conf` (usually `files dns`) → `/etc/hosts` → `/etc/resolv.conf` servers.
On Windows: DNS client cache → hosts file (`C:\Windows\System32\drivers\etc\hosts`) → the
adapter's DNS servers.

| Record | Maps | Example |
|---|---|---|
| A | name → IPv4 | `app.example.com → 203.0.113.10` |
| AAAA | name → IPv6 | |
| CNAME | alias → another name | `www → app.example.com` |
| MX | mail routing | |
| PTR | address → name (reverse) | |
| TXT | arbitrary text (SPF, verification) | |
| NS | which servers are authoritative for a zone | |

"DNS works, the application does not" is a normal state: resolving a name proves only the
name-to-address step. "The application works by IP but not by name" points at DNS.

## 3. DHCP

DHCP hands out an address, mask, gateway and DNS servers so nobody configures them by hand.
DORA: **D**iscover (client broadcast) → **O**ffer (server proposes) → **R**equest (client
accepts) → **A**ck (server confirms, with a lease). Leases expire and are renewed; a client
that cannot reach a server ends up with a 169.254.x.x address on Windows or no address on
Linux. Reservations pin an address to a MAC; a static address configured on the host is how
servers avoid depending on DHCP at all.

## 4. Ports

A port identifies a process on a host. Well-known ports: 22 SSH, 53 DNS, 80 HTTP, 123 NTP,
443 HTTPS, 3306 MySQL, 5432 PostgreSQL, 6379 Redis, 8000/8080 common application ports,
9090 Prometheus, 3000 Grafana (in this project).

State worth knowing (`ss -tan`): `LISTEN` (waiting), `ESTABLISHED` (open conversation),
`TIME_WAIT` (closed by the local side, waiting for old packets to expire — normal).

## 5. Firewall

A firewall decides by rule: direction (in/out), interface, source/destination, protocol,
port, and action (allow/deny). Stateful firewalls allow return traffic of an allowed
connection automatically.

- Linux: `ufw status verbose` (Debian/Ubuntu, simple), `firewall-cmd --list-all` (RHEL),
  underlying `nft list ruleset` or `iptables -L -n -v`.
- Windows: `Get-NetFirewallProfile`, `Get-NetFirewallRule -Enabled True | Select-Object -First 20`.
- Cloud: security groups / network ACLs (the AWS stack in this repository puts 443 from an
  approved CIDR only — `terraform/modules/security/main.tf`).

Default-deny inbound with explicit allows is the posture; "it pings but the port is closed"
is a firewall, "connection refused" is a reachable host with nothing listening.

## 6. Command cheat sheet

| Purpose | Linux | Windows |
|---|---|---|
| Addresses | `ip -br a`, `ip a` | `ipconfig /all` |
| Routes / gateway | `ip route` | `route print`, `Get-NetRoute` |
| Reachability | `ping -c 4 host` | `ping -n 4 host` |
| Path to host | `traceroute host` (install `traceroute`) | `tracert host`, `Test-NetConnection host -TraceRoute` |
| Name resolution | `nslookup app.example.com`, `dig app.example.com +short` | `nslookup app.example.com`, `Resolve-DnsName app.example.com` |
| DNS servers in use | `resolvectl status` or `cat /etc/resolv.conf` | `ipconfig /all` (DNS Servers) |
| Sockets/ports | `ss -tulpn`, `ss -tanp` | `netstat -ano`, `Get-NetTCPConnection -State Listen` |
| Who owns a port | `sudo ss -ltnp 'sport = :5432'` | `Get-NetTCPConnection -LocalPort 5432 \| Select OwningProcess` then `Get-Process -Id` |
| HTTP test | `curl -v https://host/health`, `curl -I` | `curl.exe -v https://host/health` |
| Port opened? | `nc -vz host 443` | `Test-NetConnection host -Port 443` |
| ARP neighbours | `ip neigh` | `arp -a` |
| Capture (read-only) | `sudo tcpdump -ni eth0 port 443 -c 20` | `pktmon` / Wireshark |

`ping` failing proves almost nothing: many hosts and clouds drop ICMP while serving HTTPS.
Use a TCP port test (`nc`, `Test-NetConnection`, `curl`) before concluding "the server is down".

## 7. Troubleshooting exercises

Use the hostnames your own machine has, or the lab examples. Write the answer as: symptom →
command → what the output shows → next step.

**Exercise 1 — "The site is slow, maybe DNS."**
Run `nslookup app.example.com`, `ping -c 2 app.example.com`, `curl -o /dev/null -s -w
'%{time_namelookup} %{time_connect} %{time_total}\n' https://app.example.com`. Which of the
three timings is large, and what does each mean?

**Exercise 2 — "I can reach the server by IP on port 443 but not by name."**
What does that isolate? Which two commands confirm it? Where would you look on the client
and on the server?

**Exercise 3 — "The laptop has an address 169.254.18.7."**
What happened, and which four settings did DHCP fail to deliver? What do you check on the
switch/Wi-Fi and on the DHCP server?

**Exercise 4 — "The API returns connection refused on port 8000 from the same host, but the
container is running."**
Which command shows what is listening and on which address? What is the difference between
listening on `127.0.0.1:8000` and `0.0.0.0:8000` for a client on another machine?

**Exercise 5 — "`ping` works, `curl https://app.example.com` times out."**
Port 443 vs ICMP. What firewall rule or security group entry is missing? Which command
proves the port is filtered rather than closed?

**Exercise 6 — "A /24 is full at 250 hosts and we need 100 more."**
Split it: two /25s give 2 × 126 hosts. How many usable addresses does a /25 have, and which
addresses are network/broadcast for `192.168.10.0/25`?

### Answers

1. `time_namelookup` = DNS; `time_connect` = TCP handshake (network path + firewall);
   `time_total` = the full request including server processing. A 2 s `time_namelookup` with
   a fast total once connected means DNS; a large `time_connect` means network/routing/firewall.
2. Name resolution, not reachability. `nslookup`/`Resolve-DnsName` on the client (does the
   name resolve? to the right address?), `cat /etc/resolv.conf` or `ipconfig /all` for the
   DNS server; on the server the zone/record. Client cache: `ipconfig /flushdns`,
   `resolvectl flush-caches`.
3. DHCP failed (no server reachable, scope exhausted, or the port/VLAN blocked) and the OS
   self-assigned a link-local address. Missing: address, subnet mask, default gateway, DNS
   servers. Check link/Wi-Fi, then the DHCP scope and server.
4. `sudo ss -ltnp 'sport = :8000'`. `127.0.0.1` accepts only local connections; `0.0.0.0`
   (or `::`) accepts from other hosts — a container published as `-p 8000:8000` is reachable,
   one bound to loopback inside is not.
5. Inbound TCP 443 is blocked while ICMP is allowed. Test with `nc -vz app.example.com 443`
   (timeout = filtered/dropped) or `curl -v --connect-timeout 5` (hangs at "Trying …").
6. A /25 has 126 usable hosts. For `192.168.10.0/25`: network `192.168.10.0`, usable
   `.1`–`.126`, broadcast `192.168.10.127`; the second half is the same pattern in `/25`
   `192.168.10.128/25` (network `.128`, usable `.129`–`.254`, broadcast `.255`).
