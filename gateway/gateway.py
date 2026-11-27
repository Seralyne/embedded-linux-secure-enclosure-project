#!/usr/bin/env python3
"""Team 17 gateway.

One process that owns both the Pico serial link and the MQTT client.

  Pico  --serial-->  gateway  --MQTT-->  operator
  Pico  <--serial--  gateway  <--MQTT--  operator

What it does:
  * sends a checksummed heartbeat to the Pico every second (NET=OK or NET=DOWN)
  * checks every line from the Pico (checksum, length, format)
  * publishes Pico status and alarms as JSON on MQTT
  * accepts only {"relay":0} or {"relay":1} on the command topic
  * writes every important event to the audit log
  * writes a small JSON file with the live state for the local status page

Settings come from the environment (see /etc/default/gateway).
"""

import collections
import json
import logging
import logging.handlers
import os
import signal
import socket
import sys
import threading
import time

import paho.mqtt.client as mqtt
import serial

VERSION = '2.0'

# ---------------------------------------------------------------- settings
SERIAL_PORT = os.environ.get('GATEWAY_SERIAL_PORT', '/dev/pts/3')
BAUDRATE = 9600
MQTT_HOST = os.environ.get('GATEWAY_MQTT_HOST', 'localhost')
MQTT_PORT = int(os.environ.get('GATEWAY_MQTT_PORT', '1883'))
MQTT_USER = os.environ.get('GATEWAY_MQTT_USER', '')
MQTT_PASSWORD = os.environ.get('GATEWAY_MQTT_PASSWORD', '')
AUDIT_LOG = os.environ.get('GATEWAY_AUDIT_LOG', '')        # empty = stdout
STATE_FILE = os.environ.get('GATEWAY_STATE_FILE', '')      # empty = off
# NET=OK needs a default route (an uplink) as well as the MQTT broker.
REQUIRE_UPLINK = os.environ.get('GATEWAY_REQUIRE_UPLINK', '1') == '1'

STATUS_TOPIC = 'site/gateway-01/status'
ALARM_TOPIC = 'site/gateway-01/alarm'
COMMAND_TOPIC = 'site/gateway-01/cmd'
NODE_HEALTH_TOPIC = 'site/node-01/health'

MAX_LINE = 64               # same limit as the Pico
HEARTBEAT_S = 1.0           # the Pico goes to SAFE after 5 s without one
LINK_TIMEOUT_S = 3.0        # no valid Pico message for this long = link lost
ACK_TIMEOUT_S = 2.0         # a command with no answer after this = timeout
NODE_TIMEOUT_S = 35.0       # the node reports every 10 s
SUMMARY_S = 60.0            # routine lines (heartbeat, status) once a minute
REJECT_BURST = 5            # rejected-line audit entries allowed per window
REJECT_WINDOW_S = 10.0
STATE_WRITE_S = 1.0
EVENTS_KEPT = 60
ALARMS_KEPT = 10
LIGHT_SAMPLES = 120

# ---------------------------------------------------------------- audit log
logger = logging.getLogger('gateway')
_audit_handler: logging.Handler | None = None
_recent_events: collections.deque = collections.deque(maxlen=EVENTS_KEPT)
_events_lock = threading.Lock()


