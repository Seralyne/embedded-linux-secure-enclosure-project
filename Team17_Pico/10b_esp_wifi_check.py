# 10b - ESP8266 Wi-Fi check. Run it AFTER node_config.py is saved on the board.
# It joins the Wi-Fi named in node_config.py and prints the address it got.
# The ESP8266 can only use 2.4 GHz Wi-Fi.
import time

import network

try:
    import node_config as cfg
except ImportError:
    print("node_config.py is missing on the board. Save it there first (build guide, step E6).")
    raise

network.WLAN(network.AP_IF).active(False)     # switch off the board's own access point
wlan = network.WLAN(network.STA_IF)
wlan.active(True)

print("Networks the board can see:")
for net in wlan.scan():
    print("   ", net[0].decode("utf-8", "replace"), "  signal", net[3], "dBm")

if not wlan.isconnected():
    print("Connecting to", cfg.WIFI_SSID, "...")
    wlan.connect(cfg.WIFI_SSID, cfg.WIFI_PASSWORD)
    for i in range(40):                       # up to 20 seconds
        if wlan.isconnected():
            break
        time.sleep_ms(500)

if wlan.isconnected():
    print("CONNECTED. This board's address:", wlan.ifconfig()[0])
    print("The broker address in node_config.py is:", cfg.BROKER, "port", cfg.BROKER_PORT)
else:
    print("NOT connected. Check the Wi-Fi name and password in node_config.py,")
    print("and that the network is 2.4 GHz (iPhone: Maximize Compatibility ON).")
