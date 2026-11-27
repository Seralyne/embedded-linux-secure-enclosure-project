# Team 17 — Pico wiring and scripts

**Building for the first time? Follow the complete build guide (Mac, Pico board, ESP8266 board, Pi): https://claude.ai/artifact/4iN3xuDLJ9drm6ryXwquSy** This README is the short reference.

The picture `Team17_Wiring_reference.png` shows every part and every wire on the breadboard.
This file says the same thing as a list, step by step, so you can build a little, test it with the matching script, then add the next part.

**How holes are named.** The Pico sits in columns c and h, USB at the top.

- **Beside the Pico** the board doesn't print row numbers. It prints the pin label (TX, RX, G, 2, 3 … on the left; 5V, Vs, G, 3e, 3V … 16 on the right). So these holes are written **column + printed label in brackets**: `a[2]` = column a, in the row printed **2** (that's GP2). `j[3V]` = column j, row printed **3V**.
- The board prints **G** eight times. Each one is named by where it is: `a[G under RX]`, `a[G 9/10]` (between 9 and 10), `a[G 13/14]`, `j[G 18/17]`, `j[G 28/27]`. **The G between 28 and 27 on the right is AGND** (Pico pin 33), not ordinary ground.
- **Below the Pico** the board prints 21–30. These are plain: `a26` = column a, row 26.
- Careful: `j[26]` (beside the Pico, GP26) and `j26` (free row 26) are different holes.

In each row, holes a–e are joined, and holes f–j are joined. Left and right halves are **not** joined. The + / − rails on the sides are not used.

**Before every change:** unplug the Pico's USB cable and the 12 V adapter.

---

## The scripts

| File | Runs on | What it proves | Wiring needed |
|---|---|---|---|
| `01_onboard_blink.py` | Pico | Cable, MicroPython and Thonny work | none |
| `02_status_leds.py` | Pico | Green, amber, red LEDs | step 02 |
| `03_door_contact.py` | Pico | Door shut / open / wire cut | step 03 |
| `04_ldr_calibrate.py` | Pico | Light sensor + finds your threshold | step 04 |
| `05_buzzer.py` | Pico | Buzzer beeps | step 05 |
| `06_relay.py` | Pico | Relay clicks and the solenoid lock moves | step 06 |
| `07_tamper_test.py` | Pico | Door or light → red LED + buzzer | steps 02–05 |
| `08_main.py` | Pico (saved as `main.py`) | The real controller | steps 02–06 (+ step 08 for the Pi) |
| `09_link_tester.py` | Laptop or Pi | Pretends to be the gateway, tests 08 | none |
| `10_health_node_esp8266.py` | ESP8266 HUZZAH (saved as `main.py`) | Sends its own health to the Pi over Wi-Fi + MQTT | none (USB power only) |
| `10a_esp_blink.py` | ESP8266 | Cable, MicroPython and Thonny work for this board | none |
| `10b_esp_wifi_check.py` | ESP8266 | Joins the Wi-Fi from `node_config.py` and prints the address | none |
| `11_health_node_esp8266_tls.py` | ESP8266 (saved as `main.py`) | Same as 10, over TLS with a client certificate. Use this one once the Pi is hardened | none |
| `12_operator_console.py` | Laptop | Watches all MQTT topics over TLS and sends `unlock` / `lock` | none |

`PROTOCOL.md` describes the messages between the Pico and the Pi.

---

## The parts we actually have

