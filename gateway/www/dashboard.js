'use strict';
/* gateway-01 status page.
 *
 * Reads two small JSON files that the Pi keeps in RAM:
 *   data/state.json   live Pico state, written every second by gateway.py
 *   data/system.json  the Pi's own health, written every 10 s
 *
 * Everything from the Pi is put on the page as plain text (textContent),
 * never as HTML, so nothing sent over the serial link or MQTT can run here.
 */

var STATE_URL = 'data/state.json';
var SYSTEM_URL = 'data/system.json';
var LIGHT_THRESHOLD = 36;     // same as LIGHT_THRESHOLD_PCT in the Pico's main.py
var STATE_STALE_S = 5;        // state.json is written every second
var SYSTEM_STALE_S = 45;      // system.json is written every 10 seconds
var SVG_NS = 'http://www.w3.org/2000/svg';

var lastHistory = [];
var failures = 0;

/* ------------------------------------------------------------ helpers */
function $(id) { return document.getElementById(id); }

function el(tag, className, text) {
  var node = document.createElement(tag);
  if (className) { node.className = className; }
  if (text !== undefined && text !== null) { node.textContent = String(text); }
  return node;
}

function svg(tag, attrs, text) {
  var node = document.createElementNS(SVG_NS, tag);
  Object.keys(attrs || {}).forEach(function (key) { node.setAttribute(key, attrs[key]); });
  if (text !== undefined) { node.textContent = String(text); }
  return node;
}

function icon(status, extraClass) {
  var node = svg('svg', { 'class': 'icon s-' + status + (extraClass ? ' ' + extraClass : ''), 'aria-hidden': 'true' });
  node.appendChild(svg('use', { href: '#i-' + status }));
  return node;
}

function setIcon(svgNode, status) {
  svgNode.setAttribute('class', svgNode.getAttribute('class').replace(/\s*s-\w+/g, '') + ' s-' + status);
  svgNode.querySelector('use').setAttribute('href', '#i-' + status);
}

function clockTime(seconds) {
  if (!seconds) { return '–'; }
  var date = new Date(seconds * 1000);
  var text = date.toLocaleTimeString('en-GB');
  if (date.toDateString() !== new Date().toDateString()) {
    text = date.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }) + ' ' + text;
  }
  return text;
}

function duration(seconds) {
  if (seconds === null || seconds === undefined) { return '–'; }
  seconds = Math.max(0, Math.round(seconds));
  if (seconds < 60) { return seconds + ' s'; }
  if (seconds < 3600) { return Math.floor(seconds / 60) + ' min ' + (seconds % 60) + ' s'; }
  if (seconds < 86400) { return Math.floor(seconds / 3600) + ' h ' + Math.floor((seconds % 3600) / 60) + ' min'; }
  return Math.floor(seconds / 86400) + ' d ' + Math.floor((seconds % 86400) / 3600) + ' h';
}

function ago(seconds) {
  if (seconds === null || seconds === undefined) { return 'never'; }
  if (seconds < 1.5) { return 'just now'; }
  return duration(seconds) + ' ago';
}

function getJSON(url) {
  var controller = new AbortController();
  var timer = setTimeout(function () { controller.abort(); }, 4000);
  return fetch(url, { cache: 'no-store', signal: controller.signal }).then(function (response) {
    clearTimeout(timer);
    if (!response.ok) { throw new Error('HTTP ' + response.status); }
    /* the Date header is the Pi's own clock, so this page never has to
       trust the clock of the laptop or phone that shows it */
    var header = response.headers.get('Date');
    var piNow = header ? Date.parse(header) / 1000 : Date.now() / 1000;
    return response.json().then(function (data) { return { data: data, piNow: piNow }; });
  });
}

function setTile(id, status, value, note) {
  var tile = $(id);
  setIcon(tile.querySelector('.icon'), status);
  tile.querySelector('.v').textContent = value;
  tile.querySelector('.note').textContent = note || '';
}

function fillRows(tableId, rows, columns, emptyText) {
  var body = $(tableId).querySelector('tbody');
  body.textContent = '';
  if (!rows.length) {
    var row = el('tr');
    var cell = el('td', 'empty', emptyText);
    cell.colSpan = columns;
    row.appendChild(cell);
    body.appendChild(row);
    return body;
  }
  return body;
}

