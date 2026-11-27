#!/bin/bash
# End-to-end test of the gateway on the Pi, with a pretend Pico.
#
#   sudo ./tools/test_with_sim.sh                 (before Phase 9: plain MQTT)
#   sudo TEST_CERTS=/root/testcerts ./tools/test_with_sim.sh   (after Phase 9)
#
# TEST_CERTS must hold ca.crt, operator.crt/.key and node-01.crt/.key.
# They are only needed for the test; delete them from the Pi afterwards.
#
# The real serial port is left alone: for the test the gateway service is
# pointed at tools/pico_sim.py, and put back at the end. Every step prints
# PASS or FAIL. Test events are marked in the audit log (TEST_START/TEST_END).
set -u

HERE=$(cd "$(dirname "$0")" && pwd)
AUDIT=/var/log/gateway/audit.log
STATE=/run/gateway/state.json
PORT=/run/pico-sim-port
FIFO=/run/pico-sim-cmd
DROPIN=/run/systemd/system/gateway.service.d
MQTT_OUT=$(mktemp)
SIM_OUT=$(mktemp)
SNAP=${SNAP_DIR:-}
pass=0; fail=0

if [ -n "${TEST_CERTS:-}" ]; then
    OPERATOR=(-h localhost -p 8883 --cafile "$TEST_CERTS/ca.crt" --cert "$TEST_CERTS/operator.crt" --key "$TEST_CERTS/operator.key")
    NODE=(-h localhost -p 8883 --cafile "$TEST_CERTS/ca.crt" --cert "$TEST_CERTS/node-01.crt" --key "$TEST_CERTS/node-01.key")
else
    OPERATOR=(-h localhost -p 1883)
    NODE=(-h localhost -p 1883)
fi

mark() { echo "$(date +%Y-%m-%dT%H:%M:%S%z) test $1 ${2:--}" >> "$AUDIT"; }
check() {   # check "what" "pattern" [file]
    local text
    if [ -n "${3:-}" ]; then text=$(cat "$3"); else text=$(sed -n "${START_LINE},\$p" "$AUDIT"); fi
    if echo "$text" | grep -a -q -E -- "$2"; then
        echo "PASS  $1"; pass=$((pass + 1))
    else
        echo "FAIL  $1   (looked for: $2)"; fail=$((fail + 1))
    fi
}
state_has() {   # state_has "what" "pattern"
    if grep -q -E -- "$2" "$STATE"; then echo "PASS  $1"; pass=$((pass + 1));
    else echo "FAIL  $1   (state file lacks: $2)"; fail=$((fail + 1)); fi
}
sim() { echo "$1" >&3; }
snap() { [ -n "$SNAP" ] && cp "$STATE" "$SNAP/state_$1.json"; return 0; }

cleanup() {
    exec 3>&- 2>/dev/null
    [ -n "${SIM_PID:-}" ] && kill "$SIM_PID" 2>/dev/null
    [ -n "${SUB_PID:-}" ] && kill "$SUB_PID" 2>/dev/null
    rm -rf "$DROPIN" /run/pico-sim.env "$FIFO" "$PORT" "$MQTT_OUT" "$SIM_OUT"
    systemctl daemon-reload
    systemctl start mosquitto
    systemctl restart gateway
    mark TEST_END "gateway back on the real serial port"
}
trap cleanup EXIT

START_LINE=$(( $(wc -l < "$AUDIT") + 1 ))
mark TEST_START "pretend Pico on $PORT"

# --- start the pretend Pico and point the gateway at it
rm -f "$FIFO"; mkfifo "$FIFO"
python3 "$HERE/pico_sim.py" --link "$PORT" < "$FIFO" > "$SIM_OUT" &
SIM_PID=$!
exec 3> "$FIFO"
sleep 1
mkdir -p "$DROPIN"
echo "GATEWAY_SERIAL_PORT=$PORT" > /run/pico-sim.env
printf '[Service]\nEnvironmentFile=/run/pico-sim.env\n' > "$DROPIN/sim.conf"
systemctl daemon-reload
systemctl restart gateway
mosquitto_sub "${OPERATOR[@]}" -t 'site/#' -v > "$MQTT_OUT" 2>&1 &
SUB_PID=$!
sleep 4