| Part | What it is | Where it goes |
|---|---|---|
| Raspberry Pi Pico (kit) | Controller, MicroPython | MonkMakes Pico breadboard |
| Raspberry Pi 4 + its own power supply | Gateway | Pi header: Pico link + clock (`Team17_Pi_header.png`) |
| ESP8266 Feather HUZZAH (kit) | Wi-Fi health node | Own small breadboard, USB power only |
| LEDs green, yellow, red + 3 × 330 Ω | Status lights | Step 02 |
| Push button, 6 mm, 4 legs (kit) | Door switch: the lid presses it when shut | Step 03 |
| 10 kΩ (×2), 4.7 kΩ | Door pull-up, LDR load (4.7 kΩ spare) | Steps 03, 04 |
| LDR (kit) | Light inside the box | Step 04 |
| Passive buzzer (kit) | Local alarm | Step 05 |
| Relay module HW-482 (FL-3FF-S-Z, 5 V coil) | Switches the lock | Step 06 |
| Solenoid, 12 V (A.T.Shop) | The lock | Step 06, 12 V side |
| Diode 1N4007 | Protects the relay from the solenoid's voltage kick | Across the solenoid |
| Power adapter GA-1201200V (3–12 V, max 1.2 A) + green DC-jack screw terminal | 12 V for the solenoid and the XL4015 | Step 06 |
| XL4015 step-down board, set to 5.0 V | 5 V for the relay, made from the 12 V | Step 06 |
| USB 5 V supply + micro-USB cable | Powers the Pico on its own (the laptop during development) | Pico USB |
| DS3231 clock (ZS-042) | Keeps the Pi's time without network | Pi pins 1, 3, 5, 9 |
| Jumper wires M–M, M–F, F–F; hook-up wire; Ethernet cable | Connections | All steps |

The MC-38 magnetic contact and the lever switch are not needed: the push button does the same job (see step 03).

Still to check: the box itself (it must close and be dark inside), and that the clock has a CR2032 coin cell in its holder.

---

## Wiring, step by step

### Step 02 — Status LEDs

| What | From | To |
|---|---|---|
| Wire (GP16, green LED) | j[16] | j22 |
| Wire (GP17, amber LED) | i[17] | j23 |
| Wire (GP18, red LED) | i[18] | j25 |
| Wire (ground) | a[G 13/14] | a21 |
| Short wire (ground, links row 21 to row 24) | b21 | b24 |
| 330 Ω resistor | d22 | f22 |
| 330 Ω resistor | d23 | f23 |
| 330 Ω resistor | d25 | f25 |
| Green LED | long leg **c22** | short leg c21 |
| Amber LED | long leg **c23** | short leg c24 |
| Red LED | long leg **a25** | short leg a24 |

The three resistors lie across the centre channel. Rows 21 and 24 (left) are now ground.

### Step 03 — Door switch (push button)

| What | From | To |
|---|---|---|
| Wire (GP2) | a[2] | a26 |
| Wire (3.3 V) | j[3V] | j26 |
| 10 kΩ resistor (pull-up) | d26 | f26 |
| Male–female wire (button leg 1) | d21 (ground) | push button |
| Male–female wire (button leg 2) | b26 | push button, the leg **diagonally opposite** leg 1 |

- The button sits on the rim of the box, not on the breadboard, so the lid presses it when it closes. If the lid doesn't reach it, stick a bit of foam or card on the lid.
- Use two **diagonal** legs. A 4-leg button joins its legs in pairs inside; diagonal legs are always on opposite sides of the switch.
- The female ends go over the button's legs. If they feel loose, add a bit of tape or heat-shrink (or solder).
- The button has no + or −.
- Same logic as a magnetic contact: pressed = box shut = LOW; released **or a wire cut** = HIGH = alarm. If an MC-38 or a lever switch turns up later, it goes in the same two holes (lever switch: use only its COM and NO pins).

What the script should print: button pressed → `SHUT`. Released, or one wire pulled out → `OPEN (or wire cut)`. That second case is on purpose: a cut cable must look like an alarm.

### Step 04 — Light sensor (LDR)

| What | From | To |
|---|---|---|
| Wire (GP26) | j[26] | j27 |
| Wire (AGND — analogue ground) | j[G 28/27] | j30 |
| LDR | g26 | g27 |
| 10 kΩ resistor (load) | h27 | h30 |

Needs the 3.3 V wire from step 03 (j[3V] → j26). The LDR has no + or −.
Row 30 **right** is AGND. It is only for the light sensor — don't use it as an ordinary ground.

Run `04_ldr_calibrate.py` with the box closed, then open. It prints a number. Put it in `LIGHT_THRESHOLD_PCT` in `07_tamper_test.py` and `08_main.py`.
If it says the gap is small, swap the 10 kΩ in h27–h30 for the 4.7 kΩ and run it again.

### Step 05 — Buzzer

| What | From | To |
|---|---|---|
| Wire (GP15) | a[15] | a29 |
| Wire (ground) | j[G 18/17] | j29 |
| Buzzer | **+ leg e29** | − leg f29 |

