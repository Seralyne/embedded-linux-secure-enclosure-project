#!/bin/sh
# Make our own small certificate authority (CA) and the certificates for
# MQTT over TLS. Run this on the OPERATOR'S LAPTOP, not on the Pi:
# the CA key (ca.key) must never be copied to the gateway.
#
#   ./make_certs.sh <folder> [extra IP address of the Pi ...]
#   ./make_certs.sh ~/team17-pki 192.168.3.2
#
# Result in <folder>:
#   ca.crt  ca.key                      the CA (keep ca.key secret, offline)
#   server.crt  server.key              for Mosquitto on the Pi
#   operator.crt  operator.key          for the laptop (mosquitto_pub/sub)
#   node-01.crt  node-01.key  + .der    for the ESP8266 (it needs DER files)
#
# All keys are RSA 2048: the small TLS library on the ESP8266 cannot use
# elliptic-curve certificates. Running the script again keeps what exists
# and only makes what is missing (delete a .crt to renew it).
set -eu

DIR="${1:?usage: make_certs.sh <folder> [pi-ip ...]}"
shift
mkdir -p "$DIR"
chmod 700 "$DIR"
cd "$DIR"
umask 077

CA_DAYS=1095
CERT_DAYS=397
TMP=$(mktemp -d)                 # request and extension files go here
trap 'rm -rf "$TMP"' EXIT

if [ ! -f ca.key ]; then
    openssl genrsa -out ca.key 3072
    openssl req -x509 -new -key ca.key -sha256 -days "$CA_DAYS" \
        -subj "/O=Team 17 EMLI/CN=Team 17 Gateway CA" \
        -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
        -addext "keyUsage=critical,keyCertSign,cRLSign" -out ca.crt
    echo "made CA"
fi

SAN="DNS:gateway-01,DNS:gateway-01.local,DNS:localhost,IP:127.0.0.1"
for ip in "$@"; do SAN="$SAN,IP:$ip"; done

if [ ! -f server.crt ]; then
    openssl genrsa -out server.key 2048
    openssl req -new -key server.key -subj "/O=Team 17 EMLI/CN=gateway-01" -out "$TMP/server.csr"
    printf '%s\n' "basicConstraints=CA:FALSE" "keyUsage=critical,digitalSignature,keyEncipherment" \
        "extendedKeyUsage=serverAuth" "subjectAltName=$SAN" > "$TMP/server.ext"
    openssl x509 -req -in "$TMP/server.csr" -CA ca.crt -CAkey ca.key -CAcreateserial \
        -sha256 -days "$CERT_DAYS" -extfile "$TMP/server.ext" -out server.crt
    echo "made server certificate for: $SAN"
fi

client() {
    name="$1"
    [ -f "$name.crt" ] && return 0
    openssl genrsa -out "$name.key" 2048
    openssl req -new -key "$name.key" -subj "/O=Team 17 EMLI/CN=$name" -out "$TMP/$name.csr"
    printf '%s\n' "basicConstraints=CA:FALSE" "keyUsage=critical,digitalSignature,keyEncipherment" \
        "extendedKeyUsage=clientAuth" > "$TMP/$name.ext"
    openssl x509 -req -in "$TMP/$name.csr" -CA ca.crt -CAkey ca.key -CAcreateserial \
        -sha256 -days "$CERT_DAYS" -extfile "$TMP/$name.ext" -out "$name.crt"
    echo "made client certificate: $name"
}

client operator
client node-01

# the ESP8266 (MicroPython) reads key and certificate in DER form
if [ ! -f node-01.crt.der ]; then
    openssl x509 -in node-01.crt -outform DER -out node-01.crt.der
    openssl rsa -in node-01.key -outform DER -traditional -out node-01.key.der 2>/dev/null \
        || openssl rsa -in node-01.key -outform DER -out node-01.key.der
fi

chmod 600 ./*.key ./*.der 2>/dev/null || true
chmod 644 ./*.crt
echo
echo "Copy to the Pi ONLY: ca.crt server.crt server.key"
echo "Never copy ca.key anywhere. Never put any .key file on GitHub."
