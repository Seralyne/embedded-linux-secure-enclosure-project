# 12 - Operator console. Runs on the LAPTOP, not on the Pico or the Pi.
#
# It connects to the Pi's MQTT broker the secure way (TLS, port 8883, with the
# operator certificate), shows every message the gateway publishes, and lets
# you send the two lock commands.
#
# Needs Python 3 and paho-mqtt:
#   In Thonny: interpreter (bottom-right) = "Local Python 3",
#   then Tools > Manage packages > search "paho-mqtt" > Install.
#
# Before you run it, check the two settings below.
# Then type:   unlock   lock   quit
#
# "unlock" switches the relay on. The Pico switches it off again by itself
# after 3 seconds, and refuses to unlock while it is in SAFE mode.

import json
import os
import ssl
import sys
import time

try:
    import paho.mqtt.client as mqtt
except ImportError:
    print("paho-mqtt is missing. In Thonny: Tools > Manage packages > paho-mqtt > Install.")
    raise SystemExit(1)

PI_ADDRESS = "192.168.3.2"               # the address that is inside the server certificate
CERT_FOLDER = "~/Desktop/rpi stuff/pki"  # where ca.crt, operator.crt and operator.key are

folder = os.path.expanduser(CERT_FOLDER)
files = {name: os.path.join(folder, name) for name in ("ca.crt", "operator.crt", "operator.key")}
for name, path in files.items():
    if not os.path.isfile(path):
        print("Cannot find", path)
        print("Set CERT_FOLDER at the top of this file to the folder with the certificates.")
        raise SystemExit(1)


def stamp():
    return time.strftime("%H:%M:%S")


def on_connect(client, userdata, flags, reason_code, properties=None):
    if getattr(reason_code, "is_failure", reason_code != 0):
        print(stamp(), "The broker refused the connection:", reason_code)
        return
    client.subscribe("site/#")
    print(stamp(), "Connected to", PI_ADDRESS, "- watching all topics. Type unlock, lock or quit.")


def on_disconnect(client, userdata, *args):
    print(stamp(), "Disconnected from the broker.")


def on_message(client, userdata, message):
    text = message.payload.decode("utf-8", "replace")
    short = message.topic.replace("site/", "")
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if short == "gateway-01/status" and isinstance(data, dict):
        print(stamp(), "status  door=%s light=%s%% relay=%s state=%s" % (
            "OPEN" if data.get("door") else "shut", data.get("light"),
            "ON" if data.get("relay") else "off", data.get("state")))
    else:
        print(stamp(), short, text)


try:   # paho-mqtt 2.x
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="operator-laptop")
except AttributeError:   # paho-mqtt 1.x
    client = mqtt.Client(client_id="operator-laptop")
client.tls_set(ca_certs=files["ca.crt"], certfile=files["operator.crt"],
               keyfile=files["operator.key"], tls_version=ssl.PROTOCOL_TLS_CLIENT)
client.on_connect = on_connect
client.on_disconnect = on_disconnect
client.on_message = on_message

try:
    client.connect(PI_ADDRESS, 8883, keepalive=30)
except ssl.SSLCertVerificationError as e:
    print("The Pi's certificate does not match:", e)
    print("Use the address that was given to make_certs.sh (it is inside the certificate).")
    raise SystemExit(1)
except OSError as e:
    print("Cannot reach %s on port 8883: %s" % (PI_ADDRESS, e))
    print("Is the Pi on? Is the Ethernet cable in and Internet Sharing on? Can you open http://%s/ ?" % PI_ADDRESS)
    raise SystemExit(1)

client.loop_start()
try:
    while True:
        word = input().strip().lower()
        if word in ("quit", "exit", "q"):
            break
        if word == "unlock":
            client.publish("site/gateway-01/cmd", '{"relay":1}', qos=1)
            print(stamp(), "sent: unlock")
        elif word == "lock":
            client.publish("site/gateway-01/cmd", '{"relay":0}', qos=1)
            print(stamp(), "sent: lock")
        elif word:
            print("Type unlock, lock or quit.")
except (KeyboardInterrupt, EOFError):
    pass
client.loop_stop()
client.disconnect()
print("Closed.")
