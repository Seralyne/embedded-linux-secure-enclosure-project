# Gateway version 2.0: security, status page and test results

Date: 16 November 2026. Device: `gateway-01` (Raspberry Pi 4, Debian 13).

This note covers what was added on top of the Linux work described in
[`linux_progress.md`](linux_progress.md): the Phase 9 hardening, the new
status page, the gateway changes they needed, and every test that was run.
Protocol additions are at the end of [`protocol.md`](protocol.md).

## 1. What changed, in short

| Area | Before | Now |
|---|---|---|
| Gateway process | ran as root | own user `gateway`, sandboxed by systemd (exposure score 1.3 "OK") |
| Heartbeat | stopped when the broker was down; always said `NET=OK` | keeps going without the broker; says `NET=DOWN` when the broker or the uplink is gone |
| Timing | wall clock (`time.time()`) | monotonic clock, so a clock jump at boot cannot pause the heartbeat |
| Hang | not noticed | systemd watchdog restarts the gateway after 15 s without a sign of life |
| Pico `ACK`, `BOOT` | ignored | logged; unanswered commands are logged as `CMD_TIMEOUT` |
| Lost Pico | not noticed | `LINK_LOST` after 3 s, alarm on MQTT, shown on the page |
| Audit log volume | one line per second (about 86 000 a day) | changes at once, routine lines once a minute |
| Audit log rotation | new file stayed empty until the gateway restarted; only one old file kept | gateway follows the new file by itself; 14 compressed, immutable archives |
| Status page | page rebuilt by a timer every 5 s, last 50 log lines | live dashboard, data kept in RAM (`/run/gateway`), nothing written to the SD card |
| MQTT | plain, anyone on the Pi could publish | TLS + client certificates on 8883, password on localhost, access list per client |
| Firewall | none | nftables, default drop |
| SSH | keys only, but root login by key allowed | keys only, no root, only user `azem`, rate limits |

## 2. How it is installed

Everything is in the repository and can be run again at any time.

```sh
# on the Pi, from the repository folder
sudo ./gateway/setup_pi.sh                    # gateway, timers, audit log, status page
sudo ./gateway/setup_security.sh ~/certs-in   # Phase 9 (needs ca.crt, server.crt, server.key)
```

The certificates are made on the operator's laptop, never on the Pi:

```sh
./tools/make_certs.sh ~/team17-pki 192.168.3.2    # the Pi's address goes into the server certificate
scp ~/team17-pki/{ca.crt,server.crt,server.key} azem@192.168.3.2:certs-in/
```

`ca.key` stays on the laptop. `setup_security.sh` refuses to run if it finds
`ca.key` in the folder it is given.

If the Pi gets a different address, delete `server.crt` in the certificate
folder, run `make_certs.sh` again with the new address, and run
`setup_security.sh` again. (Clients that connect by the name
`gateway-01.local` do not need this.)

## 3. Security design (Phase 9)

### SSH (`config/ssh/10-gateway-hardening.conf`)

- Keys only: password and keyboard-interactive logins are off.
- `PermitRootLogin no`, root's password is locked, `AllowUsers azem`.
- `MaxAuthTries 3`, `LoginGraceTime 30`, dead connections dropped after 10 minutes.
- X11, agent forwarding and tunnels off. Local port forwarding stays on, so
  the status page can be viewed through SSH:
  `ssh -L 8080:localhost:80 azem@gateway-01`.
- `LogLevel VERBOSE`: the journal records which key was used for each login.

The settings are checked with `sshd -t` before they are loaded.

### Firewall (`config/nftables/nftables.conf`)

Incoming traffic is dropped unless a rule allows it.

| Port | What | From |
|---|---|---|
| 22 | SSH | private networks only, at most 15 new connections a minute per address |
| 80 | status page (read-only) | private networks only |
| 8883 | MQTT over TLS | private networks only |
| 1883 | plain MQTT | nobody (the broker listens on 127.0.0.1 only) |

Ping, DHCP and mDNS (`gateway-01.local`) are allowed. Dropped packets are
noted in the journal with the prefix `fw drop:`. The Pi does not forward
packets.

### MQTT (`config/mosquitto/`)

- `8883`: TLS 1.2 or newer. Every client must show a certificate signed by
  our own CA. The name in the certificate becomes the MQTT user name.
- `127.0.0.1:1883`: only for the gateway program, with a random password
  kept in `/etc/gateway/mqtt.env` (readable by root only).
- Access lists: see the table in `protocol.md`. The node can write its own
  health and nothing else. The operator can read everything and write only
  commands. Only the gateway can publish status and alarms.
- Messages larger than 1 kB are refused.

All keys are RSA 2048 because the TLS library on the ESP8266 (axTLS) cannot
use elliptic-curve certificates. The broker was tested with exactly the
kind of handshake the ESP8266 uses (TLS 1.2, RSA key exchange, client
certificate).

### Gateway service (`config/gateway/gateway.service`)

Runs as user `gateway` (member of `dialout` for the serial port). It has no
capabilities, a read-only file system except the audit log, no devices
except serial ports, and may open network connections to `localhost` only.
`systemd-analyze security gateway` gives an exposure score of 1.3 (OK).

