# Setup and transport

STIPS HUB is a local-push Home Assistant integration. Home Assistant connects
to the hub's REST and WebSocket API. It does not connect through MQTT, and it
continues to work when the STIPS backend is unavailable.

## Pairing

The hub advertises `_stips._tcp` over zeroconf. Select the discovered hub to
start setup, or add **STIPS HUB** from **Settings > Devices & services** and
enter the hub address manually. Pair with the code printed on the hub label.
The code is exchanged for a bearer token and is not stored by Home Assistant.
HTTPS certificate identity is pinned during pairing.

Bench/development firmware configured with `CONFIG_STIPS_OWNER_ACCOUNT` uses
`name:password` in the pairing field instead of a label code. That grants the
owner token. Changing the account password revokes it.

## HTTP and HTTPS

- HTTPS/WSS on port 443 is the production default. The certificate fingerprint
  learned at pairing is checked on every connection.
- HTTP/WS on port 80 is for isolated development networks only. The token,
  commands, and household data are unencrypted. Disable **Use HTTPS** when
  adding a development hub manually.

Zeroconf uses the hub's advertised transport and port. A changed discovery
record cannot silently downgrade an existing config entry from HTTPS to HTTP.
Remove and re-add the entry to intentionally change transport.

## Wi-Fi reset and recovery

Change Wi-Fi from **Hub > Wi-Fi > Wi-Fi settings** in the hub web app. Saving
credentials or resetting station Wi-Fi restarts the hub and briefly marks its
entities unavailable. A Wi-Fi-only reset preserves Zigbee pairing, devices,
automations, security settings, and local accounts.

After reset, connect to the hub setup hotspot and open
`http://192.168.4.1/`, or use the configured BLE provisioning path. Rejoin the
hub and Home Assistant to networks that can reach one another and allow mDNS.
The integration follows the same hub ID when its address changes. A factory
reset or changed certificate identity can require pairing again.

## Connection model

The hub supports four simultaneous local API sessions shared by the app,
browser, and Home Assistant. Home Assistant holds one WebSocket event stream;
commands and reads use calls over that stream when available. REST is used for
pairing and the initial state snapshot. Commands are not resent after an
ambiguous dropped connection; pushed state shows whether the hub applied one.

## Entities

The integration maps discovered capabilities to Home Assistant entities:
alarm panel, binary sensors, sensors, switches, valves, lights, covers, locks,
sirens, identify buttons, button/scene events, climate, and fans. Unknown
capabilities remain visible as read-only sensors. Security events are emitted
on the Home Assistant event bus as `stips_security_event`.


Hub automation notices appear on the Home Assistant event bus as `stips_automation_notice` with `hub_id`, `rule`, `text`, `severity`, `seq`, and `ts`. Notifications stay local to the hub unless a Home Assistant automation handles this event.