echo "--- 1. normal running"
check "gateway started on the pretend port" "gateway STARTED .*serial=$PORT"
check "link to the Pico comes up" "pico LINK_UP"
check "status is logged" "pico STAT .*STATE=OK"
state_has "state file: link up, state OK" '"link":true.*"state":"OK"'
check "status published on MQTT" 'site/gateway-01/status \{"type":"STAT".*"state":"OK"\}' "$MQTT_OUT"
snap ok

echo "--- 2. tamper alarms"
sim "door 1"; sleep 2
check "door alarm logged" 'pico ALARM \$ALRM,[0-9]+,DOOR'
check "door alarm on MQTT" 'site/gateway-01/alarm \{"type":"ALRM","counter":[0-9]+,"reason":"DOOR"\}' "$MQTT_OUT"
state_has "state file shows ALARM" '"door":1.*"state":"ALARM"'
sim "light 85"; sleep 3; snap alarm
sim "door 0"; sim "light 10"; sleep 2
check "alarm cleared" 'pico ALARM \$ALRM,[0-9]+,CLEAR'
sim "light 85"; sleep 2
check "light alarm logged" 'pico ALARM \$ALRM,[0-9]+,LIGHT'
sim "light 12"; sleep 2

echo "--- 3. lock commands"
mosquitto_pub "${OPERATOR[@]}" -t site/gateway-01/cmd -m '{"relay":1}'; sleep 1.5
check "valid command accepted" 'mqtt CMD_ACCEPTED .*RELAY=1'
check "Pico answered OK" 'pico ACK \$ACK,[0-9]+,OK\*.. known_command=yes'
check "relay reported on" 'pico STAT .*RELAY=1'
state_has "state file: last command OK" '"relay":1,"time":[0-9]+,"result":"OK"'
snap unlocked
sleep 3.5
state_has "relay switched itself off again after 3 s" '"relay":0,"state":"OK"'
before=$(sed -n "${START_LINE},\$p" "$AUDIT" | grep -a -c CMD_REJECTED)
for bad in '{"relay":2}' '{"relay":true}' '{"relay":1,"x":1}' 'garbage' '{"relay":"1"}' ''; do
    mosquitto_pub "${OPERATOR[@]}" -t site/gateway-01/cmd -m "$bad"
done
sleep 1.5
after=$(sed -n "${START_LINE},\$p" "$AUDIT" | grep -a -c CMD_REJECTED)
if [ $((after - before)) -ge 6 ]; then echo "PASS  6 bad commands rejected ($((after - before)) rejections logged)"; pass=$((pass + 1));
else echo "FAIL  bad commands: only $((after - before)) rejections"; fail=$((fail + 1)); fi
accepted=$(sed -n "${START_LINE},\$p" "$AUDIT" | grep -a -c CMD_ACCEPTED)
if [ "$accepted" -eq 1 ]; then echo "PASS  only the one valid command reached the Pico"; pass=$((pass + 1));
else echo "FAIL  expected 1 accepted command, found $accepted"; fail=$((fail + 1)); fi
# a command stored in the broker ("retained") is delivered again to every
# new connection; the gateway must refuse that old copy (checked in step 6)
mosquitto_pub "${OPERATOR[@]}" -t site/gateway-01/cmd -r -m '{"relay":0}'; sleep 1

echo "--- 4. damaged and lost serial messages"
sim "bad"; sim "long"; sleep 1; sim "skip"; sleep 2
check "wrong checksum rejected" 'pico MESSAGE_REJECTED reason=CHECKSUM_OR_FORMAT'
check "too long line rejected" 'pico MESSAGE_REJECTED reason=TOO_LONG'
check "missing messages noticed" 'pico SEQ_GAP .*missed=3'