The buzzer sits across the centre channel. The + leg is usually marked on top or is the longer leg.
Its round body covers the middle holes of rows 27–30; that's why nothing else goes there.

### Step 06 — Relay (HW-482), solenoid lock and power

The relay is the blue **HW-482** module (FL-3FF-S-Z 5VDC). It has 3 pins: **S**, **+**, **−**. Check the letters printed next to the pins — the order can differ between batches.
Power comes from **one 12 V adapter**: the 12 V goes straight to the solenoid, and the **XL4015** step-down board turns it into **5 V** for the relay. The Pico does **not** use this power — it keeps its own USB supply.

**First, set up the power — with a multimeter, before anything else is connected:**

1. Adapter **unplugged**: turn the red selector to **12 V**. Only change it while unplugged.
2. Plug in. Measure at the green screw terminal: find the **+** and **−**. Unplug.
3. Connect the green terminal to the XL4015 **IN** (the IN and OUT labels are printed next to its blue screw terminals; OUT1–OUT4 on the green board should carry the same output — measure to be sure). Nothing on the output yet. Plug in and measure the output. Turn the **voltage** trimmer (blue, usually the one nearer the big XL4015 chip; clockwise = higher; many turns) until it reads **5.0 V**. If the reading doesn't move, it's the other trimmer. Unplug. The XL4015 has no protection against + and − swapped on its input — check twice.
4. Measure the solenoid's resistance. Current = 12 ÷ R. **R of 12 Ω or more** is fine (1 A or less; the adapter gives up to 1.2 A). If R is lower, set the adapter to **9 V** instead.

The XL4015 can output far more than 5 V. Never connect the relay before you've measured 5.0 V.

**Control side (5 V):**

| What | From | To |
|---|---|---|
| Wire (ground) | a[G 9/10] | a30 |
| Male–female wire (GP14) | a[14] | relay **S** |
| Male–female wire (ground) | b30 | relay **−** |
| XL4015 **OUT−** | c30 | — |
| XL4015 **OUT+** (5.0 V) | relay **+** directly | — |

- Row 30 left is the meeting point for the grounds: Pico ground (a30, from a[G 9/10]), relay ground (b30), XL4015 output ground (c30). This relay has no optocoupler, so without the shared ground it won't react to the Pico.
- XL4015 OUT+ **never goes on the breadboard**. 5 V on any Pico row can kill the Pico. To reach the relay's **+** pin, use the female end of a jumper.
- The leads with the small white plugs (for OUT1–OUT4) are usually red = +, black = −, but measure once to be sure.
- The HW-482 switches on when S is HIGH, so `RELAY_ACTIVE_LOW = False` (already set in `06_relay.py` and `08_main.py`).

**Lock side (12 V) — on screw terminals, never near the breadboard:**

| What | From | To |
|---|---|---|
| 12 V **+** (green terminal) | relay **COM** | and XL4015 **IN+** |
| 12 V **−** (green terminal) | solenoid wire 2 | and XL4015 **IN−** |
| Relay **NO** | solenoid wire 1 | — |
| Diode 1N4007 | stripe end on solenoid wire 1 (the + side) | other end on solenoid wire 2 |

- Two wires in one screw of the green terminal: twist them together first.
- Use **COM** and **NO** (normally open): no command, or no power to the relay = the solenoid gets no current. The usual order is NC · COM (middle) · NO, but check the labels printed next to the three screws.
- The diode goes "backwards" across the solenoid. When the relay opens, the solenoid gives a voltage kick; the diode soaks it up and protects the relay contacts. Stripe = cathode = + side. **Backwards the wrong way, it shorts the 12 V adapter** — check it before plugging in.
- The XL4015 joins its input − and output −, so the 12 V − is also the Pico's ground now. That's fine. Just take the solenoid's − **straight to the green terminal**, not via the breadboard, so the solenoid current never runs through the Pico's ground wires.
- Small solenoids get hot if powered for long. That's why `08_main.py` switches the relay off by itself after 3 s (`RELAY_MAX_ON_MS`), and `06_relay.py` only pulses it for 1 s.

### Step 08 — Link to the Raspberry Pi (only when `LINK = "UART"`)