/* ------------------------------------------------------------ meanings */
var STATES = {
  OK: ['good', 'All normal', 'Door closed, box dark, heartbeat and network fine.'],
  NETDOWN: ['warning', 'Network down', 'The Pi has no network or no MQTT broker. The Pico still guards the box.'],
  START: ['warning', 'Pico starting', 'The Pico has started and waits for its first heartbeat.'],
  ALARM: ['critical', 'Tamper alarm', 'The door is open, a sensor wire is cut, or there is light in the box.'],
  SAFE: ['critical', 'Safe mode', 'The Pico got no heartbeat for 5 s. It keeps the lock shut.']
};

var ALARMS = {
  DOOR: ['critical', 'Door opened or sensor wire cut'],
  LIGHT: ['critical', 'Light inside the box'],
  LINK: ['critical', 'Pico lost the heartbeat (safe mode)'],
  CLEAR: ['good', 'Back to normal'],
  PICO_LINK_LOST: ['serious', 'Gateway hears nothing from the Pico']
};

function eventStatus(event) {
  var name = event.event;
  var detail = event.detail || '';
  if (name === 'ALARM') { return detail.indexOf('CLEAR') >= 0 ? 'good' : 'critical'; }
  if (name === 'LINK_LOST' || name === 'CMD_REJECTED' || name === 'CMD_TIMEOUT' ||
      name === 'CMD_FAILED' || name === 'FAILED' || name === 'CONNECT_FAILED') { return 'serious'; }
  if (name === 'MESSAGE_REJECTED' || name === 'SEQ_GAP' || name === 'NODE_OFFLINE' ||
      name === 'DISCONNECTED' || name === 'HEALTH_REJECTED') { return 'warning'; }
  if (name === 'NET_STATE') { return detail.indexOf('NET=OK') >= 0 ? 'good' : 'warning'; }
  if (name === 'BOOT') { return detail.indexOf('POWER') >= 0 ? 'good' : 'warning'; }
  if (name === 'ACK') { return detail.indexOf('REJECT') >= 0 ? 'serious' : 'good'; }
  if (name === 'STAT') {
    if (detail.indexOf('STATE=OK') >= 0) { return 'good'; }
    if (detail.indexOf('STATE=ALARM') >= 0 || detail.indexOf('STATE=SAFE') >= 0) { return 'critical'; }
    return 'warning';
  }
  if (name === 'LINK_UP' || name === 'CONNECTED' || name === 'CMD_ACCEPTED' ||
      name === 'NODE_ONLINE' || name === 'STARTED') { return 'good'; }
  return 'unknown';
}

