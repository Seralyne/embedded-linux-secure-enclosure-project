#!/bin/sh
# Deploy the gateway on the Raspberry Pi. Safe to run again at any time.
#
#   sudo ./gateway/setup_pi.sh
#
# Installs: the gateway program (as its own unprivileged user), its helper
# scripts and timers, the append-only audit log, persistent journald and the
# local status page. Mosquitto and lighttpd must already be installed.
# Security hardening (SSH, firewall, TLS) is a separate step:
#   sudo ./gateway/setup_security.sh
set -eu

if [ "$(id -u)" -ne 0 ]; then
    echo "Run this script with sudo or as root." >&2
    exit 1
fi

REPO_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
INSTALL_DIR="/opt/gateway"
SCRIPT_DIR="$INSTALL_DIR/scripts"
VENV_DIR="$INSTALL_DIR/venv"
SYSTEMD_DIR="/etc/systemd/system"
JOURNALD_DIR="/etc/systemd/journald.conf.d"
DEFAULTS_FILE="/etc/default/gateway"
WEB_DIR="/var/www/html"

require_command() {
    if ! command -v "$1" >/dev/null 2>&1; then
        echo "Missing required command: $1" >&2
        exit 1
    fi
}

require_command python3
require_command systemctl
require_command install
require_command chattr

if ! systemctl cat mosquitto.service >/dev/null 2>&1; then
    echo "Mosquitto is not installed. Install mosquitto before deploying the gateway." >&2
    exit 1
fi

if ! python3 -m venv --help >/dev/null 2>&1; then
    echo "The Python venv module is missing. Install python3-venv first." >&2
    exit 1
fi

# --- the gateway runs as its own user, with access to the serial port only
if ! id gateway >/dev/null 2>&1; then
    useradd --system --no-create-home --home-dir /nonexistent \
        --shell /usr/sbin/nologin --groups dialout gateway
fi

# --- program and helper scripts
install -d -m 0755 "$INSTALL_DIR" "$SCRIPT_DIR"
install -m 0755 "$REPO_DIR/gateway/gateway.py" "$INSTALL_DIR/gateway.py"
install -m 0755 "$REPO_DIR/gateway/gateway_sysinfo.py" "$INSTALL_DIR/gateway_sysinfo.py"
install -m 0755 "$REPO_DIR/gateway/shell_scripts/gateway_healthcheck.sh" "$SCRIPT_DIR/gateway_healthcheck.sh"
install -m 0755 "$REPO_DIR/gateway/shell_scripts/gateway_rotate.sh" "$SCRIPT_DIR/gateway_rotate.sh"
install -m 0755 "$REPO_DIR/gateway/shell_scripts/gateway_log_setup.sh" "$SCRIPT_DIR/gateway_log_setup.sh"
rm -f "$SCRIPT_DIR/gateway_status_page.sh"      # replaced by gateway_sysinfo.py

if [ ! -x "$VENV_DIR/bin/python3" ]; then
    python3 -m venv "$VENV_DIR"
fi
if ! "$VENV_DIR/bin/python3" -c 'import paho.mqtt.client, serial' 2>/dev/null; then
    "$VENV_DIR/bin/pip" install --disable-pip-version-check paho-mqtt pyserial
fi

# --- systemd units, timers, runtime folder, log rotation of helper logs
for unit in \
    gateway.service \
    gateway_healthcheck.service \
    gateway_healthcheck.timer \
    gateway_rotate.service \
    gateway_rotate.timer \
    gateway_status_page.service \
    gateway_status_page.timer
do
    install -m 0644 "$REPO_DIR/config/gateway/$unit" "$SYSTEMD_DIR/$unit"
done
install -m 0644 "$REPO_DIR/config/gateway/tmpfiles-gateway.conf" /etc/tmpfiles.d/gateway.conf
systemd-tmpfiles --create /etc/tmpfiles.d/gateway.conf
install -m 0644 "$REPO_DIR/config/gateway/logrotate-gateway" /etc/logrotate.d/gateway

install -d -m 0755 "$JOURNALD_DIR"
install -m 0644 \
    "$REPO_DIR/config/gateway/journald.conf.d/99-gateway-persistent.conf" \
    "$JOURNALD_DIR/99-gateway-persistent.conf"

if [ ! -f "$DEFAULTS_FILE" ]; then
    printf '%s\n' 'GATEWAY_SERIAL_PORT=/dev/serial0' > "$DEFAULTS_FILE"
    chmod 0644 "$DEFAULTS_FILE"
fi

"$SCRIPT_DIR/gateway_log_setup.sh"

# --- local status page (static files + lighttpd settings)
if command -v lighttpd >/dev/null 2>&1; then
    install -d -m 0755 "$WEB_DIR"
    for file in index.html dashboard.css dashboard.js; do
        install -m 0644 "$REPO_DIR/gateway/www/$file" "$WEB_DIR/$file"
    done
    rm -f "$WEB_DIR/index.lighttpd.html"
    install -m 0644 "$REPO_DIR/config/lighttpd/50-gateway.conf" /etc/lighttpd/conf-available/50-gateway.conf
    lighttpd-enable-mod setenv gateway >/dev/null || true
    lighttpd-disable-mod javascript-alias >/dev/null 2>&1 || true
    lighttpd -tt -f /etc/lighttpd/lighttpd.conf >/dev/null
    systemctl enable lighttpd >/dev/null 2>&1
    systemctl restart lighttpd
else
    echo "lighttpd is not installed; install it before using the status page." >&2
fi

systemctl daemon-reload
systemctl restart systemd-journald
systemctl enable --now mosquitto.service
systemctl enable gateway.service gateway_healthcheck.timer gateway_rotate.timer gateway_status_page.timer
systemctl restart gateway.service
systemctl restart gateway_healthcheck.timer gateway_rotate.timer gateway_status_page.timer

echo "Gateway deployment completed."
echo "Serial port: $(sed -n 's/^GATEWAY_SERIAL_PORT=//p' "$DEFAULTS_FILE")"
echo "Audit log: /var/log/gateway/audit.log"
echo "Status page: http://$(hostname)/  (files in $WEB_DIR, live data in /run/gateway)"