def setup_logging() -> None:
    """Audit lines go to the audit file, or to stdout when no file is set.

    WatchedFileHandler opens the file again by itself after log rotation,
    so the gateway does not have to be restarted when the log is rotated.
    """
    global _audit_handler
    if AUDIT_LOG:
        _audit_handler = logging.handlers.WatchedFileHandler(AUDIT_LOG)
    else:
        _audit_handler = logging.StreamHandler(sys.stdout)
    _audit_handler.setFormatter(logging.Formatter(
        '%(asctime)s %(message)s', datefmt='%Y-%m-%dT%H:%M:%S%z'))
    logger.addHandler(_audit_handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


def clean(text: object, limit: int = 160) -> str:
    """Keep only printable ASCII, so nothing odd can get into the log."""
    out = ''.join(ch if ' ' <= ch <= '~' else '?' for ch in str(text))
    return out[:limit]


def audit(source: str, event: str, detail: str = '-',
          important: bool = False, show: bool = True) -> None:
    """Write one audit line: time source event detail."""
    detail = clean(detail) or '-'
    logger.info('%s %s %s', source, event, detail)
    if important:
        sync_audit()
    if show:
        with _events_lock:
            _recent_events.append({
                'time': int(time.time()), 'source': source,
                'event': event, 'detail': detail,
            })


def sync_audit() -> None:
    """Push important lines to the SD card now (survives a power cut)."""
    stream = getattr(_audit_handler, 'stream', None)
    try:
        if stream is not None and AUDIT_LOG:
            stream.flush()
            os.fsync(stream.fileno())
    except (OSError, ValueError):
        pass


# ---------------------------------------------------------------- protocol
def checksum(body: str) -> int:
    value = 0
    for char in body:
        value ^= ord(char)
    return value


def verify_checksum(line: str) -> bool:
    """Validate a line matching the Pico protocol's checksum format."""
    if not line.startswith('$') or '*' not in line:
        return False
    payload, received = line[1:].rsplit('*', 1)
    if len(received) != 2:
        return False
    try:
        return int(received, 16) == checksum(payload)
    except ValueError:
        return False


def make_message(body: str) -> str:
    return f'${body}*{checksum(body):02X}\n'


def parse_pico_message(line: str) -> tuple[str, list[str]] | None:
    if len(line) > MAX_LINE or not verify_checksum(line):
        return None
    payload = line[1:].rsplit('*', 1)[0]
    fields = payload.split(',')
    if len(fields) < 2:
        return None
    return fields[0], fields[1:]


def status_dict(fields: list[str]) -> dict | None:
    if len(fields) != 5:
        return None
    try:
        result: dict[str, object] = {'type': 'STAT', 'counter': int(fields[0])}
        for field in fields[1:]:
            key, value = field.split('=', 1)
            if key in ('DOOR', 'LIGHT', 'RELAY'):
                result[key.lower()] = int(value)
            elif key == 'STATE':
                result['state'] = value
            else:
                return None
        if not {'door', 'light', 'relay', 'state'} <= result.keys():
            return None
        if result['door'] not in (0, 1) or result['relay'] not in (0, 1):
            return None
        if not 0 <= result['light'] <= 100:
            return None
        if result['state'] not in ('START', 'OK', 'NETDOWN', 'ALARM', 'SAFE'):
            return None
        return result
    except (TypeError, ValueError):
        return None


def status_json(fields: list[str]) -> str | None:
    result = status_dict(fields)
    if result is None:
        return None
    return json.dumps(result, separators=(',', ':'))


def alarm_json(fields: list[str]) -> str | None:
    if len(fields) != 2 or not fields[1].isalnum():
        return None
    try:
        return json.dumps({
            'type': 'ALRM',
            'counter': int(fields[0]),
            'reason': fields[1],
        }, separators=(',', ':'))
    except ValueError:
        return None


class Counter:
    """Wrapping 0-65535 counter for outgoing messages (thread safe)."""

    def __init__(self) -> None:
        self.value = 0
        self._lock = threading.Lock()

    def next(self) -> int:
        with self._lock:
            current = self.value
            self.value = (self.value + 1) % 65536
            return current


def command_relay(payload: bytes) -> int | None:
    """Return 0 or 1 for a valid command, None for anything else."""
    try:
        command = json.loads(payload.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(command, dict) or set(command) != {'relay'}:
        return None
    relay = command['relay']
    if type(relay) is not int or relay not in (0, 1):
        return None
    return relay


def command_body(payload: bytes, counter: Counter) -> str | None:
    relay = command_relay(payload)
    if relay is None:
        return None
    return f'CMD,{counter.next()},RELAY={relay}'


# ---------------------------------------------------------------- helpers
def has_default_route() -> bool:
    """True when the Pi has an uplink (a default route)."""
    try:
        with open('/proc/net/route', encoding='ascii') as handle:
            for line in handle.readlines()[1:]:
                parts = line.split()
                if len(parts) > 3 and parts[1] == '00000000' \
                        and int(parts[3], 16) & 1:
                    return True
    except (OSError, ValueError):
        pass
    try:
        with open('/proc/net/ipv6_route', encoding='ascii') as handle:
            for line in handle:
                parts = line.split()
                if len(parts) > 9 and parts[1] == '00' \
                        and parts[9] != 'lo' and int(parts[8], 16) & 1:
                    return True
    except (OSError, ValueError):
        pass
    return False


def sd_notify(message: str) -> None:
    """Tell systemd we are alive (does nothing when not run by systemd)."""
    address = os.environ.get('NOTIFY_SOCKET')
    if not address:
        return
    if address.startswith('@'):
        address = '\0' + address[1:]
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.sendto(message.encode('ascii'), address)
    except OSError:
        pass


class Gateway:
    def __init__(self) -> None:
        self.ser = serial.Serial(SERIAL_PORT, BAUDRATE, timeout=0.2,
                                 write_timeout=1)
        self.write_lock = threading.Lock()
        self.state_lock = threading.Lock()
        self.counter = Counter()
        self.started = time.time()
        self.buffer = bytearray()
        self.dropping = False            # inside a line that is too long

        self.mqtt_connected = False
        self.uplink = True
        self.net_ok: bool | None = None
        self.last_net_reason = ''

        self.link_up = False
        self.last_rx: float | None = None          # monotonic
        self.stat: dict | None = None
        self.stat_time: float | None = None        # wall clock
        self.last_logged_stat: tuple | None = None
        self.last_stat_log = 0.0
        self.pico_boot: dict | None = None
        self.expected_seq: int | None = None
        self.missed = 0
        self.rejected = 0
        self.reject_window_start = 0.0
        self.reject_in_window = 0
        self.reject_suppressed = 0

        self.pending: dict[int, dict] = {}
        self.last_command: dict | None = None
        self.alarms: collections.deque = collections.deque(maxlen=ALARMS_KEPT)
        self.light: collections.deque = collections.deque(maxlen=LIGHT_SAMPLES)

        self.node: dict | None = None
        self.node_time: float | None = None        # monotonic
        self.node_online: bool | None = None

        self.hb_sent = 0
        self.client = self._make_client()

    # ------------------------------------------------------------ MQTT
    def _make_client(self) -> mqtt.Client:
        try:   # paho-mqtt 2.x
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                 client_id='gateway-01')
        except AttributeError:   # paho-mqtt 1.x
            client = mqtt.Client(client_id='gateway-01')
        if MQTT_USER:
            client.username_pw_set(MQTT_USER, MQTT_PASSWORD)
        client.on_connect = self.on_connect
        client.on_disconnect = self.on_disconnect
        client.on_message = self.on_message
        client.reconnect_delay_set(min_delay=1, max_delay=30)
        return client

    def on_connect(self, client, userdata, flags, reason_code,
                   properties=None) -> None:
        failed = getattr(reason_code, 'is_failure', reason_code != 0)
        if failed:
            audit('mqtt', 'CONNECT_FAILED', f'code={reason_code}')
            return
        client.subscribe([(COMMAND_TOPIC, 1), (NODE_HEALTH_TOPIC, 0)])
        self.mqtt_connected = True
        audit('mqtt', 'CONNECTED',
              f'subscribed={COMMAND_TOPIC},{NODE_HEALTH_TOPIC}')

    def on_disconnect(self, client, userdata, *args) -> None:
        if self.mqtt_connected:
            audit('mqtt', 'DISCONNECTED', 'broker connection lost')
        self.mqtt_connected = False

    def on_message(self, client, userdata, message) -> None:
        if message.topic == COMMAND_TOPIC:
            self.on_command(message)
        elif message.topic == NODE_HEALTH_TOPIC:
            self.on_node_health(message)

    def on_command(self, message) -> None:
        if message.retain:
            # an old stored command must never move the lock
            audit('mqtt', 'CMD_REJECTED', 'reason=retained', important=True)
            return
        relay = command_relay(message.payload)
        if relay is None:
            audit('mqtt', 'CMD_REJECTED',
                  f'topic={message.topic} bytes={len(message.payload)}',
                  important=True)
            return
        number = self.counter.next()
        body = f'CMD,{number},RELAY={relay}'
        try:
            self.send(body)
        except (serial.SerialException, OSError) as exc:
            audit('mqtt', 'CMD_FAILED', f'body={body} error={exc}',
                  important=True)
            return
        entry = {'counter': number, 'relay': relay, 'time': int(time.time()),
                 'sent': time.monotonic(), 'result': 'PENDING'}
        with self.state_lock:
            self.pending[number] = entry
            self.last_command = entry
        audit('mqtt', 'CMD_ACCEPTED', f'topic={message.topic} body={body}',
              important=True)

    def on_node_health(self, message) -> None:
        try:
            data = json.loads(message.payload.decode('utf-8'))
            if not isinstance(data, dict):
                raise ValueError
        except (UnicodeDecodeError, ValueError):
            audit('node', 'HEALTH_REJECTED', f'bytes={len(message.payload)}')
            return
        online = data.get('online') is True
        node = {'online': online}
        for key in ('uptime_s', 'rssi', 'free_heap', 'reconnects'):
            value = data.get(key)
            if type(value) in (int, float):
                node[key] = value
        with self.state_lock:
            self.node = node
            # a stored (retained) message is old news, do not trust its age
            self.node_time = None if message.retain else time.monotonic()
        if message.retain and online:
            return      # wait for a fresh report before saying "online"
        self.set_node_online(online, 'reported by node' if online
                             else 'last will or node report')

    def set_node_online(self, online: bool, why: str) -> None:
        if online != self.node_online:
            self.node_online = online
            audit('node', 'NODE_ONLINE' if online else 'NODE_OFFLINE', why,
                  important=True)

    def publish(self, topic: str, payload: str, qos: int = 0) -> None:
        if self.mqtt_connected:
            self.client.publish(topic, payload, qos=qos)

    # ------------------------------------------------------------ serial
    def send(self, body: str) -> None:
        with self.write_lock:
            self.ser.write(make_message(body).encode('ascii'))
            self.ser.flush()

    def read_lines(self) -> list[str]:
        """Read what has arrived and return the complete lines."""
        data = self.ser.read(self.ser.in_waiting or 1)
        lines: list[str] = []
        for byte in data:
            if byte in (0x0A, 0x0D):
                if self.dropping:
                    self.dropping = False
                    self.reject('TOO_LONG', '')
                elif self.buffer:
                    lines.append(self.buffer.decode('ascii', errors='replace'))
                self.buffer.clear()
            elif not self.dropping:
                self.buffer.append(byte)
                if len(self.buffer) > MAX_LINE:
                    self.buffer.clear()
                    self.dropping = True
        return lines

    def reject(self, reason: str, line: str) -> None:
        self.rejected += 1
        now = time.monotonic()
        if now - self.reject_window_start > REJECT_WINDOW_S:
            if self.reject_suppressed:
                audit('pico', 'MESSAGE_REJECTED',
                      f'suppressed={self.reject_suppressed} more in '
                      f'{int(REJECT_WINDOW_S)}s')
            self.reject_window_start = now
            self.reject_in_window = 0
            self.reject_suppressed = 0
        if self.reject_in_window < REJECT_BURST:
            self.reject_in_window += 1
            audit('pico', 'MESSAGE_REJECTED', f'reason={reason} line={line}')
        else:
            self.reject_suppressed += 1

    def handle_line(self, line: str) -> None:
        if line.startswith('#'):
            return                       # a note for people, not a message
        start = line.find('$')
        if start > 0:
            # When the Pico restarts, its TX pin can glitch and put one junk
            # byte in front of the first message ("?$BOOT,0,..."). Start the
            # message at the '$'. The checksum still guards the content.
            line = line[start:]
        parsed = parse_pico_message(line)
        if parsed is None:
            self.reject('CHECKSUM_OR_FORMAT', line)
            return
        kind, fields = parsed
        handler = {
            'STAT': self.on_stat, 'ALRM': self.on_alarm,
            'BOOT': self.on_boot, 'ACK': self.on_ack,
        }.get(kind)
        if handler is None:
            self.reject('UNKNOWN_TYPE', line)
            return
        if not handler(fields, line):
            self.reject(f'{kind}_FORMAT', line)
            return
        self.last_rx = time.monotonic()
        if not self.link_up:
            self.link_up = True
            audit('pico', 'LINK_UP', 'valid messages arriving',
                  important=True)

    def check_sequence(self, number: int) -> None:
        """BOOT, STAT and ALRM carry the Pico's own counter."""
        expected = self.expected_seq
        if expected is not None and number != expected:
            gap = (number - expected) % 65536
            if 0 < gap < 1000:
                self.missed += gap
                audit('pico', 'SEQ_GAP',
                      f'expected={expected} got={number} missed={gap}')
        self.expected_seq = (number + 1) % 65536

    def on_stat(self, fields: list[str], line: str) -> bool:
        status = status_dict(fields)
        if status is None:
            return False
        self.check_sequence(status['counter'])
        self.publish(STATUS_TOPIC, json.dumps(status, separators=(',', ':')))
        now = time.monotonic()
        with self.state_lock:
            self.stat = status
            self.stat_time = time.time()
            self.light.append(status['light'])
        key = (status['door'], status['relay'], status['state'])
        changed = key != self.last_logged_stat
        if changed or now - self.last_stat_log >= SUMMARY_S:
            # every change is logged at once, the routine ones once a minute
            audit('pico', 'STAT', line, important=changed, show=changed)
            self.last_logged_stat = key
            self.last_stat_log = now
        return True

    def on_alarm(self, fields: list[str], line: str) -> bool:
        payload = alarm_json(fields)
        if payload is None:
            return False
        self.check_sequence(int(fields[0]))
        self.publish(ALARM_TOPIC, payload, qos=1)
        with self.state_lock:
            self.alarms.append({'time': int(time.time()), 'source': 'pico',
                                'reason': fields[1]})
        audit('pico', 'ALARM', line, important=True)
        return True

    def on_boot(self, fields: list[str], line: str) -> bool:
        if len(fields) != 2 or not fields[1].startswith('CAUSE='):
            return False
        try:
            number = int(fields[0])
        except ValueError:
            return False
        cause = fields[1][6:]
        if not cause.isalnum():
            return False
        self.expected_seq = (number + 1) % 65536
        with self.state_lock:
            self.pico_boot = {'time': int(time.time()), 'cause': cause}
        self.publish(ALARM_TOPIC, json.dumps(
            {'type': 'BOOT', 'counter': number, 'cause': cause},
            separators=(',', ':')), qos=1)
        audit('pico', 'BOOT', line, important=True)
        return True

    def on_ack(self, fields: list[str], line: str) -> bool:
        """ACK carries the counter of the command it answers."""
        if len(fields) not in (2, 3) or fields[1] not in ('OK', 'REJECT'):
            return False
        try:
            number = int(fields[0])
        except ValueError:
            return False
        result = 'OK' if fields[1] == 'OK' else \
            'REJECT:' + (fields[2] if len(fields) == 3 else 'UNKNOWN')
        with self.state_lock:
            entry = self.pending.pop(number, None)
            if entry is not None:
                entry['result'] = result
        known = 'yes' if entry is not None else 'no'
        audit('pico', 'ACK', f'{line} known_command={known}', important=True)
        return True

    # ------------------------------------------------------------ periodic
    def check_timeouts(self, now: float) -> None:
        if self.link_up and self.last_rx is not None \
                and now - self.last_rx > LINK_TIMEOUT_S:
            self.link_up = False
            self.expected_seq = None
            with self.state_lock:
                self.alarms.append({'time': int(time.time()),
                                    'source': 'gateway',
                                    'reason': 'PICO_LINK_LOST'})
            self.publish(ALARM_TOPIC, json.dumps(
                {'type': 'ALRM', 'source': 'gateway',
                 'reason': 'PICO_LINK_LOST'}, separators=(',', ':')), qos=1)
            audit('pico', 'LINK_LOST',
                  f'no valid message for {LINK_TIMEOUT_S:.0f}s',
                  important=True)
        with self.state_lock:
            late = [n for n, e in self.pending.items()
                    if now - e['sent'] > ACK_TIMEOUT_S]
            for number in late:
                self.pending.pop(number)['result'] = 'TIMEOUT'
        for number in late:
            audit('pico', 'CMD_TIMEOUT', f'counter={number} no ACK',
                  important=True)
        if self.node_online and self.node_time is not None \
                and now - self.node_time > NODE_TIMEOUT_S:
            self.set_node_online(False, f'no report for {NODE_TIMEOUT_S:.0f}s')

    def update_net(self) -> None:
        self.uplink = has_default_route() if REQUIRE_UPLINK else True
        net_ok = self.mqtt_connected and self.uplink
        if net_ok != self.net_ok:
            reason = 'ok' if net_ok else (
                'mqtt' if not self.mqtt_connected else 'uplink')
            audit('gateway', 'NET_STATE',
                  f'NET={"OK" if net_ok else "DOWN"} reason={reason}',
                  important=True)
            self.net_ok = net_ok

    def heartbeat(self) -> None:
        net = 'OK' if self.net_ok else 'DOWN'
        self.send(f'HB,{self.counter.next()},NET={net}')
        self.hb_sent += 1

    def write_state(self) -> None:
        if not STATE_FILE:
            return
        now_mono = time.monotonic()
        now = time.time()
        with self.state_lock:
            command = None
            if self.last_command is not None:
                command = {k: v for k, v in self.last_command.items()
                           if k != 'sent'}
            node = None
            if self.node is not None:
                node = dict(self.node)
                node['online'] = bool(self.node_online)
                node['age_s'] = None if self.node_time is None \
                    else round(now_mono - self.node_time, 1)
            state = {
                'schema': 1,
                'updated': round(now, 1),
                'gateway': {'version': VERSION, 'started': int(self.started),
                            'serial_port': SERIAL_PORT,
                            'heartbeats_sent': self.hb_sent},
                'net': {'ok': bool(self.net_ok), 'mqtt': self.mqtt_connected,
                        'uplink': self.uplink},
                'pico': {
                    'link': self.link_up,
                    'last_rx_age_s': None if self.last_rx is None
                    else round(now_mono - self.last_rx, 1),
                    'stat': self.stat,
                    'stat_time': None if self.stat_time is None
                    else int(self.stat_time),
                    'boot': self.pico_boot,
                    'missed': self.missed,
                    'rejected': self.rejected,
                    'light_history': list(self.light),
                },
                'command': command,
                'node': node,
                'alarms': list(self.alarms),
            }
        with _events_lock:
            state['events'] = list(_recent_events)
        temp = STATE_FILE + '.tmp'
        try:
            with open(temp, 'w', encoding='ascii') as handle:
                json.dump(state, handle, separators=(',', ':'))
            os.chmod(temp, 0o644)
            os.replace(temp, STATE_FILE)
        except OSError:
            pass

    # ------------------------------------------------------------ main loop
    def run(self) -> None:
        self.client.connect_async(MQTT_HOST, MQTT_PORT, keepalive=30)
        self.client.loop_start()
        audit('gateway', 'STARTED',
              f'version={VERSION} serial={SERIAL_PORT} '
              f'mqtt={MQTT_HOST}:{MQTT_PORT}', important=True)
        sd_notify('READY=1')
        # time.monotonic() never jumps, even when the clock is set at boot
        last_hb = last_state = last_summary = 0.0
        last_summary = time.monotonic()
        try:
            while True:
                for line in self.read_lines():
                    self.handle_line(line)
                now = time.monotonic()
                self.check_timeouts(now)
                if now - last_hb >= HEARTBEAT_S:
                    self.update_net()
                    self.heartbeat()
                    last_hb = now
                    sd_notify('WATCHDOG=1')
                if now - last_state >= STATE_WRITE_S:
                    self.write_state()
                    last_state = now
                if now - last_summary >= SUMMARY_S:
                    audit('gateway', 'HEARTBEAT',
                          f'sent={self.hb_sent} '
                          f'net={"OK" if self.net_ok else "DOWN"} '
                          f'link={"UP" if self.link_up else "DOWN"}',
                          show=False)
                    last_summary = now
        finally:
            self.client.loop_stop()
            self.client.disconnect()
            self.ser.close()
            self.write_state()


def stop(signum, frame) -> None:
    raise SystemExit(f'signal={signal.Signals(signum).name}')


def main() -> int:
    setup_logging()
    signal.signal(signal.SIGTERM, stop)
    try:
        Gateway().run()
    except KeyboardInterrupt:
        audit('gateway', 'STOPPED', 'keyboard interrupt', important=True)
    except SystemExit as exc:
        audit('gateway', 'STOPPED', str(exc), important=True)
    except (serial.SerialException, OSError) as exc:
        audit('gateway', 'FAILED', f'error={exc}', important=True)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
