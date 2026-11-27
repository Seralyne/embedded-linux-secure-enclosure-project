#!/bin/sh
# Create the audit log and make it append-only.
# Append-only means: lines can be added, but nothing can be changed or
# removed, not even by root, until the attribute is taken off again.
set -eu

LOG_DIR="/var/log/gateway"
LOG_FILE="$LOG_DIR/audit.log"

install -d -m 0755 -o root -g root "$LOG_DIR"
if [ -e "$LOG_FILE" ]; then
    chattr -a "$LOG_FILE"
else
    touch "$LOG_FILE"
fi
# the gateway user may add lines; group adm may read; nobody else
chown gateway:adm "$LOG_FILE"
chmod 0640 "$LOG_FILE"
chattr +a "$LOG_FILE"

echo "$(date +%Y-%m-%dT%H:%M:%S%z) setup LOG_READY path=$LOG_FILE append_only=true" >> "$LOG_FILE"
