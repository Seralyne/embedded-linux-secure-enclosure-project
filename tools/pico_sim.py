#!/usr/bin/env python3
"""Pretend Pico, for testing the gateway without the real board.

It opens a pseudo serial port and speaks the Team 17 protocol on it:
BOOT at start, STAT every second, ACK for commands, ALRM on changes,
and the SAFE state after 5 s without a heartbeat.

    python3 pico_sim.py --link /run/gateway/sim-port

Point the gateway at the --link path (GATEWAY_SERIAL_PORT). Then type
commands here (or send them on stdin from a test script):

    door 1 | door 0     open / close the door
    light 85            light level in percent (alarm above 40)
    quiet 8             send nothing for 8 seconds (cable pulled)
    bad                 send a line with a wrong checksum
    long                send a line that is too long
    skip                jump the counter by 3 (lost messages)
    wdt                 start again as if the watchdog had fired
    quit
"""

import argparse
import os
import pty
import select
import sys
import time
import tty

LIGHT_THRESHOLD = 40
HEARTBEAT_TIMEOUT = 5.0
RELAY_MAX_ON = 3.0


def checksum(body):
    x = 0
    for ch in body:
        x ^= ord(ch)
    return x


def frame(body):
    return ('$%s*%02X\n' % (body, checksum(body))).encode('ascii')


class Sim:
    def __init__(self, fd):
        self.fd = fd
        self.seq = 0
        self.door = 0
        self.light = 12
        self.relay = 0
        self.relay_on_at = 0.0
        self.net_ok = True
        self.last_hb = None
        self.safe = False
        self.alarm = False
        self.quiet_until = 0.0
        self.rx = b''

    def write(self, data):
        if time.monotonic() >= self.quiet_until:
            os.write(self.fd, data)

    def send(self, kind, data):
        self.write(frame('%s,%d,%s' % (kind, self.seq, data)))
        self.seq = (self.seq + 1) % 65536

    def state(self):
        if self.safe:
            return 'SAFE'
        if self.alarm:
            return 'ALARM'
        if self.last_hb is None:
            return 'START'
        return 'OK' if self.net_ok else 'NETDOWN'

    def stat(self):
        self.send('STAT', 'DOOR=%d,LIGHT=%03d,RELAY=%d,STATE=%s'
                  % (self.door, self.light, self.relay, self.state()))

    def ack(self, number, text):
        self.write(frame('ACK,%s,%s' % (number, text)))

    def handle(self, line):
        if len(line) > 64:
            return self.ack(0, 'REJECT,TOO_LONG')
        if not line.startswith('$') or '*' not in line:
            return self.ack(0, 'REJECT,FORMAT')
        body, cs = line[1:].rsplit('*', 1)
        try:
            if len(cs) != 2 or int(cs, 16) != checksum(body):
                return self.ack(0, 'REJECT,CHECKSUM')
        except ValueError:
            return self.ack(0, 'REJECT,FORMAT')
        parts = body.split(',')
        if len(parts) != 3 or not parts[1].isdigit():
            return self.ack(0, 'REJECT,FORMAT')
        kind, number, data = parts
        if kind == 'HB':
            if data not in ('NET=OK', 'NET=DOWN'):
                return self.ack(number, 'REJECT,VALUE')
            self.net_ok = data == 'NET=OK'
            self.last_hb = time.monotonic()
            if self.safe:
                print('sim: heartbeat is back, leaving SAFE', flush=True)
            self.safe = False
        elif kind == 'CMD':
            if data not in ('RELAY=0', 'RELAY=1'):
                return self.ack(number, 'REJECT,VALUE')
            if data == 'RELAY=1' and self.safe:
                return self.ack(number, 'REJECT,STATE')
            self.relay = int(data[-1])
            self.relay_on_at = time.monotonic()
            self.ack(number, 'OK')
        else:
            self.ack(number, 'REJECT,UNKNOWN')

    def tick(self):
        now = time.monotonic()
        if self.relay and now - self.relay_on_at > RELAY_MAX_ON:
            self.relay = 0
        if self.last_hb is not None and not self.safe \
                and now - self.last_hb > HEARTBEAT_TIMEOUT:
            self.safe = True
            self.relay = 0
            print('sim: SAFE (no heartbeat for 5 s), relay forced off', flush=True)
            self.send('ALRM', 'LINK')
        tamper = self.door == 1 or self.light > LIGHT_THRESHOLD
        if tamper and not self.alarm:
            self.alarm = True
            self.send('ALRM', 'DOOR' if self.door else 'LIGHT')
        elif not tamper and self.alarm:
            self.alarm = False
            self.send('ALRM', 'CLEAR')

    def command(self, text):
        words = text.split()
        if not words:
            return True
        cmd = words[0]
        arg = words[1] if len(words) > 1 else ''
        if cmd == 'door' and arg in ('0', '1'):
            self.door = int(arg)
        elif cmd == 'light' and arg.isdigit():
            self.light = min(100, int(arg))
        elif cmd == 'quiet' and arg.isdigit():
            self.quiet_until = time.monotonic() + int(arg)
        elif cmd == 'bad':
            self.write(b'$STAT,1,DOOR=0,LIGHT=010,RELAY=0,STATE=OK*00\n')
        elif cmd == 'long':
            self.write(b'$' + b'X' * 90 + b'*00\n')
        elif cmd == 'skip':
            self.seq = (self.seq + 3) % 65536
        elif cmd == 'wdt':
            self.seq = 0
            self.relay = 0
            self.last_hb = None
            self.safe = False
            self.send('BOOT', 'CAUSE=WDT')
        elif cmd == 'quit':
            return False
        else:
            print('? ' + text, flush=True)
        return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--link', default='/tmp/pico-sim')
    args = parser.parse_args()

    master, slave = pty.openpty()
    tty.setraw(slave)            # no echo, no line editing: a plain wire
    os.set_blocking(master, False)
    name = os.ttyname(slave)
    os.chmod(name, 0o666)
    try:
        os.unlink(args.link)
    except FileNotFoundError:
        pass
    os.symlink(name, args.link)
    print('pretend Pico on %s -> %s' % (args.link, name), flush=True)

    sim = Sim(master)
    sim.send('BOOT', 'CAUSE=POWER')
    next_stat = time.monotonic() + 1.0
    running = True
    stdin_open = True
    stdin_fd = sys.stdin.fileno()
    typed = b''
    while running:
        watch = [master] + ([stdin_fd] if stdin_open else [])
        ready, _, _ = select.select(watch, [], [], 0.05)
        if master in ready:
            try:
                sim.rx += os.read(master, 256)
            except OSError:
                pass
            while b'\n' in sim.rx:
                raw, sim.rx = sim.rx.split(b'\n', 1)
                sim.handle(raw.decode('ascii', errors='replace').strip())
        if stdin_open and stdin_fd in ready:
            chunk = os.read(stdin_fd, 1024)
            if not chunk:
                stdin_open = False
            typed += chunk
            while b'\n' in typed and running:
                text, typed = typed.split(b'\n', 1)
                running = sim.command(text.decode('ascii', 'replace').strip())
        sim.tick()
        if time.monotonic() >= next_stat:
            sim.stat()
            next_stat += 1.0
    os.unlink(args.link)


if __name__ == '__main__':
    main()