/* ------------------------------------------------------------ live state */
function renderState(state, piNow) {
  var age = piNow - state.updated;
  var stale = age > STATE_STALE_S;
  var pico = state.pico || {};
  var stat = pico.stat;
  var live = !stale && pico.link && stat;

  document.body.classList.toggle('stale', stale);
  $('live-dot').className = 'dot ' + (stale ? 'bad' : 'ok');
  $('live-text').textContent = stale
    ? 'No update for ' + duration(age)
    : 'Live · Pi time ' + clockTime(piNow);

  var banner = $('banner');
  banner.textContent = '';
  banner.hidden = !stale;
  if (stale) {
    banner.appendChild(el('div', '', 'The gateway program is not updating this page (last update ' +
      ago(age) + '). The values below are old. Check: systemctl status gateway'));
  }

  /* hero */
  var hero = ['unknown', 'Waiting for data', 'No status has arrived from the Pico yet.'];
  if (stale) {
    hero = ['serious', 'Gateway not running', 'The Pico goes to safe mode by itself when the heartbeat stops.'];
  } else if (live) {
    hero = STATES[stat.state] || ['unknown', stat.state, ''];
    if (stat.state === 'ALARM') {
      var why = [];
      if (stat.door === 1) { why.push('the door is open or its wire is cut'); }
      if (stat.light > LIGHT_THRESHOLD) { why.push('there is light in the box (' + stat.light + ' %)'); }
      if (why.length) { hero = [hero[0], hero[1], 'Reason: ' + why.join(' and ') + '.']; }
    }
  } else if (pico.last_rx_age_s !== null && pico.last_rx_age_s !== undefined) {
    hero = ['serious', 'No data from the Pico', 'The serial link is silent. Check the three wires and the Pico’s power.'];
  }
  $('hero').className = 'hero s-' + hero[0];   /* background wash */
  setIcon($('hero-icon'), hero[0]);
  $('hero-value').textContent = hero[1];
  $('hero-note').textContent = hero[2];
  $('stat-age').textContent = pico.stat_time ? ago(piNow - pico.stat_time) : 'never';

  /* tiles */
  if (live) {
    setTile('t-door', stat.door ? 'critical' : 'good', stat.door ? 'Open' : 'Closed',
      stat.door ? 'or the sensor wire is cut' : 'sensor wire intact');
    setTile('t-lock', stat.relay ? 'warning' : 'good', stat.relay ? 'Unlocked' : 'Locked',
      stat.relay ? 'locks again by itself after 3 s' : 'relay off');
  } else {
    setTile('t-door', 'unknown', 'Unknown', stat ? 'last seen: ' + (stat.door ? 'open' : 'closed') : 'no status yet');
    setTile('t-lock', 'unknown', 'Unknown', stat ? 'last seen: ' + (stat.relay ? 'unlocked' : 'locked') : 'no status yet');
  }

  var counts = (pico.missed || 0) + ' missed · ' + (pico.rejected || 0) + ' rejected';
  if (stale) {
    setTile('t-link', 'unknown', 'Unknown', 'gateway not running');
  } else if (pico.link) {
    setTile('t-link', 'good', 'Connected', 'last message ' + ago(pico.last_rx_age_s) + ' · ' + counts);
  } else {
    setTile('t-link', 'serious', 'Silent', pico.last_rx_age_s === null || pico.last_rx_age_s === undefined
      ? 'nothing received since the gateway started'
      : 'last message ' + ago(pico.last_rx_age_s) + ' · ' + counts);
  }

  var net = state.net || {};
  var netNote = 'MQTT broker ' + (net.mqtt ? 'connected' : 'not connected') + ' · uplink ' + (net.uplink ? 'present' : 'missing');
  if (stale) {
    setTile('t-net', 'unknown', 'Unknown', 'gateway not running');
  } else {
    setTile('t-net', net.ok ? 'good' : 'warning', net.ok ? 'OK' : 'Down', netNote);
  }

  var node = state.node;
  if (!node) {
    setTile('t-node', 'unknown', 'No report yet', 'the ESP8266 reports every 10 s');
  } else if (node.online && !stale) {
    var bits = [];
    if (node.rssi !== undefined) { bits.push('signal ' + node.rssi + ' dBm'); }
    if (node.uptime_s !== undefined) { bits.push('up ' + duration(node.uptime_s)); }
    if (node.age_s !== null && node.age_s !== undefined) { bits.push('report ' + ago(node.age_s)); }
    setTile('t-node', 'good', 'Online', bits.join(' · '));
  } else {
    setTile('t-node', 'serious', 'Offline', node.age_s !== null && node.age_s !== undefined
      ? 'last report ' + ago(node.age_s) : 'the broker says it is gone');
  }

  var command = state.command;
  if (!command) {
    setTile('t-cmd', 'unknown', 'None yet', 'no command since the gateway started');
  } else {
    var what = command.relay ? 'Unlock' : 'Lock';
    var when = 'sent ' + clockTime(command.time) + ' · command ' + command.counter;
    if (command.result === 'OK') {
      setTile('t-cmd', 'good', what + ' · done', when);
    } else if (command.result === 'PENDING') {
      setTile('t-cmd', 'unknown', what + ' · waiting', when);
    } else if (command.result === 'TIMEOUT') {
      setTile('t-cmd', 'serious', what + ' · no answer', when);
    } else {
      setTile('t-cmd', 'serious', what + ' · refused', when + ' · reason ' + String(command.result).replace('REJECT:', ''));
    }
  }

  /* light */
  $('light-now').textContent = live ? stat.light : '–';
  $('threshold-text').textContent = LIGHT_THRESHOLD;
  lastHistory = pico.light_history || [];
  drawChart(lastHistory);

  /* alarms, newest first */
  var alarms = (state.alarms || []).slice().reverse();
  var body = fillRows('alarms', alarms, 3, 'No alarms since the gateway started.');
  alarms.forEach(function (alarm) {
    var meaning = ALARMS[alarm.reason] || ['warning', alarm.reason];
    var row = el('tr');
    row.appendChild(el('td', 'time', clockTime(alarm.time)));
    row.appendChild(el('td', '', alarm.source));
    var cell = el('td', 'ev');
    cell.appendChild(icon(meaning[0]));
    cell.appendChild(document.createTextNode(meaning[1]));
    row.appendChild(cell);
    body.appendChild(row);
  });

  /* events, newest first */
  var events = (state.events || []).slice().reverse();
  body = fillRows('events', events, 4, 'No events yet.');
  events.forEach(function (event) {
    var row = el('tr');
    row.appendChild(el('td', 'time', clockTime(event.time)));
    row.appendChild(el('td', '', event.source));
    var cell = el('td', 'ev');
    cell.appendChild(icon(eventStatus(event)));
    cell.appendChild(document.createTextNode(event.event));
    row.appendChild(cell);
    row.appendChild(el('td', 'detail', event.detail));
    body.appendChild(row);
  });

  if (state.gateway) {
    $('footer-version').textContent = ' Gateway program version ' + state.gateway.version +
      ', running since ' + clockTime(state.gateway.started) + '.';
  }
}

