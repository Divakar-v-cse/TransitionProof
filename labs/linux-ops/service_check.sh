#!/usr/bin/env bash
# TransitionProof Infrastructure Lab - service and listening-port check.
#
# Usage:
#   ./service_check.sh ssh cron nginx                     # systemd units must be active
#   ./service_check.sh --ports 22,443,8000 ssh nginx      # also require ports listening
#
# Exit code 0 when every unit is active and every requested port is listening, 1 otherwise.
# Units that are not installed report "not-found" rather than failing the whole run, so
# the same command can be pasted into a ticket on different hosts.
set -u

usage() {
  echo "usage: $0 [--ports 22,443,8000] service [service ...]" >&2
}

PORTS=""
if [ "${1:-}" = "--ports" ]; then
  if [ "$#" -lt 3 ]; then
    usage
    exit 64
  fi
  PORTS="$2"
  shift 2
fi

if [ "$#" -lt 1 ]; then
  usage
  exit 64
fi

failed=0

printf '== Service state: %s @ %s ==\n' "$(hostname)" "$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
for svc in "$@"; do
  state=$(systemctl is-active "$svc" 2>/dev/null || true)
  case "$state" in
    active)
      printf '%-24s %s\n' "$svc" "active"
      ;;
    inactive | failed | activating | deactivating)
      printf '%-24s %s  <-- NOT ACTIVE\n' "$svc" "$state"
      echo "   hint: systemctl status ${svc} --no-pager"
      echo "         journalctl -u ${svc} -n 50 --no-pager"
      echo "         systemctl restart ${svc}    (after finding the cause, not instead of it)"
      failed=1
      ;;
    *)
      printf '%-24s %s (unit not installed?)\n' "$svc" "${state:-unknown}"
      ;;
  esac
done

if [ -n "$PORTS" ]; then
  printf '\n== Listening TCP ports ==\n'
  IFS=',' read -r -a port_list <<< "$PORTS"
  for port in "${port_list[@]}"; do
    if ! printf '%s' "$port" | grep -Eq '^[0-9]+$'; then
      printf '%-8s %s\n' "$port" "skipped (not a port number)"
      continue
    fi
    if ss -ltnH "sport = :${port}" 2>/dev/null | grep -q .; then
      printf '%-8s %s\n' "$port" "listening"
    else
      printf '%-8s %s  <-- NOT LISTENING\n' "$port" "closed"
      failed=1
    fi
  done
fi

exit "$failed"
