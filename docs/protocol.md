Honestly, I think we're just gonna follow the suggested names from the build guide:

Topic                   Who Writes      Who reads
site/gateway-01/status  gateway         operator
site/gateway-01/alarm   gateway         operator
site/gateway-01/cmd     operator        gateway
site/node-01/health     ESP8266         operator
```

The gateway publishes compact JSON on the status topic:

```json
{"type":"STAT","counter":120,"door":0,"light":12,"relay":1,"state":"OK"}
```

It publishes alarms as JSON on the alarm topic:

```json
{"type":"ALRM","counter":121,"reason":"DOOR"}
```

To command the relay, publish JSON to the command topic. The gateway accepts
only `{"relay":0}` or `{"relay":1}`, validates it, and forwards the
corresponding checksummed `$CMD` message to the Pico:

```sh
mosquitto_pub -h localhost -t site/gateway-01/cmd -m '{"relay":1}'
```

The gateway audit log uses one plain-text line per event:

```text
time source event detail
```

For example:

```text
2026-11-13T01:10:00+0100 pico STAT $STAT,120,DOOR=0,LIGHT=012,RELAY=1,STATE=OK*67
2026-11-13T01:10:01+0100 mqtt CMD_ACCEPTED topic=site/gateway-01/cmd body=CMD,0,RELAY=1
```



## Additions in gateway version 2.0 (16 Nov 2026)

Nothing above has changed. The gateway now also does the following.

**More messages on the alarm topic.** Besides Pico alarms, the gateway
publishes two more kinds of JSON on `site/gateway-01/alarm`:

```json
{"type":"BOOT","counter":0,"cause":"WDT"}
```

The Pico has (re)started. `cause` is `POWER`, `WDT` (its watchdog restarted
it) or `OTHER`.

```json
{"type":"ALRM","source":"gateway","reason":"PICO_LINK_LOST"}
```

The gateway itself has heard nothing valid from the Pico for 3 seconds
(cable pulled, Pico without power). Pico alarms have no `source` field.

**The heartbeat tells the truth about the network.** `NET=OK` is sent only
while the gateway is connected to the MQTT broker and the Pi has an uplink
(a default route). Otherwise it sends `NET=DOWN`, and the Pico shows amber.

**Stored ("retained") commands are refused.** A command is acted on only
when it arrives live. An old copy that the broker hands out again after a
reconnect is logged as `CMD_REJECTED reason=retained`.

**The gateway reads the node's health.** It subscribes to
`site/node-01/health` to show the node on the status page and to log
`NODE_ONLINE` / `NODE_OFFLINE`. It never writes to that topic.

**After Phase 9 the broker has two doors.**

| Door | Who | How they prove who they are |
|---|---|---|
| `127.0.0.1:1883` | the gateway program only | user name + password |
| `<Pi address>:8883` | operator laptop, ESP8266 node | TLS + client certificate; the certificate's name (CN) is the user name |

| Topic | gateway | operator | node-01 |
|---|---|---|---|
| `site/gateway-01/status` | write | read | – |
| `site/gateway-01/alarm` | write | read | – |
| `site/gateway-01/cmd` | read | write | – |
| `site/node-01/health` | read | read | write |

From the laptop, in the folder with the certificates:

```sh
mosquitto_sub -h 192.168.3.2 -p 8883 --cafile ca.crt --cert operator.crt --key operator.key -t 'site/#' -v
mosquitto_pub -h 192.168.3.2 -p 8883 --cafile ca.crt --cert operator.crt --key operator.key -t site/gateway-01/cmd -m '{"relay":1}'
```

**Audit log lines.** Same format (`time source event detail`). New events:
`LINK_UP`, `LINK_LOST`, `BOOT`, `ACK`, `CMD_TIMEOUT`, `SEQ_GAP`, `NET_STATE`,
`NODE_ONLINE`, `NODE_OFFLINE`, `DISCONNECTED`. Routine lines are now written
once a minute instead of every second (`gateway HEARTBEAT sent=...`, and a
`pico STAT` line); every change of door, relay or state is still logged at
once.