echo "--- 5. Pico goes silent (cable pulled) and comes back"
sim "quiet 6"; sleep 5
check "gateway notices the silence" 'pico LINK_LOST'
check "link-lost alarm on MQTT" 'site/gateway-01/alarm \{"type":"ALRM","source":"gateway","reason":"PICO_LINK_LOST"\}' "$MQTT_OUT"
snap silent
sleep 3
n=$(sed -n "${START_LINE},\$p" "$AUDIT" | grep -a -c 'pico LINK_UP')
if [ "$n" -ge 2 ]; then echo "PASS  link comes back"; pass=$((pass + 1)); else echo "FAIL  link did not come back"; fail=$((fail + 1)); fi

echo "--- 6. broker stops: heartbeat must go on, with NET=DOWN"
kill "$SUB_PID" 2>/dev/null
systemctl stop mosquitto; sleep 4
check "gateway reports NET=DOWN" 'gateway NET_STATE NET=DOWN reason=mqtt'
check "Pico shows NETDOWN (so heartbeats still arrive)" 'pico STAT .*STATE=NETDOWN'
if systemctl is-active --quiet gateway; then echo "PASS  gateway keeps running without the broker"; pass=$((pass + 1)); else echo "FAIL  gateway stopped with the broker"; fail=$((fail + 1)); fi
systemctl start mosquitto; sleep 9
check "network back to OK" 'gateway NET_STATE NET=OK'
check "old stored command refused after reconnecting" 'mqtt CMD_REJECTED reason=retained'
mosquitto_pub "${OPERATOR[@]}" -t site/gateway-01/cmd -r -n          # remove the stored command
mosquitto_sub "${OPERATOR[@]}" -t 'site/#' -v >> "$MQTT_OUT" 2>&1 &
SUB_PID=$!
sleep 1

echo "--- 7. Wi-Fi node health"
mosquitto_pub "${NODE[@]}" -t site/node-01/health -m '{"node":"node-01","online":true,"uptime_s":120,"rssi":-58,"free_heap":30000,"reconnects":0}'; sleep 1.5
check "node online logged" 'node NODE_ONLINE'
state_has "state file has node data" '"node":\{"online":true,"uptime_s":120,"rssi":-58'
mosquitto_pub "${NODE[@]}" -t site/node-01/health -m '{"node":"node-01","online":false}'; sleep 1.5
check "node offline logged" 'node NODE_OFFLINE'

echo "--- 8. gateway crash and hang: systemd must bring it back"
r0=$(systemctl show -p NRestarts --value gateway)
kill -9 "$(systemctl show -p MainPID --value gateway)"; sleep 7
r1=$(systemctl show -p NRestarts --value gateway)
if [ "$r1" -gt "$r0" ] && systemctl is-active --quiet gateway; then echo "PASS  restarted after a crash (restarts $r0 -> $r1)"; pass=$((pass + 1)); else echo "FAIL  no restart after crash"; fail=$((fail + 1)); fi
kill -STOP "$(systemctl show -p MainPID --value gateway)"; sleep 24
r2=$(systemctl show -p NRestarts --value gateway)
if [ "$r2" -gt "$r1" ] && systemctl is-active --quiet gateway; then echo "PASS  restarted after a hang (watchdog, restarts $r1 -> $r2)"; pass=$((pass + 1)); else echo "FAIL  hang not detected"; fail=$((fail + 1)); fi
# the Pico's own "LINK" alarm cannot arrive while the gateway is down, so
# look at the pretend Pico itself: it must have gone to SAFE and come back
check "Pico went to safe mode during the hang (relay forced off)" 'sim: SAFE' "$SIM_OUT"
check "Pico left safe mode when the heartbeat came back" 'sim: heartbeat is back' "$SIM_OUT"
sleep 2
state_has "back to normal after the restarts" '"link":true.*"state":"OK"'

echo "--- 9. Pico restarts by watchdog"
sim "wdt"; sleep 2
check "Pico boot with cause logged" 'pico BOOT \$BOOT,0,CAUSE=WDT'
check "boot published on MQTT" 'site/gateway-01/alarm \{"type":"BOOT","counter":0,"cause":"WDT"\}' "$MQTT_OUT"
snap final

echo
echo "RESULT: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
