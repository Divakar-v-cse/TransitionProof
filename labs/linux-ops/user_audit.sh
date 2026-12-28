#!/usr/bin/env bash
# TransitionProof Infrastructure Lab - local account and SSH posture audit (read-only).
#
# Usage: ./user_audit.sh          (run with sudo for the password-status section)
#
# Prints: human accounts, privileged-group members, accounts with no password, sudo-less
# admins is not checked on purpose (too many site conventions), and the effective sshd
# settings that matter for an incident review. It changes nothing.
set -u

say() { printf '%s\n' "$*"; }

say "== Account and SSH audit: $(hostname) @ $(date -u '+%Y-%m-%dT%H:%M:%SZ') =="

say ""
say "-- Human accounts (UID 1000-65533, plus root) --"
awk -F: '($3 >= 1000 && $3 < 65534) || $1 == "root" { printf "%-18s uid=%-6s home=%-22s shell=%s\n", $1, $3, $6, $7 }' /etc/passwd

say ""
say "-- Members of privileged groups --"
for group in sudo wheel admin; do
  members=$(getent group "$group" 2>/dev/null | cut -d: -f4)
  if [ -n "$members" ]; then
    printf '%-8s %s\n' "$group" "$members"
  fi
done
say "   (every member of sudo/wheel can become root - review quarterly, remove leavers)"

say ""
say "-- Password status (P=usable, L=locked, NP=no password) --"
if [ "$(id -u)" -ne 0 ]; then
  say "   not root - passwd -S can only read your own entry; re-run with sudo for all accounts"
fi
while IFS=: read -r name _uid _rest; do
  if [ "$name" = "root" ] || { [ "$_uid" -ge 1000 ] && [ "$_uid" -lt 65534 ]; }; then
    passwd -S "$name" 2>/dev/null | awk '{ printf "%-18s %s\n", $1, $2 }'
  fi
done < /etc/passwd

say ""
say "-- Effective sshd settings (sshd -T) --"
if command -v sshd >/dev/null 2>&1; then
  sshd -T 2>/dev/null | awk '$1 == "permitrootlogin" || $1 == "passwordauthentication" || $1 == "pubkeyauthentication" || $1 == "permitemptypasswords" || $1 == "maxauthtries" || $1 == "port" { printf "%-28s %s\n", $1, $2 }'
  if sshd -T 2>/dev/null | grep -Eq '^permitrootlogin yes'; then
    say "   WARN: PermitRootLogin yes - prefer 'prohibit-password' or 'no' with sudo"
  fi
  if sshd -T 2>/dev/null | grep -Eq '^passwordauthentication yes'; then
    say "   WARN: PasswordAuthentication yes - keys are harder to brute force; disable after keys work"
  fi
else
  say "   sshd not installed on this host"
fi

say ""
say "-- Last five logins --"
last -n 5 2>/dev/null | sed '/^$/d' | head -n 5 || true
