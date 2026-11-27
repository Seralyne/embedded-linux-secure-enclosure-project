#!/bin/sh
# Phase 9: harden the Raspberry Pi. Safe to run again at any time.
#
#   sudo ./gateway/setup_security.sh /path/to/certs
#
# /path/to/certs must hold ca.crt, server.crt and server.key, made on the
# operator's laptop with tools/make_certs.sh (the CA key stays on the laptop).
#
# What it does:
#   1. network settings (sysctl)
#   2. Mosquitto: TLS on 8883 with client certificates, plain MQTT only on
#      127.0.0.1 with a password, one access list per listener
#   3. firewall (nftables): drop everything except SSH, the status page and
#      MQTT-TLS from local networks
#   4. SSH: keys only, no root, one allowed user
#
# Keep your current SSH session open while this runs, and test a NEW
# login from a second terminal before you close it.
set -eu

if [ "$(id -u)" -ne 0 ]; then
    echo "Run this script with sudo or as root." >&2
    exit 1
fi

CERT_SRC="${1:?usage: setup_security.sh <folder with ca.crt server.crt server.key>}"
REPO_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
CONF="$REPO_DIR/config"

for file in ca.crt server.crt server.key; do
    [ -f "$CERT_SRC/$file" ] || { echo "Missing $CERT_SRC/$file" >&2; exit 1; }
done
if [ -e "$CERT_SRC/ca.key" ]; then
    echo "ca.key must not be on the gateway. Remove it from $CERT_SRC first." >&2
    exit 1
fi
openssl verify -CAfile "$CERT_SRC/ca.crt" "$CERT_SRC/server.crt" >/dev/null

# --- 1. network settings
install -m 0644 "$CONF/sysctl/60-gateway-hardening.conf" /etc/sysctl.d/60-gateway-hardening.conf
sysctl -q --system

# --- 2. Mosquitto: certificates, password for the gateway program, ACLs
install -m 0644 -o root -g root "$CERT_SRC/ca.crt" /etc/mosquitto/ca_certificates/ca.crt
install -m 0644 -o root -g root "$CERT_SRC/server.crt" /etc/mosquitto/certs/server.crt
install -m 0640 -o root -g mosquitto "$CERT_SRC/server.key" /etc/mosquitto/certs/server.key

install -d -m 0750 -o root -g root /etc/gateway
if [ ! -f /etc/gateway/mqtt.env ]; then
    password=$(openssl rand -hex 24)
    umask 077
    printf '%s\n' "GATEWAY_MQTT_HOST=127.0.0.1" "GATEWAY_MQTT_PORT=1883" \
        "GATEWAY_MQTT_USER=gateway" "GATEWAY_MQTT_PASSWORD=$password" > /etc/gateway/mqtt.env
    umask 022
else
    password=$(sed -n 's/^GATEWAY_MQTT_PASSWORD=//p' /etc/gateway/mqtt.env)
fi
chmod 0600 /etc/gateway/mqtt.env
: > /etc/mosquitto/passwd
chmod 0640 /etc/mosquitto/passwd
mosquitto_passwd -b /etc/mosquitto/passwd gateway "$password"
unset password
# Mosquitto wants these files owned by its own user and not world-readable
chown mosquitto:mosquitto /etc/mosquitto/passwd
chmod 0640 /etc/mosquitto/passwd
install -m 0640 -o mosquitto -g mosquitto "$CONF/mosquitto/acl_local" /etc/mosquitto/acl_local
install -m 0640 -o mosquitto -g mosquitto "$CONF/mosquitto/acl_tls" /etc/mosquitto/acl_tls
install -m 0644 "$CONF/mosquitto/gateway.conf" /etc/mosquitto/conf.d/gateway.conf
systemctl restart mosquitto
systemctl restart gateway
sleep 2
systemctl is-active --quiet mosquitto || { echo "Mosquitto did not start. See: journalctl -u mosquitto" >&2; exit 1; }

# --- 3. firewall
nft -c -f "$CONF/nftables/nftables.conf"
install -m 0755 "$CONF/nftables/nftables.conf" /etc/nftables.conf
systemctl enable nftables >/dev/null 2>&1
systemctl restart nftables

# --- 4. SSH (checked before it is loaded, so a typo cannot lock us out)
if [ ! -s /home/azem/.ssh/authorized_keys ]; then
    echo "User azem has no SSH key yet. Not touching SSH." >&2
    exit 1
fi
install -m 0600 "$CONF/ssh/10-gateway-hardening.conf" /etc/ssh/sshd_config.d/10-gateway-hardening.conf
if ! sshd -t; then
    rm -f /etc/ssh/sshd_config.d/10-gateway-hardening.conf
    echo "sshd refused the new settings; they were removed again." >&2
    exit 1
fi
passwd -l root >/dev/null
systemctl reload ssh

echo "Security hardening completed."
echo "Now test a NEW SSH login from a second terminal before closing this one."
