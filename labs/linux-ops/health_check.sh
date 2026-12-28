#!/usr/bin/env bash
# TransitionProof Infrastructure Lab - one-shot Linux host health check.
#
# Reads /proc and df (no external packages, no network, read-only). Prints one line per
# resource with OK / WARN / CRIT and exits with the worst level seen:
#   0 = all OK    1 = at least one WARN    2 = at least one CRIT
# so it can be scheduled from cron or systemd-timer and alert on a non-zero exit.
#
# Usage:
#   ./health_check.sh
#   CPU_WARN=75 MEM_WARN=80 DISK_WARN=80 DISK_PATH=/var ./health_check.sh
#
# Thresholds are environment variables on purpose: the same script serves a web server
# (disk / at 80 %) and a database host (memory at 80 %) without editing it.
set -u

CPU_WARN="${CPU_WARN:-80}"
CPU_CRIT="${CPU_CRIT:-95}"
MEM_WARN="${MEM_WARN:-85}"
MEM_CRIT="${MEM_CRIT:-95}"
DISK_WARN="${DISK_WARN:-85}"
DISK_CRIT="${DISK_CRIT:-95}"
DISK_PATH="${DISK_PATH:-/}"
SAMPLE_SECONDS="${SAMPLE_SECONDS:-1}"

status=0

say() { printf '%s\n' "$*"; }

mark() {
  # mark LEVEL message
  local level="$1"
  local message="$2"
  printf '[%-4s] %s\n' "$level" "$message"
  case "$level" in
    CRIT) status=2 ;;
    WARN) if [ "$status" -lt 1 ]; then status=1; fi ;;
    *) ;;
  esac
}

cpu_sample() {
  # Two /proc/stat reads; busy % = 1 - delta(idle + iowait) / delta(all fields).
  local t1 i1 t2 i2
  read -r t1 i1 < <(awk '/^cpu / { print $2+$3+$4+$5+$6+$7+$8, $5+$6 }' /proc/stat)
  sleep "$SAMPLE_SECONDS"
  read -r t2 i2 < <(awk '/^cpu / { print $2+$3+$4+$5+$6+$7+$8, $5+$6 }' /proc/stat)
  awk -v t1="$t1" -v i1="$i1" -v t2="$t2" -v i2="$i2" \
    'BEGIN { d = t2 - t1; if (d <= 0) { print "0.0"; exit } printf "%.1f", (1 - (i2 - i1) / d) * 100 }'
}

mem_used() {
  awk '/^MemTotal:/ { total = $2 } /^MemAvailable:/ { avail = $2 } \
    END { if (total == 0) { print "0.0"; exit } printf "%.1f", (1 - avail / total) * 100 }' /proc/meminfo
}

disk_used() {
  df -P "$DISK_PATH" 2>/dev/null | awk 'NR == 2 { gsub("%", "", $5); print $5 }'
}

check_high() {
  # check_high LABEL VALUE WARN CRIT UNIT
  local label="$1" value="$2" warn="$3" crit="$4" unit="$5"
  if awk -v v="$value" -v c="$crit" 'BEGIN { exit !(v >= c) }'; then
    mark CRIT "$label is ${value}${unit} (critical threshold ${crit}${unit})"
  elif awk -v v="$value" -v w="$warn" 'BEGIN { exit !(v >= w) }'; then
    mark WARN "$label is ${value}${unit} (warning threshold ${warn}${unit})"
  else
    mark OK "$label is ${value}${unit} (warn ${warn}${unit}, crit ${crit}${unit})"
  fi
}

say "== TransitionProof host health: $(hostname) @ $(date -u '+%Y-%m-%dT%H:%M:%SZ') =="

say "uptime : $(uptime | sed 's/^ *//')"
load1=$(awk '{ print $1 }' /proc/loadavg)
cpus=$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 1)
# Load is compared with the CPU count: 1.0 per core is "fully busy", not a fault by itself.
load_per_cpu=$(awk -v l="$load1" -v c="$cpus" 'BEGIN { printf "%.2f", l / c }')
if awk -v v="$load_per_cpu" 'BEGIN { exit !(v >= 1.0) }'; then
  mark WARN "load average (1m) ${load1} on ${cpus} CPU(s) = ${load_per_cpu} per CPU (>= 1.00)"
elif awk -v v="$load_per_cpu" 'BEGIN { exit !(v >= 0.7) }'; then
  mark OK "load average (1m) ${load1} on ${cpus} CPU(s) = ${load_per_cpu} per CPU (elevated, below alert)"
else
  mark OK "load average (1m) ${load1} on ${cpus} CPU(s) = ${load_per_cpu} per CPU"
fi

cpu=$(cpu_sample)
check_high "CPU busy" "$cpu" "$CPU_WARN" "$CPU_CRIT" "%"

mem=$(mem_used)
check_high "Memory used" "$mem" "$MEM_WARN" "$MEM_CRIT" "%"

disk=$(disk_used)
if [ -z "$disk" ]; then
  mark WARN "disk usage on ${DISK_PATH}: df could not read the mount point"
else
  check_high "Disk ${DISK_PATH} used" "$disk" "$DISK_WARN" "$DISK_CRIT" "%"
fi

say ""
say "Next step when something is WARN/CRIT:"
say "  ./process_top.sh 10                       # who is using the CPU or memory"
say "  df -h ${DISK_PATH} && du -xh / --max-depth=1 2>/dev/null | sort -h | tail"
say "  journalctl -p err --since '30 minutes ago' --no-pager | tail -n 50"

exit "$status"