| What | From (Pico) | To (Pi header) |
|---|---|---|
| Male–female wire, Pico TX | a[TX] (GP0) | **pin 10** (RXD) |
| Male–female wire, Pico RX | a[RX] (GP1) | **pin 8** (TXD) |
| Male–female wire, ground | a[G under RX] | **pin 6** (GND) |

TX goes to RX and RX to TX — they cross. Both boards use 3.3 V here, so no level shifter is needed.
The Pico keeps its own USB power. The Pi has its own supply. Only these three wires join them.

### Not on the breadboard — the clock module (DS3231) on the Pi

Picture: `Team17_Pi_header.png` (shows these 4 wires and the 3 Pico wires on the Pi's header, and where pin 1 is).

| DS3231 | Pi header |
|---|---|
| VCC | pin 1 (3.3 V) |
| SDA | pin 3 |
| SCL | pin 5 |
| GND | pin 9 |

Both ends are pins, so these need female–female wires.

### The ESP8266 Feather HUZZAH — no wiring

It sits on its own small breadboard and only needs its USB cable for power. It has **no wire to the Pico or the Pi**. That is on purpose: it is the separate, non-critical Wi-Fi zone, so if someone takes it over they can't reach the controller.

1. Thonny: bottom-right corner → *Configure interpreter* → *MicroPython (ESP8266)* → *Install or update MicroPython*. Pick the HUZZAH's port.
2. Copy `node_config_example.py` to `node_config.py`, fill in the Wi-Fi name, password and the Pi's **IP address** (the ESP8266 can't look up `gateway-01.local`). Save it on the board. Never commit it to git.
3. Open `10_health_node_esp8266.py`, *Save as → MicroPython device* → `main.py`.
4. On the Pi (mosquitto running, Phase 8): `mosquitto_sub -t 'site/node-01/health' -v` → one line every 10 s.
   After the Pi is hardened (Phase 9) plain MQTT from the network is closed. Use `11_health_node_esp8266_tls.py` instead (same steps, plus the two `.der` files on the board and `BROKER_PORT = 8883`), and watch from the laptop: `mosquitto_sub -h <Pi address> -p 8883 --cafile ca.crt --cert operator.crt --key operator.key -t 'site/node-01/health' -v`. Script 11 has not been tried on the real board yet.

The blue LED near the antenna blinks once per message. If the Wi-Fi or the broker goes away, it retries every 5 s and counts the reconnect. If it dies, the broker sends `{"online":false}` for it (MQTT "last will").
It also switches off the Wi-Fi access point that MicroPython opens by itself on the ESP8266.
If Thonny says `no module named 'umqtt'`: *Tools → Manage packages* → install `micropython-umqtt.simple` onto the board.

### What we learned on the real hardware (25 Nov 2026)

- **ESP8266 install:** after installing MicroPython from Thonny the board restarted in a loop (blue LED blinking without stopping). Fix: install again with flash mode **dout** (build guide, step E2).
- **ESP8266 TLS:** the TLS handshake takes about 25 s with the CPU at 160 MHz (50 s at 80 MHz). Script 11 sets 160 MHz.
- **ESP8266 reports use QoS 1:** with QoS 0 the node never noticed that the broker had restarted and kept "sending" into nothing. With QoS 1 it notices within one report and reconnects (tested).
- **"Solenoid":** our 12 V part is a small solenoid air valve, used as a stand-in for the lock. Same wiring, same diode.
- **ESP8266 power:** give it its own USB charger. Do not take it from the XL4015.

### Wire count

About 12 male–male wires on the board, 7 male–female wires (2 to the button, 2 to the relay, 3 to the Pi) and 4 female–female wires (clock to Pi). Plus a little hook-up wire for the 12 V side.

---

## Using Thonny

**First time:** hold the BOOTSEL button on the Pico, plug in USB, let go. In Thonny: click the bottom-right corner → *Configure interpreter* → *MicroPython (Raspberry Pi Pico)* → *Install or update MicroPython*.

**Scripts 01–07:** open the file, press **Run** (F5). It runs straight from the laptop; nothing is saved on the Pico. Press **Stop** to end 03 and 07 (they run until stopped).

