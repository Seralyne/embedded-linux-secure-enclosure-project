#!/bin/sh
# Health check, run every 5 minutes by gateway_healthcheck.timer.
# One line per run goes to /var/log/gateway_health.log.
# Exit code 0 = all fine, 1 = something needs attention.

STATE_FILE="/run/gateway/state.json"
problems=""

add() { problems="${problems:+$problems; }$1"; }

for unit in gateway mosquitto lighttpd; do
    systemctl is-active --quiet "$unit.service" || add "$unit service is STOPPED"
done

if [ -f "$STATE_FILE" ]; then
    age=$(( $(date +%s) - $(stat -c %Y "$STATE_FILE") ))
    [ "$age" -le 10 ] || add "gateway state file is ${age}s old"
    grep -q '"link":true' "$STATE_FILE" || add "no data from the Pico"
else
    add "gateway state file is missing"
fi

lsattr /var/log/gateway/audit.log 2>/dev/null | cut -d' ' -f1 | grep -q a \
    || add "audit log is not append-only"

disk=$(df --output=pcent / | tail -n 1 | tr -dc '0-9')
[ "${disk:-0}" -lt 90 ] || add "SD card is ${disk}% full"

if [ -z "$problems" ]; then
    echo "$(date -Iseconds) - HEALTH CHECK: Gateway service is running normally (services, state file, Pico link, audit log, disk)."
    exit 0
fi
echo "$(date -Iseconds) - HEALTH CHECK CRITICAL: $problems." >&2
exit 1