/* ------------------------------------------------------------ light chart */
function drawChart(history) {
  var chart = $('chart');
  var width = Math.max(320, $('chart-wrap').clientWidth);
  var height = 190;
  var left = 34, right = 46, top = 12, bottom = 24;
  var plotW = width - left - right;
  var plotH = height - top - bottom;
  var slots = 120;
  chart.setAttribute('viewBox', '0 0 ' + width + ' ' + height);
  chart.textContent = '';

  function x(index, count) { return left + plotW * (slots - count + index) / (slots - 1); }
  function y(value) { return top + plotH * (1 - value / 100); }

  [0, 25, 50, 75, 100].forEach(function (tick) {
    chart.appendChild(svg('line', { 'class': tick === 0 ? 'baseline' : 'gridline', x1: left, x2: left + plotW, y1: y(tick), y2: y(tick) }));
    if (tick % 50 === 0) {
      chart.appendChild(svg('text', { 'class': 'axis-text', x: left - 6, y: y(tick) + 4, 'text-anchor': 'end' }, tick));
    }
  });
  [['2 min ago', 0, 'start'], ['1 min ago', 0.5, 'middle'], ['now', 1, 'end']].forEach(function (label) {
    chart.appendChild(svg('text', { 'class': 'axis-text', x: left + plotW * label[1], y: height - 6, 'text-anchor': label[2] }, label[0]));
  });

  chart.appendChild(svg('line', { 'class': 'threshold', x1: left, x2: left + plotW, y1: y(LIGHT_THRESHOLD), y2: y(LIGHT_THRESHOLD) }));
  chart.appendChild(svg('text', { 'class': 'threshold-text', x: left + 4, y: y(LIGHT_THRESHOLD) - 5 }, 'alarm above ' + LIGHT_THRESHOLD + ' %'));

  var count = history.length;
  if (!count) {
    chart.appendChild(svg('text', { 'class': 'empty-text', x: left + plotW / 2, y: top + plotH / 2 + 30, 'text-anchor': 'middle' }, 'No readings yet'));
    return;
  }
  var path = history.map(function (value, index) {
    return (index ? 'L' : 'M') + x(index, count).toFixed(1) + ' ' + y(value).toFixed(1);
  }).join(' ');
  chart.appendChild(svg('path', { 'class': 'line', d: path }));
  var lastX = x(count - 1, count), lastY = y(history[count - 1]);
  chart.appendChild(svg('circle', { 'class': 'end-dot', cx: lastX, cy: lastY, r: 4 }));
  chart.appendChild(svg('text', { 'class': 'axis-text', x: lastX + 8, y: lastY + 4 }, history[count - 1] + ' %'));

  chart.appendChild(svg('line', { 'class': 'cross', id: 'cross', x1: 0, x2: 0, y1: top, y2: top + plotH, visibility: 'hidden' }));
  chart.appendChild(svg('circle', { 'class': 'hover-dot', id: 'hover-dot', r: 5, visibility: 'hidden' }));
  chart.dataset.geometry = JSON.stringify({ left: left, plotW: plotW, top: top, plotH: plotH, slots: slots, width: width });
}