### Audit log

- `/var/log/gateway/audit.log` is append-only (`chattr +a`): lines can be
  added, but nothing can be changed or removed, not even by root, without
  first taking the attribute off.
- Rotated every night to `audit-YYYYmmdd-HHMMSS.log.gz`. Archives are
  immutable (`chattr +i`). Fourteen are kept.
- Important lines (alarms, commands, link changes) are synced to the SD
  card at once, so a power cut does not lose them.
- Anything that comes from the serial link or MQTT is reduced to printable
  characters before it is written, so nothing can fake a log line.

### Status page

- Read-only. There is no button that moves the lock. Commands are possible
  only through MQTT with the operator certificate.
- Only `GET` and `HEAD` are answered. Only `state.json` and `system.json`
  can be read from `/run/gateway`.
- A strict Content-Security-Policy: scripts and styles only from the Pi
  itself. The page loads nothing from the internet, so it works offline.
- All values from the Pico are put on the page as plain text, never as HTML.
- The page uses the Pi's own clock (HTTP `Date` header) to decide whether
  the data is fresh. If the gateway stops, the page says so within 5 seconds.

Screenshots: [`images/status_page_normal.png`](images/status_page_normal.png),
[`images/status_page_alarm.png`](images/status_page_alarm.png),
[`images/status_page_phone_dark.png`](images/status_page_phone_dark.png).

## 4. Test results (16 November 2026)

No Pico was wired to the Pi yet. Everything that needs a Pico was tested
with `tools/pico_sim.py`, a small program that speaks the Pico's protocol
on a pretend serial port. The real serial test (Phase 7) is still to do.

### 4.1 End-to-end with the pretend Pico (`tools/test_with_sim.sh`)

Run twice: before Phase 9 (plain MQTT) and after it (TLS, certificates).
Result both times: **38 passed, 0 failed.**

| Step | What was checked |
|---|---|
| 1 | Link comes up; status is logged, written to the state file and published on MQTT |
| 2 | Door alarm, light alarm and "clear" reach the log, MQTT and the state file |
| 3 | `{"relay":1}` is accepted, the Pico answers `ACK OK`, the relay goes on and switches itself off after 3 s; six kinds of bad command are refused; only the one valid command reaches the Pico |
| 4 | A line with a wrong checksum and a line that is too long are refused; three lost messages are noticed (`SEQ_GAP`) |
| 5 | Pico silent for 6 s: `LINK_LOST` after 3 s, alarm on MQTT, `LINK_UP` when it returns |
| 6 | Broker stopped: the gateway keeps running and sends `NET=DOWN`, the Pico shows NETDOWN; back to `NET=OK` when the broker returns; a stored (retained) command is refused |
| 7 | Node health: online and offline are logged and shown |
| 8 | Gateway killed: restarted by systemd. Gateway frozen: restarted by the watchdog; meanwhile the Pico went to SAFE and came back |
| 9 | Pico restart with cause `WDT` is logged and published |

### 4.2 Security, from the laptop (`tools/test_security.py`)

Result: **19 passed, 0 failed.**

- Ports 22, 80 and 8883 answer; 1883 and other ports do not.
- Operator certificate: accepted, and the server's certificate checks out.
- No client certificate: refused. Certificate from another CA, even with
  the name "operator": refused. A client that trusts another CA does not
  accept our server.
- ESP8266-style handshake (TLS 1.2, RSA key exchange, node certificate): works.
- Unencrypted MQTT on 8883: refused.
- Access list: the node can publish its health; it cannot send commands,
  cannot fake status, and cannot read any topic. The operator cannot fake
  status, alarms or node health. The operator can send a command.

### 4.3 More checks by hand

| Test | Result |
|---|---|
| SSH with a password | refused (`Permission denied (publickey)`) |
| SSH as root with the valid key | refused (`not listed in AllowUsers`) |
| SSH as `azem` with an unknown key | refused, the key's fingerprint is in the journal |
| 30 fast SSH connections | 14 got through, 16 dropped by the firewall and logged (`fw ssh-flood`) |
| Probe of ports 1883, 9999, 23 | dropped and logged (`fw drop`) |
| Local MQTT without a password | refused (`not authorised`) |
| Local MQTT as user `gateway`, publishing a command | not delivered (access list) |
| Audit log: overwrite, delete, cut, truncate as root | all refused (`Operation not permitted`) |
| Audit log: same as user `gateway` | all refused |
| Log rotation | archive made, compressed, immutable; the gateway went on writing to the new file with no restart |
| Deleting or changing an archive as root | refused |
| Status page: `POST`, `PUT`, `DELETE` | refused (411 / 403) |
| Status page: other files under `/data/`, path tricks | refused (403 / 404) |
| Status page in Chrome with the real security headers | renders with no console errors (light, dark, phone width) |
| Reboot | all five services active, firewall loaded, gateway running as `gateway`, heartbeat about 19 s after the kernel starts |
| Clock without network time | network time switched off, reboot: the clock was set from the DS3231 (`rtc-ds1307 ... setting system clock`), difference to the laptop's clock 0 s |
| Journal after reboot | earlier boots still there (persistent journald) |

