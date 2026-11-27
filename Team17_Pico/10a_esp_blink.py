# 10a - ESP8266 first test: blink the two small LEDs on the Feather HUZZAH.
# Proves the cable, MicroPython and Thonny work for this board. No wiring.
# Red LED = GPIO0 (next to the USB socket), blue LED = GPIO2 (next to the antenna).
# Both are "active low": value 0 switches the LED ON.
from machine import Pin
import time

red = Pin(0, Pin.OUT, value=1)
blue = Pin(2, Pin.OUT, value=1)

for count in range(5):
    red.value(0)
    blue.value(1)
    time.sleep(0.3)
    red.value(1)
    blue.value(0)
    time.sleep(0.3)
blue.value(1)
print("ESP8266 blink test finished")
