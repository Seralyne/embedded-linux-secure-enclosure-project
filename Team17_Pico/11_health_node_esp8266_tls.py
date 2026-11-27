# 11 - Wi-Fi health node WITH TLS (build guide, Phase 10).
# Runs on the ESP8266 Feather HUZZAH (MicroPython), not the Pico.
#
# Same job as script 10: every 10 seconds it sends its own health to the
# Pi's MQTT broker. The difference: the link is encrypted (TLS, port 8883)
# and the node shows the broker its own certificate, so the broker knows
# it really is node-01. After Phase 9 the Pi no longer accepts plain MQTT
# from the network, so this is the version to use from then on.
#
# Tested on our Feather HUZZAH on 25 Nov 2026 with MicroPython 1.29.0
# (installed with flash mode dout): connects and reports every 10 s.
#
# Before you run it:
#   1. Do steps 1-2 of script 10 (MicroPython on the board, node_config.py).
#   2. In node_config.py set BROKER_PORT = 8883.
#   3. Copy these two files from the certificate folder to the board
#      (Thonny: View > Files, right-click > Upload to /):
#          node-01.key.der     the node's private key  (SECRET, never in git)
#          node-01.crt.der     the node's certificate
#   4. Save this file on the board as main.py.
#
# Watch it from the laptop (in the certificate folder):
#   mosquitto_sub -h <Pi address> -p 8883 --cafile ca.crt \
#       --cert operator.crt --key operator.key -t 'site/node-01/health' -v
#
# What TLS gives us here, and what it does not:
#   + nobody on the Wi-Fi can read or change the messages
#   + the broker only accepts a node that holds the node-01 key, and the
#     access list lets node-01 write its own health topic and nothing else
#   - the small TLS library on the ESP8266 (axTLS) cannot check the broker's
#     certificate. A fake broker could make the node talk to it. It would
#     only receive health numbers; the node has no rights and no wire to
#     the controller, so the damage stops there.
#
# If it does not connect:
#   * "OSError: -2" or a memory error right at connect: the ESP8266 has
#     little RAM for the TLS handshake. Power-cycle the board and try again
#     with nothing else running; keep this file small.
#   * The Pi's log (sudo journalctl -u mosquitto -n 20) says "certificate
#     required" or "peer did not return a certificate": your MicroPython is
#     an in-between version. Set OLD_STYLE = True below.
#   * "unknown ca" in the Pi's log: the .der files are not the ones made
#     together with the ca.crt that is on the Pi.

import gc
import json
import time

import machine
import network
from umqtt.simple import MQTTClient

try:
    import node_config as cfg
except ImportError:
    print("node_config.py is missing on the board - see the top of this file.")
    raise

TOPIC = b"site/node-01/health"
CLIENT_ID = b"node-01"
PUBLISH_EVERY_MS = 10000
RETRY_EVERY_S = 5
KEY_FILE = "node-01.key.der"
CERT_FILE = "node-01.crt.der"
OLD_STYLE = False      # True = always use the older MicroPython way (see top)

# Run the CPU at 160 MHz instead of 80. The TLS handshake (about 50 s at
# 80 MHz on our board) then takes about half as long.
machine.freq(160000000)

# Blue LED next to the antenna, GPIO2. It is "active low": 0 = on.
led = machine.Pin(2, machine.Pin.OUT, value=1)

# The ESP8266 MicroPython firmware switches on its own Wi-Fi access point
# at first boot. We don't need it, and an open door is an attack surface.
network.WLAN(network.AP_IF).active(False)
wlan = network.WLAN(network.STA_IF)
wlan.active(True)

uptime_ms = 0          # added up step by step, so it never wraps round
last_tick = time.ticks_ms()
reconnects = 0

# Every network wait gets a time limit: if the broker does not answer for
# SOCKET_TIMEOUT_S (for example it is gone, or the Wi-Fi dropped), the wait
# raises OSError and run() connects again from scratch.
SOCKET_TIMEOUT_S = 60


class TimeLimitedTLS:
    """Gives umqtt's socket a time limit before the TLS layer wraps it."""

    def __init__(self, ctx):
        self.ctx = ctx

    def wrap_socket(self, sock, **kwargs):
        sock.settimeout(SOCKET_TIMEOUT_S)
        return self.ctx.wrap_socket(sock, **kwargs)


def blink(ms=50):
    led.value(0)
    time.sleep_ms(ms)
    led.value(1)


def wifi_up():
    if wlan.isconnected():
        return
    print("Wi-Fi: connecting to", cfg.WIFI_SSID)
    wlan.connect(cfg.WIFI_SSID, cfg.WIFI_PASSWORD)
    for i in range(40):                     # up to 20 s
        if wlan.isconnected():
            break
        time.sleep_ms(500)
    if not wlan.isconnected():
        raise OSError("Wi-Fi did not connect")
    print("Wi-Fi: connected, IP", wlan.ifconfig()[0])


def load(name):
    with open(name, "rb") as f:
        return f.read()


def mqtt_up():
    gc.collect()                    # the TLS handshake needs all the RAM it can get
    key = load(KEY_FILE)
    cert = load(CERT_FILE)
    client = None
    if not OLD_STYLE:
        try:
            # newer MicroPython (1.22 and later): hand over an SSLContext
            import ssl
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            try:
                ctx.verify_mode = ssl.CERT_NONE     # axTLS cannot check the broker
            except (AttributeError, ValueError):
                pass
            ctx.load_cert_chain(cert, key)
            client = MQTTClient(CLIENT_ID, cfg.BROKER, port=cfg.BROKER_PORT,
                                keepalive=30, ssl=TimeLimitedTLS(ctx))
        except (AttributeError, TypeError, ValueError, NotImplementedError):
            client = None
    if client is None:
        # older MicroPython: key and certificate go in as ssl_params
        client = MQTTClient(CLIENT_ID, cfg.BROKER, port=cfg.BROKER_PORT,
                            keepalive=30, ssl=True,
                            ssl_params={"key": key, "cert": cert})
    del key, cert
    gc.collect()
    # If the node dies or loses Wi-Fi, the broker announces it for us.
    client.set_last_will(TOPIC, b'{"node":"node-01","online":false}', retain=True)
    client.connect()
    print("MQTT over TLS: connected to", cfg.BROKER)
    return client


def tick():
    global uptime_ms, last_tick
    now = time.ticks_ms()
    uptime_ms += time.ticks_diff(now, last_tick)
    last_tick = now


def health():
    return json.dumps({
        "node": "node-01",
        "online": True,
        "uptime_s": uptime_ms // 1000,
        "rssi": wlan.status("rssi"),
        "free_heap": gc.mem_free(),
        "reconnects": reconnects,
    })


def run():
    global reconnects
    client = None
    first = True
    while True:
        try:
            if client is None:
                wifi_up()
                client = mqtt_up()
                if not first:
                    reconnects += 1
                first = False
            gc.collect()
            tick()
            msg = health()
            # QoS 1: the broker must answer every report (PUBACK). With QoS 0
            # a dead connection is never noticed - the ESP8266 kept "sending"
            # into nothing after a broker restart in our test.
            client.publish(TOPIC, msg.encode(), retain=True, qos=1)
            print("sent", msg)
            blink()
            time.sleep_ms(PUBLISH_EVERY_MS)
        except OSError as e:
            # Wi-Fi or broker gone: drop the connection, wait, try again.
            print("lost connection:", e, "- retrying in", RETRY_EVERY_S, "s")
            try:
                if client:
                    client.sock.close()
            except Exception:
                pass
            client = None
            time.sleep(RETRY_EVERY_S)
            tick()


run()