### 4.4 Tests on Mia's first version, before any change

Service restart after `kill -9` (3 s), append-only attribute, command
validation (valid accepted, four bad ones refused), status page served,
broker not reachable from the network: all passed.

## 5. Things found on the way

- **Unclean power-off leaves holes in the log.** The old audit log had
  blocks of zero bytes from hard power cuts. Important lines are now
  synced at once. Still: shut the Pi down with `sudo poweroff` before
  pulling the plug.
- **sshd has its own penalty box.** After the flood test, sshd refused all
  new connections from that address for about a minute
  (`PerSourcePenalties`, a default in current OpenSSH). Useful, but if
  several people share one address (NAT), one of them can lock out the others
  for a short time.
- **The Pico's `ALRM,LINK` cannot reach the Pi.** It is sent when the
  heartbeat stops, which is exactly when nobody is listening. The gateway
  therefore has its own `LINK_LOST`, and the Pico's SAFE state is seen in the
  first status after the link returns.
- **The health check now fails while no Pico is connected** ("no data from
  the Pico"). That is correct and will turn green in Phase 7.

## 6. Hardware integration (25 November 2026)

The real Pico board, the ESP8266 and the Pi were joined for the first time.

**Set-up**

- Pico: `08_main.py` stored as `main.py`, with `LINK = "UART"`,
  `LIGHT_THRESHOLD_PCT = 36` (measured) and `USE_WATCHDOG = True`. Wires:
  GP0 to Pi pin 10, GP1 to Pi pin 8, ground to pin 6.
- Pi: joins the phone hotspot `team17spot` on wlan0 (NetworkManager profile
  `team17-hotspot`, autoconnect). Ethernet to the laptop stays as before.
- ESP8266: MicroPython 1.29.0 (flash mode dout), `11_health_node_esp8266_tls.py`
  as `main.py`, client certificate `node-01`, broker = the Pi's hotspot address,
  port 8883.
- Actuator: the 12 V part we received is a small solenoid air valve. It is
  wired and driven exactly like the planned lock (relay COM/NO, 1N4007 across
  the coil) and stands in for it.

**Results**

| Test | What the audit log / status page showed | Result |
| --- | --- | --- |
| Serial link | `LINK_UP`, 0 lost and 0 rejected messages in normal running | pass |
| Door opened / closed | `ALRM DOOR` → `STATE=ALARM`, `ALRM CLEAR` → `STATE=OK` | pass |
| Light in the box | `ALRM LIGHT` at 83–87 % (covered: 2 %) | pass |
| Pico TX wire pulled | `LINK_LOST` after about 3 s, `LINK_UP` when put back | pass |
| Pico RX wire pulled (no heartbeat) | Pico sent `ALRM LINK`, `STATE=SAFE`, relay off | pass |
| Unlock from the laptop over TLS | `CMD_ACCEPTED`, `ACK OK`, relay on, off by itself after 3 s | pass |
| Pico watchdog | program stopped over USB: Pico restarted alone, `BOOT,0,CAUSE=WDT` | pass |
| ESP8266 health node | online, report every 10 s, TLS handshake about 25 s | pass |
| Broker restart | node noticed it within one report and reconnected | pass |
| Pretend-Pico suite after the changes below | 38 passed, 0 failed | pass |

**Fixes made during the test**

- `gateway.py`: when the Pico restarts, its TX pin can put one junk byte in
  front of the first message (`?$BOOT,...`), so the BOOT message was rejected.
  The gateway now starts each message at the `$`; the checksum still guards
  the content.
- `11_health_node_esp8266_tls.py`: reports use QoS 1. With QoS 0 the node
  never noticed a broker restart and kept "sending" into a dead connection.
  Every network wait also has a 60 s limit, and the CPU runs at 160 MHz.
- `08_main.py`: the watchdog starts 10 s after power-up, so the Pico can still
  be reached from Thonny in that window.
- Status page: the alarm line on the light chart moved from 40 % to 36 %.

## 7. Still to do

1. Measure the XL4015 output (should be 5.0 V) with a multimeter.
2. Put the boards in the enclosure: black card inside the transparent lid,
   push button on the rim so the closed lid presses it.
3. Power the ESP8266 from its own USB charger for the demo.
4. Change the password of user `azem` so it is no longer the same as the
   passphrase of the SSH key. Give every team member their own SSH key.
5. If `LIGHT_THRESHOLD_PCT` on the Pico changes, change `LIGHT_THRESHOLD` in
   `gateway/www/dashboard.js` too.

## 8. Useful commands

```sh
sudo tail -f /var/log/gateway/audit.log        # live audit log
systemctl status gateway                        # is the gateway running?
sudo journalctl -u mosquitto -n 30              # who connected to the broker
sudo journalctl -k | grep "fw "                 # what the firewall dropped
sudo nft list ruleset                           # the firewall rules
sudo ./tools/test_with_sim.sh                   # full test with the pretend Pico
```
