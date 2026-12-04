# Hardened remote-access gateway for unattended field equipment

**Team 17 · Embedded Linux (RM-EMLI) · University of Southern Denmark · Fall 2026**<br>
Mia Helmin Kongstad Welling · Mohammed Mansoor Ahmed · Panagiotis Nikolaidis

A field box that can be monitored and unlocked remotely, where the controller inside the box has **no network at all**. A Raspberry Pi 4 is the only device on the network. It is hardened with standard Linux tools and talks to the controller over one checked serial cable.

▶ **Demo video (6 min, real hardware):** https://www.youtube.com/watch?v=PcyKIfd488Q

<p align="center">
  <img src="docs/images/status_page_normal.png" width="48%" alt="Status page, normal state">
  <img src="docs/images/status_page_alarm.png" width="48%" alt="Status page during a tamper alarm">
</p>

---

## The idea

Small devices on a network are easy targets. They rarely get updates and often keep default passwords. The Mirai botnet took over about 600,000 of them in 2016. We follow the *zones and conduits* idea from IEC 62443 and NIST SP 800-82:

```
FIELD BOX (no network)            GATEWAY (only on network)             OPERATOR
+---------------------+           +--------------------------+          +-----------------+
| Raspberry Pi Pico   |<--------->| Raspberry Pi 4           |<-------->| Operator laptop |
| door switch, LDR,   |  serial   | gateway.py (systemd)     | MQTT/TLS | (client cert)   |
| LEDs, buzzer, relay |  3 wires  | Mosquitto, nftables, SSH |<-------->| ESP8266 node    |
| + 12 V lock (valve) |  9600 8N1 | audit log, status page   |  Wi-Fi   | (client cert)   |
+---------------------+           +--------------------------+          +-----------------+
```

- The **Pico** reads the door switch and the light sensor and drives the LEDs, the buzzer and the relay.
- The **Pi** checks every serial message, sends a heartbeat every second, publishes to MQTT, writes an append-only audit log and serves a read-only status page.
- The **operator** can unlock only over MQTT with TLS and their own client certificate. The status page has no unlock button.
- If the cable is cut or the gateway stops, the Pico goes to **SAFE** after 5 s: relay off, red LED and buzzer on, unlock refused.

## Hardware

| Part | Model | Role |
|---|---|---|
| Gateway | Raspberry Pi 4, Debian 13 (Raspberry Pi OS) | Linux gateway, MQTT broker, status page |
| Real-time clock | DS3231 on I²C | Correct time at boot without network |
| Controller | Raspberry Pi Pico (RP2040) on a MonkMakes Breadboard, MicroPython | Sensors, LEDs, buzzer, relay |
| Door sensor | Push button on the box rim, pressed by the lid | Lid open / closed |
| Light sensor | LDR in a voltage divider on an ADC pin | Light inside the dark box |
| Indicators | Green, amber, red LEDs, piezo buzzer | OK / network down / alarm or SAFE |
| Actuator | HW-482 5 V relay + 12 V solenoid valve (1N4007 diode) | Stand-in for a 12 V solenoid lock |
| Power | 12 V adapter, XL4015 buck converter set to 5 V | 12 V for the valve, 5 V for the relay |
| Health node | Adafruit Feather HUZZAH ESP8266, MicroPython 1.29.0 | Reports Wi-Fi and broker health over TLS |
| Enclosure | Kradex Z74, IP65, 176 × 126 × 57 mm | Holds the Pico board, relay, valve, converter |

Serial wiring: Pico TX (GP0) → Pi pin 10, Pico RX (GP1) → Pi pin 8, GND → Pi pin 6. The Pico gets power from the Pi's USB port; no data goes over USB.
Full wiring: [`Team17_Pico/README.md`](Team17_Pico/README.md) and [`Team17_Pico/Team17_Wiring_reference.pdf`](Team17_Pico/Team17_Wiring_reference.pdf).

## Repository layout

| Path | What is in it |
|---|---|
| `gateway/gateway.py` | The gateway service: serial link, heartbeat, checks, MQTT, audit log, live state files |
| `gateway/gateway_sysinfo.py` | System data for the status page (CPU, memory, temperature, security checks) |
| `gateway/www/` | Read-only status page (`index.html`, `dashboard.css`, `dashboard.js`) |
| `gateway/shell_scripts/` | Health check, log rotation and log setup scripts used by the timers |
| `gateway/setup_pi.sh` | Installs the gateway, timers, logging and status page |
| `gateway/setup_security.sh` | Hardening: sysctl, Mosquitto TLS, nftables, SSH, sandbox |
| `config/gateway/` | systemd units and timers, journald, tmpfiles and logrotate settings |
| `config/mosquitto/` | Broker configuration and access lists (TLS and local listener) |
| `config/nftables/nftables.conf` | Firewall (default drop) |
| `config/ssh/10-gateway-hardening.conf` | SSH hardening |
| `config/sysctl/60-gateway-hardening.conf` | Kernel network settings |
| `config/lighttpd/50-gateway.conf` | Web server settings for the status page |
| `tools/make_certs.sh` | Creates our own CA and the server, operator and ESP8266 certificates |
| `tools/pico_sim.py`, `tools/test_with_sim.sh` | Simulated Pico and the 38-check end-to-end test |
| `tools/test_security.py` | 19-check security test, run from the laptop |
| `Team17_Pico/01_…07_*.py` | Step-by-step hardware test scripts (LEDs, door, LDR, buzzer, relay, tamper) |
| `Team17_Pico/08_main.py` | Pico firmware (saved on the Pico as `main.py`) |
| `Team17_Pico/09_link_tester.py` | Serial link tester |
| `Team17_Pico/10*_…`, `11_health_node_esp8266_tls.py` | ESP8266 health node (plain test versions and the final TLS version) |
| `Team17_Pico/12_operator_console.py` | Operator console on the laptop (MQTT over TLS) |
| `Team17_Pico/node_config_example.py` | Template for the ESP8266 Wi-Fi and broker settings |
| `Team17_Pico/PROTOCOL.md`, `docs/protocol.md` | Serial protocol |
| `docs/security_and_tests.md` | Security design and all test records |
| `docs/linux_progress.md` | Linux work log, phase by phase |