function chartHover(event) {
  var chart = $('chart');
  var count = lastHistory.length;
  var tooltip = $('tooltip');
  if (!count || !chart.dataset.geometry) { return; }
  var g = JSON.parse(chart.dataset.geometry);
  var box = chart.getBoundingClientRect();
  var px = (event.clientX - box.left) * g.width / box.width;
  var index = Math.round((px - g.left) / g.plotW * (g.slots - 1)) - (g.slots - count);
  if (index < 0 || index >= count) { chartLeave(); return; }
  var cx = g.left + g.plotW * (g.slots - count + index) / (g.slots - 1);
  var cy = g.top + g.plotH * (1 - lastHistory[index] / 100);
  var cross = $('cross'), dot = $('hover-dot');
  cross.setAttribute('x1', cx); cross.setAttribute('x2', cx); cross.setAttribute('visibility', 'visible');
  dot.setAttribute('cx', cx); dot.setAttribute('cy', cy); dot.setAttribute('visibility', 'visible');
  var secondsAgo = count - 1 - index;
  tooltip.textContent = '';
  tooltip.appendChild(el('b', '', lastHistory[index] + ' %'));
  tooltip.appendChild(document.createTextNode(' · ' + (secondsAgo ? secondsAgo + ' s ago' : 'now')));
  tooltip.hidden = false;
  var screenX = cx * box.width / g.width;
  var tipW = tooltip.offsetWidth;
  tooltip.style.left = Math.min(Math.max(0, screenX + 12), box.width - tipW) + 'px';
  if (screenX + 12 + tipW > box.width) { tooltip.style.left = Math.max(0, screenX - 12 - tipW) + 'px'; }
}

function chartLeave() {
  $('tooltip').hidden = true;
  ['cross', 'hover-dot'].forEach(function (id) { if ($(id)) { $(id).setAttribute('visibility', 'hidden'); } });
}

/* ------------------------------------------------------------ the Pi */
var SERVICE_NAMES = {
  gateway: 'Gateway program', mosquitto: 'MQTT broker', lighttpd: 'Web server',
  ssh: 'SSH', nftables: 'Firewall', 'systemd-timesyncd': 'Time sync'
};

function check(list, status, name, what) {
  var item = el('li');
  item.appendChild(icon(status));
  item.appendChild(el('span', '', name));
  item.appendChild(el('span', 'what', what));
  list.appendChild(item);
}

function fact(list, name, value) {
  list.appendChild(el('dt', '', name));
  list.appendChild(el('dd', '', value));
}

function meter(parent, name, value, max, unit, warnAt, critAt) {
  var row = el('div', 'meter-row');
  row.appendChild(el('span', 'name', name));
  var status = value === null || value === undefined ? '' : (value >= critAt ? 's-critical' : (value >= warnAt ? 's-warning' : ''));
  var bar = el('div', 'meter ' + status);
  var fill = el('span');
  fill.style.width = (value === null || value === undefined ? 0 : Math.min(100, 100 * value / max)) + '%';
  bar.appendChild(fill);
  row.appendChild(bar);
  var text = value === null || value === undefined ? '–' : value + ' ' + unit;
  if (status) { text += status === 's-critical' ? ' · too high' : ' · high'; }
  row.appendChild(el('span', 'figure', text));
  row.title = name + ': ' + text;
  parent.appendChild(row);
}

