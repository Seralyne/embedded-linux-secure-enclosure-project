#!/bin/sh
# Nightly rotation of the append-only audit log.
#
#   audit.log                      today's log, append-only
#   audit-YYYYmmdd-HHMMSS.log.gz   older days, compressed and read-only
#
# The gateway does not need a restart: it opens the new file by itself.
set -eu

LOG_DIR="/var/log/gateway"
LOG_FILE="$LOG_DIR/audit.log"
KEEP=14          # how many old files to keep

now() { date -Iseconds; }

if [ ! -f "$LOG_FILE" ]; then
    echo "$(now) - LOG ROTATION ERROR: Target log file not found." >&2
    exit 1
fi
if [ ! -s "$LOG_FILE" ]; then
    echo "$(now) - LOG ROTATION: Log is empty, nothing to rotate."
    exit 0
fi

ARCHIVE="$LOG_DIR/audit-$(date +%Y%m%d-%H%M%S).log"

# 1. lift append-only for a moment and move today's log aside
chattr -a "$LOG_FILE"
mv "$LOG_FILE" "$ARCHIVE"

# 2. new empty log, append-only again
touch "$LOG_FILE"
chown gateway:adm "$LOG_FILE"
chmod 0640 "$LOG_FILE"
chattr +a "$LOG_FILE"
echo "$(date +%Y-%m-%dT%H:%M:%S%z) rotate LOG_ROTATED previous=$(basename "$ARCHIVE").gz" >> "$LOG_FILE"

# 3. give the gateway a moment to switch files, then pack the old one and
#    make it immutable (cannot be changed or deleted, even by root)
sleep 2
gzip -9 "$ARCHIVE"
chown root:adm "$ARCHIVE.gz"
chmod 0440 "$ARCHIVE.gz"
chattr +i "$ARCHIVE.gz"

# 4. drop the oldest files beyond KEEP
ls -1 "$LOG_DIR"/audit-*.log.gz 2>/dev/null | sort -r | tail -n +$((KEEP + 1)) |
while read -r old; do
    chattr -i "$old"
    rm -f "$old"
    echo "$(now) - LOG ROTATION: Removed old archive $(basename "$old")."
done

echo "$(now) - LOG ROTATION: Log successfully rotated to $(basename "$ARCHIVE").gz."