**Script 08 (the controller):**
1. Set the values at the top: `LINK`, `LIGHT_THRESHOLD_PCT` (and `RELAY_MAX_ON_MS` if 3 s is too short or too long for the lock).
2. *File → Save as → Raspberry Pi Pico* → name it **`main.py`**. Now it starts by itself whenever the Pico gets power.
3. To try it with the laptop (`LINK = "USB"`): unplug and replug the Pico, **close Thonny** (it holds the port), then on the laptop:
   ```
   pip install pyserial
   python3 09_link_tester.py              (finds the Pico's USB port by itself)
   python 09_link_tester.py COM4          (Windows — your port number)
   python3 09_link_tester.py /dev/ttyACM0 (Linux)
   ```
4. With the Pi (`LINK = "UART"`): wire step 08, then on the Pi: `python3 09_link_tester.py /dev/serial0`
   The gateway service on the Pi uses the same port, so stop it first: `sudo systemctl stop gateway`, run the tester, then `sudo systemctl start gateway`. Two programs must never read `/dev/serial0` at the same time. (Simpler: leave the gateway running and open the status page `http://<Pi address>/` — it should show "All normal".)

**What to try with 09:** type `help`. Then `on` (the lock opens, and closes by itself after 3 s), `off`, `bad`, `value`, `unknown`, `long`, `junk`, `netdown`, `netup`, `stop` (wait 5 s — red LED, buzzer, relay off), `on` (refused while SAFE), `start`.
These are tests T1, T4, T5 and T6 from the proposal, and T10 (missing messages) is counted at the bottom when you `quit`.

**Watchdog:** keep `USE_WATCHDOG = False` while developing. When it is `True`, the watchdog starts 10 s after the Pico powers up (`WATCHDOG_START_MS`), and from then on the Pico restarts itself 2 s after the program stops — Thonny's Stop button included. To get control back: unplug the Pico, plug it in, and click Stop within 10 s. Our deployed Pico (25 Nov 2026) runs `08_main.py` with `LINK = "UART"` and `USE_WATCHDOG = True`; tested: stopping the program over USB made the Pico restart on its own and send `BOOT,0,CAUSE=WDT`.

**The Pi side, once:** the serial port must be free for our program.
- `sudo raspi-config` → *Interface Options* → *Serial Port* → login shell over serial: **No**; serial port hardware: **Yes**
- add `dtoverlay=disable-bt` to `/boot/firmware/config.txt`, run `sudo systemctl disable hciuart`, then reboot — this puts `/dev/serial0` on the good UART (pins 8/10)
- your user needs to be in the `dialout` group to open it: `sudo usermod -aG dialout $USER`, then log out and in

---

## If something doesn't work

| Problem | Check |
|---|---|
| LED stays dark | Turned round? Long leg on the resistor side. Is its short leg in a ground row (21 or 24)? |
| Door always says OPEN | The 10 kΩ must be d26–f26 and the 3.3 V wire j[3V]–j26. Button wires in d21 and b26, on **diagonal** legs? Is the lid really pressing the button? |
| Door always says SHUT, even when released | The two wires are on legs that are joined inside the button. Move one to the diagonal leg. |
| Light reading stuck near 0 or 100 | LDR in g26–g27? 10 kΩ in h27–h30? AGND wire j[G 28/27]–j30? GP26 wire from j[26] (beside the Pico), not j26? |
| Buzzer silent | + leg in e29? A passive buzzer only sounds with PWM — the script does this. |
| Relay doesn't click | 5.0 V from the XL4015 on the relay's + pin (measure it)? Shared ground in row 30 left? S wire from a[14]? |
| Relay clicks but the lock doesn't move | Adapter selector on 12 V? Wired to COM and NO (not NC)? Diode the right way round (stripe on the + side)? |
| Relay clicks on and off by itself, or the Pico resets when the lock moves | Solenoid drawing more than the adapter's 1.2 A: try 9 V. Solenoid − going via the breadboard instead of straight to the green terminal? |
| 09 says it cannot open the port | Thonny still open? Wrong port name? On the Pi: `dialout` group, serial console off? |
| 09 shows nothing over UART | TX/RX crossed (a[TX] → Pi pin 10, a[RX] → pin 8)? `LINK = "UART"` saved in main.py? Ground wire a[G under RX] → pin 6? |
| Pico shows ALARM straight away | That's correct if the button isn't pressed or not connected — an open circuit means "door open". |