function renderSystem(sys, piNow) {
  var age = piNow - sys.time;
  $('hostname').textContent = sys.hostname || 'gateway';
  document.title = (sys.hostname || 'gateway') + ' status';
  $('sys-age').textContent = age > SYSTEM_STALE_S ? 'old: checked ' + ago(age) : 'checked ' + ago(age);

  var services = $('services');
  services.textContent = '';
  Object.keys(sys.services || {}).forEach(function (name) {
    var state = sys.services[name];
    check(services, state === 'active' ? 'good' : 'critical', SERVICE_NAMES[name] || name,
      state === 'active' ? 'running' : state);
  });

  var facts = $('facts');
  facts.textContent = '';
  var system = sys.system || {};
  var clock = sys.clock || {};
  fact(facts, 'Running for', duration(system.uptime_s));
  fact(facts, 'Clock', clock.ntp_synchronized ? 'set from network time' : 'no network time, running on the clock module');
  fact(facts, 'Clock module', clock.rtc
    ? 'present, differs from the system clock by ' + Math.abs(clock.rtc_offset_s) + ' s'
    : 'NOT found');
  if (sys.health) {
    fact(facts, 'Health check', (sys.health.ok ? 'passed' : 'FAILED') + ' at ' + sys.health.time.slice(11, 19) + ' — ' + sys.health.text.replace(/^HEALTH CHECK( CRITICAL)?: /, ''));
  } else {
    fact(facts, 'Health check', 'no result yet');
  }
  fact(facts, 'Power supply', system.throttled === null || system.throttled === undefined ? 'unknown'
    : (system.throttled === '0x0' ? 'fine' : 'low voltage was seen (code ' + system.throttled + ')'));
  fact(facts, 'Addresses', (sys.network || []).map(function (n) { return n.iface + ' ' + n.address; }).join(', ') || 'none');
  var audit = sys.audit || {};
  fact(facts, 'Audit log', audit.size_bytes === null || audit.size_bytes === undefined ? 'missing'
    : Math.round(audit.size_bytes / 1024) + ' kB today, ' + audit.archives + ' older file(s) kept');

  var security = $('security');
  security.textContent = '';
  var sec = sys.security || {};
  check(security, sec.firewall ? 'good' : 'critical', 'Firewall rules', sec.firewall ? 'loaded' : 'NOT loaded');
  check(security, sec.audit_append_only ? 'good' : 'critical', 'Audit log', sec.audit_append_only ? 'append-only' : 'can be changed');
  check(security, sec.ssh_password_login ? 'critical' : 'good', 'SSH password login', sec.ssh_password_login ? 'allowed' : 'off, keys only');
  check(security, sec.ssh_root_login ? 'critical' : 'good', 'SSH root login', sec.ssh_root_login ? 'allowed' : 'off');
  if (!sec.mqtt_tls) {
    check(security, 'critical', 'MQTT encryption', 'no certificate');
  } else if (sec.tls_days_left === null || sec.tls_days_left === undefined) {
    check(security, 'warning', 'MQTT encryption', 'certificate unreadable');
  } else {
    check(security, sec.tls_days_left < 0 ? 'critical' : (sec.tls_days_left < 30 ? 'warning' : 'good'), 'MQTT encryption',
      sec.tls_days_left < 0 ? 'certificate expired' : 'certificate valid ' + sec.tls_days_left + ' more days');
  }

  var meters = $('meters');
  meters.textContent = '';
  meter(meters, 'Processor', system.cpu_temp_c, 85, '°C', 70, 80);
  meter(meters, 'Memory', system.mem_used_pct, 100, '%', 80, 92);
  meter(meters, 'SD card', system.disk_used_pct, 100, '%', 80, 90);
  meter(meters, 'Load', system.load1, 4, '', 3, 4);
}

/* ------------------------------------------------------------ polling */
function showUnreachable(message) {
  failures += 1;
  if (failures < 2) { return; }
  document.body.classList.add('stale');
  $('live-dot').className = 'dot bad';
  $('live-text').textContent = 'Not connected';
  var banner = $('banner');
  banner.textContent = '';
  banner.appendChild(el('div', '', message));
  banner.hidden = false;
}

function pollState() {
  getJSON(STATE_URL).then(function (result) {
    failures = 0;
    renderState(result.data, result.piNow);
  }).catch(function () {
    showUnreachable('This page cannot read the live state from the Pi. Either the Pi is unreachable or the gateway program has never run since the Pi started.');
  });
}

function pollSystem() {
  getJSON(SYSTEM_URL).then(function (result) {
    renderSystem(result.data, result.piNow);
  }).catch(function () { $('sys-age').textContent = 'no data'; });
}

$('chart-wrap').addEventListener('pointermove', chartHover);
$('chart-wrap').addEventListener('pointerleave', chartLeave);
window.addEventListener('resize', function () { drawChart(lastHistory); });

pollState();
pollSystem();
setInterval(pollState, 2000);
setInterval(pollSystem, 10000);
