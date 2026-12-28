#!/usr/bin/env bash
# TransitionProof Infrastructure Lab - top CPU and memory processes.
#
# Usage: ./process_top.sh [count]        (default 10)
#
# ps output is trimmed with awk before printing so the command column stays readable in a
# terminal capture for an incident ticket.
set -u

COUNT="${1:-10}"

case "$COUNT" in
  '' | *[!0-9]*)
    echo "usage: $0 [count]   (count must be a positive integer)" >&2
    exit 64
    ;;
esac
if [ "$COUNT" -lt 1 ]; then
  echo "usage: $0 [count]   (count must be a positive integer)" >&2
  exit 64
fi

printf '== Top %s processes by CPU ==\n' "$COUNT"
ps -eo pid,ppid,user,%cpu,%mem,rss,etime,args --sort=-%cpu \
  | head -n "$((COUNT + 1))" \
  | awk '{ printf "%-8s %-8s %-10s %6s %6s %10s %-10s %s\n", $1, $2, $3, $4, $5, $6, $7, $8 }'

printf '\n== Top %s processes by resident memory (RSS KB) ==\n' "$COUNT"
ps -eo pid,ppid,user,%cpu,%mem,rss,etime,args --sort=-%mem \
  | head -n "$((COUNT + 1))" \
  | awk '{ printf "%-8s %-8s %-10s %6s %6s %10s %-10s %s\n", $1, $2, $3, $4, $5, $6, $7, $8 }'

printf '\nReminder: %%cpu is an average since the process started, not "now".\n'
printf 'For an instantaneous view: top -o %%CPU -n 1 -b | head -n 20  (or pidstat -u 1 5).\n'
