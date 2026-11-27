#!/usr/bin/env python3
"""Collect the Pi's own health for the local status page.

Run by gateway_status_page.timer every 10 seconds, as root.
Writes /run/gateway/system.json (in RAM, so no wear on the SD card).
The page shows this next to the live Pico state that gateway.py writes
to /run/gateway/state.json.

Only the Python standard library is used.
"""

import calendar
import json
import os
import socket
import subprocess
import time

OUTPUT = os.environ.get('GATEWAY_SYSTEM_FILE', '/run/gateway/system.json')
AUDIT_LOG = '/var/log/gateway/audit.log'
HEALTH_LOG = '/var/log/gateway_health.log'
SERVER_CERT = '/etc/mosquitto/certs/server.crt'
SERVICES = ('gateway', 'mosquitto', 'lighttpd', 'ssh', 'nftables',
            'systemd-timesyncd')
FIREWALL_TABLE = 'gateway_fw'


def run(*command: str) -> str:
    try:
        result = subprocess.run(command, capture_output=True, text=True,
                                timeout=5, check=False)
        return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ''


def read(path: str) -> str:
    try:
        with open(path, encoding='ascii', errors='replace') as handle:
            return handle.read().strip()
    except OSError:
        return ''


def services() -> dict:
    states = run('systemctl', 'is-active', *SERVICES).splitlines()
    states += ['unknown'] * (len(SERVICES) - len(states))
    return dict(zip(SERVICES, states))


def last_health() -> dict | None:
    try:
        with open(HEALTH_LOG, 'rb') as handle:
            handle.seek(0, os.SEEK_END)
            handle.seek(max(0, handle.tell() - 2000))
            lines = handle.read().decode('ascii', 'replace').splitlines()
    except OSError:
        return None
    lines = [line for line in lines if 'HEALTH CHECK' in line]
    if not lines:
        return None
    stamp, _, text = lines[-1].partition(' - ')
    return {'time': stamp[:25], 'ok': 'CRITICAL' not in text,
            'text': text[:200]}


def clock() -> dict:
    info = {'ntp_synchronized':
            run('timedatectl', 'show', '-p', 'NTPSynchronized',
                '--value') == 'yes',
            'rtc': False, 'rtc_name': None, 'rtc_offset_s': None}
    name = read('/sys/class/rtc/rtc0/name')
    epoch = read('/sys/class/rtc/rtc0/since_epoch')
    if name and epoch.isdigit():
        info['rtc'] = True
        info['rtc_name'] = name.split()[0]
        info['rtc_offset_s'] = round(int(epoch) - time.time(), 1)
    return info


def system() -> dict:
    info: dict = {}
    temp = read('/sys/class/thermal/thermal_zone0/temp')
    info['cpu_temp_c'] = round(int(temp) / 1000, 1) if temp.isdigit() else None
    info['load1'] = round(os.getloadavg()[0], 2)
    meminfo = {}
    for line in read('/proc/meminfo').splitlines():
        key, _, value = line.partition(':')
        meminfo[key] = int(value.split()[0])
    total = meminfo.get('MemTotal', 0)
    info['mem_used_pct'] = round(
        100 * (1 - meminfo.get('MemAvailable', 0) / total), 1) if total else None
    disk = os.statvfs('/')
    info['disk_used_pct'] = round(
        100 * (1 - disk.f_bavail / disk.f_blocks), 1)
    throttled = run('vcgencmd', 'get_throttled')
    info['throttled'] = throttled.partition('=')[2] or None
    uptime = read('/proc/uptime').split()
    info['uptime_s'] = int(float(uptime[0])) if uptime else None
    return info


def security() -> dict:
    info: dict = {}
    info['firewall'] = FIREWALL_TABLE in run('nft', 'list', 'tables')
    flags = run('lsattr', AUDIT_LOG).split(' ')[0]
    info['audit_append_only'] = 'a' in flags
    sshd = {}
    for line in run('sshd', '-T').splitlines():
        key, _, value = line.partition(' ')
        sshd[key] = value
    info['ssh_password_login'] = sshd.get('passwordauthentication') != 'no'
    info['ssh_root_login'] = sshd.get('permitrootlogin') != 'no'
    info['mqtt_tls'] = os.path.exists(SERVER_CERT)
    info['tls_days_left'] = None
    end = run('openssl', 'x509', '-enddate', '-noout', '-in', SERVER_CERT)
    if end.startswith('notAfter='):
        try:
            expires = calendar.timegm(time.strptime(
                end[9:], '%b %d %H:%M:%S %Y %Z'))
            info['tls_days_left'] = int((expires - time.time()) // 86400)
        except ValueError:
            pass
    return info


def audit() -> dict:
    info = {'size_bytes': None, 'archives': 0}
    try:
        info['size_bytes'] = os.path.getsize(AUDIT_LOG)
        info['archives'] = len([
            name for name in os.listdir(os.path.dirname(AUDIT_LOG))
            if name.startswith('audit-')])
    except OSError:
        pass
    return info


def network() -> list:
    result = []
    try:
        for link in json.loads(run('ip', '-j', '-4', 'addr') or '[]'):
            if link.get('ifname') == 'lo':
                continue
            for address in link.get('addr_info', []):
                result.append({'iface': link['ifname'],
                               'address': address.get('local')})
    except (ValueError, KeyError, TypeError):
        pass
    return result


def main() -> None:
    state = {
        'schema': 1,
        'time': round(time.time(), 1),
        'hostname': socket.gethostname(),
        'services': services(),
        'health': last_health(),
        'clock': clock(),
        'system': system(),
        'security': security(),
        'audit': audit(),
        'network': network(),
    }
    os.makedirs(os.path.dirname(OUTPUT), exist_ok=True)
    temp = OUTPUT + '.tmp'
    with open(temp, 'w', encoding='ascii') as handle:
        json.dump(state, handle, separators=(',', ':'))
    os.chmod(temp, 0o644)
    os.replace(temp, OUTPUT)


if __name__ == '__main__':
    main()
