#!/usr/bin/env python3
"""Security test of the gateway, run from the operator's LAPTOP.

    pip install paho-mqtt
    python3 test_security.py <pi address> <folder with the certificates>
    python3 test_security.py 192.168.3.2 ~/team17-pki

The folder is the one made by make_certs.sh (ca.crt, operator.*, node-01.*).
Each line is PASS or FAIL. Nothing on the Pi is changed, except that the
lock command {"relay":0} (lock) is sent once.
"""

import json
import os
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time

import paho.mqtt.client as mqtt

HOST = sys.argv[1] if len(sys.argv) > 1 else '192.168.3.2'
PKI = os.path.expanduser(sys.argv[2] if len(sys.argv) > 2 else '.')
CA = os.path.join(PKI, 'ca.crt')
results = {'pass': 0, 'fail': 0}


def report(ok, text):
    results['pass' if ok else 'fail'] += 1
    print(('PASS  ' if ok else 'FAIL  ') + text, flush=True)


def port_open(port, timeout=3):
    try:
        with socket.create_connection((HOST, port), timeout=timeout):
            return True
    except OSError:
        return False


def tls_handshake(cert=None, key=None, ca=CA, version=None, ciphers=None):
    """Try a TLS handshake and a real MQTT CONNECT. Returns (ok, detail)."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(ca)
    if version is not None:
        context.minimum_version = version
        context.maximum_version = version
    if ciphers:
        context.set_ciphers(ciphers)
    if cert:
        context.load_cert_chain(cert, key)
    try:
        with socket.create_connection((HOST, 8883), timeout=5) as raw:
            with context.wrap_socket(raw, server_hostname=HOST) as tls:
                # MQTT 3.1.1 CONNECT, client id "probe", clean session
                tls.sendall(bytes.fromhex('101100044d5154540402003c000570726f6265'))
                tls.settimeout(4)
                answer = tls.recv(4)
                # CONNACK with return code 0 = the broker let us in
                ok = len(answer) == 4 and answer[0] == 0x20 and answer[3] == 0
                return ok, '%s %s connack=%s' % (tls.version(), tls.cipher()[0], answer.hex())
    except (OSError, ssl.SSLError) as exc:
        return False, type(exc).__name__ + ': ' + str(exc)[:70]


class Client:
    """Small MQTT-over-TLS client with one identity (certificate)."""

    def __init__(self, name):
        self.name = name
        self.messages = []
        self.connected = threading.Event()
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                  client_id='sectest-' + name)
        self.client.tls_set(ca_certs=CA,
                            certfile=os.path.join(PKI, name + '.crt'),
                            keyfile=os.path.join(PKI, name + '.key'),
                            tls_version=ssl.PROTOCOL_TLS_CLIENT)
        self.client.on_connect = lambda c, u, f, rc, p=None: (
            self.connected.set() if not rc.is_failure else None)
        self.client.on_message = lambda c, u, m: self.messages.append(
            (m.topic, m.payload.decode('utf-8', 'replace')))

    def __enter__(self):
        self.client.connect(HOST, 8883, keepalive=20)
        self.client.loop_start()
        self.connected.wait(6)
        return self

    def __exit__(self, *args):
        self.client.loop_stop()
        self.client.disconnect()

    def saw(self, topic, text=''):
        return any(t == topic and text in p for t, p in self.messages)


def main():
    print('--- firewall and open ports (seen from this laptop)')
    report(port_open(22), 'SSH port 22 is reachable')
    report(port_open(80), 'status page port 80 is reachable')
    report(port_open(8883), 'MQTT-TLS port 8883 is reachable')
    report(not port_open(1883), 'plain MQTT port 1883 is NOT reachable')
    report(not port_open(8080) and not port_open(5900) and not port_open(111),
           'other ports (8080, 5900, 111) are NOT reachable')

    print('--- TLS: who is let in')
    op = (os.path.join(PKI, 'operator.crt'), os.path.join(PKI, 'operator.key'))
    node = (os.path.join(PKI, 'node-01.crt'), os.path.join(PKI, 'node-01.key'))
    ok, detail = tls_handshake(*op)
    report(ok, 'operator certificate is accepted, server certificate checks out (%s)' % detail)
    ok, detail = tls_handshake()
    report(not ok, 'no client certificate: refused (%s)' % detail)

    with tempfile.TemporaryDirectory() as temp:
        rogue_key, rogue_crt = temp + '/rogue.key', temp + '/rogue.crt'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                        '-keyout', rogue_key, '-out', rogue_crt, '-days', '2',
                        '-subj', '/CN=operator'], check=True, capture_output=True)
        ok, detail = tls_handshake(rogue_crt, rogue_key)
        report(not ok, 'certificate from a foreign CA (even with the name "operator"): refused (%s)' % detail)
        try:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.load_verify_locations(rogue_crt)
            with socket.create_connection((HOST, 8883), timeout=5) as raw:
                context.wrap_socket(raw, server_hostname=HOST).close()
            report(False, 'a client that trusts a different CA must not accept the server')
        except ssl.SSLError:
            report(True, 'the server proves who it is: a client with a different CA does not trust it')

    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', DeprecationWarning)
        try:
            ok, detail = tls_handshake(*op, version=ssl.TLSVersion.TLSv1_1)
        except ValueError as exc:
            ok, detail = False, str(exc)
    report(not ok, 'old TLS 1.1 cannot be used: refused by the Pi, or not even '
                   'offered by this laptop (%s)' % detail)
    ok, detail = tls_handshake(*node, version=ssl.TLSVersion.TLSv1_2,
                               ciphers='AES128-SHA256:AES256-SHA256')
    report(ok, 'ESP8266-style handshake works: TLS 1.2, RSA key exchange, node certificate (%s)' % detail)
    try:
        with socket.create_connection((HOST, 8883), timeout=5) as raw:
            raw.sendall(bytes.fromhex('101100044d5154540402003c000570726f6265'))
            raw.settimeout(3)
            answer = raw.recv(4)
        report(not (len(answer) == 4 and answer[0] == 0x20), 'unencrypted MQTT on 8883: refused')
    except OSError:
        report(True, 'unencrypted MQTT on 8883: refused')

    print('--- access control: who may use which topic')
    with Client('operator') as operator, Client('node-01') as node_client:
        report(operator.connected.is_set() and node_client.connected.is_set(),
               'operator and node-01 both connect with their certificates')
        operator.client.subscribe('site/#')
        node_client.client.subscribe('site/#')
        time.sleep(1)

        node_client.client.publish('site/node-01/health', json.dumps(
            {'node': 'node-01', 'online': True, 'uptime_s': 5, 'rssi': -60,
             'free_heap': 30000, 'reconnects': 0}))
        time.sleep(1.5)
        report(operator.saw('site/node-01/health', '"uptime_s": 5'),
               'node-01 may publish its health, the operator sees it')

        node_client.client.publish('site/gateway-01/cmd', '{"relay":1}')
        node_client.client.publish('site/gateway-01/status', '{"fake":1}')
        operator.client.publish('site/gateway-01/status', '{"fake":2}')
        operator.client.publish('site/gateway-01/alarm', '{"fake":3}')
        operator.client.publish('site/node-01/health', '{"fake":4}')
        time.sleep(1.5)
        report(not operator.saw('site/gateway-01/cmd', '"relay":1'),
               'node-01 may NOT send lock commands (the broker drops them)')
        report(not operator.saw('site/gateway-01/status', 'fake'),
               'nobody but the gateway may publish status')
        report(not operator.saw('site/gateway-01/alarm', 'fake')
               and not operator.saw('site/node-01/health', 'fake'),
               'the operator may NOT fake alarms or node health')
        report(not node_client.messages,
               'node-01 may NOT read any topic (it received %d messages)' % len(node_client.messages))

        operator.client.publish('site/gateway-01/cmd', '{"relay":0}')
        time.sleep(1.5)
        report(operator.saw('site/gateway-01/cmd', '{"relay":0}'),
               'the operator may send a lock command')
        node_client.client.publish('site/node-01/health', json.dumps(
            {'node': 'node-01', 'online': False}))
        time.sleep(0.5)

    print()
    print('RESULT: %d passed, %d failed' % (results['pass'], results['fail']))
    return 0 if results['fail'] == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