## Serial protocol

Every message is one line: `$TYPE,counter,data*CS`. `CS` is the XOR of all characters between `$` and `*`, as two hex digits. The counter goes up by one per message, so lost messages show up as gaps.

| Message | Direction | Content | Rate |
|---|---|---|---|
| `HB` | Pi → Pico | Heartbeat, `NET=OK` or `NET=DOWN` | every 1 s |
| `CMD` | Pi → Pico | `RELAY=1` or `RELAY=0` | on operator command |
| `STAT` | Pico → Pi | Door, light %, relay, state | every 1 s |
| `ALRM` | Pico → Pi | `DOOR`, `LIGHT`, `LINK` or `CLEAR` | on change |
| `ACK` | Pico → Pi | `OK` or `REJECT` with a reason | after each command |
| `BOOT` | Pico → Pi | Restart cause: `POWER`, `WDT` or `OTHER` | at start |

Example: `$STAT,2357,DOOR=0,LIGHT=001,RELAY=0,STATE=OK*54`
Pico states: `START`, `OK`, `NETDOWN`, `ALARM`, `SAFE`. The relay always turns itself off after 3 s.

## Security, in layers

- **Firewall (nftables):** default drop. Only SSH (22), the status page (80) and MQTT over TLS (8883) are allowed, from private networks only. SSH is rate-limited. Dropped packets are logged.
- **SSH:** keys only, no root login, one allowed user, `MaxAuthTries 3`.
- **MQTT (Mosquitto):** port 8883 needs TLS 1.2+ and a client certificate from our own CA. Port 1883 listens on `127.0.0.1` only. Access lists per user: the node can only write its health topic, and only the operator can send commands.
- **Gateway service:** runs as its own user, with no capabilities and a read-only file system. It has a systemd watchdog (`WatchdogSec=15`). `systemd-analyze security` exposure score: **1.3**.
- **Audit log:** `/var/log/gateway/audit.log` is append-only (`chattr +a`), even for root. Nightly archives are made immutable (`chattr +i`).
- **Status page:** read-only, GET and HEAD only, strict Content-Security-Policy, data kept in RAM.

## Build it

On the **operator laptop** (the CA key never leaves the laptop):
```sh
./tools/make_certs.sh ~/team17-pki 192.168.3.2
```
Copy `ca.crt`, `server.crt` and `server.key` to the Pi, for example into `~/certs-in`.

On the **Raspberry Pi**, from the repository folder:
```sh
sudo ./gateway/setup_pi.sh
sudo ./gateway/setup_security.sh ~/certs-in
sudo ./tools/test_with_sim.sh          # expect: 38 passed
```

On the **Pico**: copy `Team17_Pico/08_main.py` to the Pico as `main.py` (for example with Thonny).
On the **ESP8266**: copy `Team17_Pico/11_health_node_esp8266_tls.py` as `main.py`, together with its DER certificate files. Copy `Team17_Pico/node_config_example.py` to `node_config.py` and fill in your own Wi-Fi and broker settings (the real file is never committed).

## Use it

- Status page: `http://192.168.3.2`
- Operator console on the laptop (needs Python 3 and `paho-mqtt`):
  ```sh
  python3 Team17_Pico/12_operator_console.py     # then type: unlock / lock / quit
  ```
- Live audit log on the Pi:
  ```sh
  tail -f /var/log/gateway/audit.log
  ```
- Useful checks on the Pi:
  ```sh
  systemctl status gateway
  sudo nft list ruleset
  sudo journalctl -k | grep "fw "
  systemd-analyze security gateway
  ```

## Results

| Test | Result |
|---|---|
| End-to-end checks with a simulated Pico | **38 / 38** passed |
| Security checks from the laptop | **19 / 19** passed |
| Hardware tests on the bench and in the closed box | all passed |
| Door and light alarms reach the status page | < 1 s |
| Cut serial wire seen by the Pi / Pico enters SAFE | ≈ 3 s / 5 s |
| Remote unlock over TLS | relay on, off by itself after 3 s |
| Light inside the closed box | 1 % (open: 80–100 %, alarm at 36 %) |
| Lost serial messages in normal running | 0 |

## Limitations and next steps

- A 12 V valve stands in for the lock. Next: a real 12 V solenoid lock.
- The checksum finds errors, not attacks. Next: an HMAC on every serial message.
- Serial on jumper wires reaches only 1–2 m. Next: RS-485 for hundreds of metres.
- The team shared one operator certificate. Next: personal certificates and revocation.
- The light alarm has no hysteresis, and the cable holes are not sealed.

## Not in this repository

Private keys (`*.key`, `ca.key`), ESP8266 key files (`*.der`), Wi-Fi settings (`node_config.py`) and any passwords are kept out on purpose. Create your own with `tools/make_certs.sh`.

## References

1. M. Antonakakis et al., "Understanding the Mirai botnet," USENIX Security 2017.
2. NIST SP 800-82 Rev. 3, *Guide to Operational Technology (OT) Security*, 2023.
3. ISA/IEC 62443 series, *Security for Industrial Automation and Control Systems*.
4. OASIS, *MQTT Version 3.1.1*, 2014.
