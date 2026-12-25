"""The integration's view of the hub, kept current from REST and the stream.

Pure Python, no Home Assistant imports. The hub runtime (hub.py) feeds it a
REST snapshot and then every WebSocket message; entities read from it.

Correctness rules (docs/INTERFACES.md (Part C) s6, INTERFACES.md (Part A) s6):

* Every event carries a monotonic sequence number. An event at or below the
  last applied one is a duplicate (a replay after reconnecting) and ignored.
* After a reconnect the runtime asks for events after the last applied
  sequence number. If the hub has already overwritten some of them it says
  so ({"type":"resync"}), and apply() returns RESYNC: the only correct
  response is a fresh REST snapshot, never carrying on with stale state.
* A snapshot records the hub's newest sequence number at the time, so no
  event is applied twice and none is skipped across the snapshot.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

RESYNC = "resync"


@dataclass
class Change:
    """What an applied message changed, for notifying entities."""

    devices: set[str] = field(default_factory=set)   # IEEEs
    alarm: bool = False
    network: bool = False
    security_event: dict[str, Any] | None = None
    automation_notice: dict[str, Any] | None = None     # to fire on the HA bus


class HubState:
    def __init__(self) -> None:
        self.devices: dict[str, dict[str, Any]] = {}
        self.alarm: dict[str, Any] = {}
        self.network: dict[str, Any] = {}
        self.last_seq: int = 0
        self.snapshot_taken: bool = False

    # ---------------------------------------------------------------- snapshot

    def load_snapshot(
        self,
        devices: list[dict[str, Any]],
        alarm: dict[str, Any] | None,
        network: dict[str, Any] | None,
        newest_seq: int,
    ) -> Change:
        """Replace everything with a REST snapshot taken at `newest_seq`."""
        change = Change()
        fresh = {d["ieee"]: copy.deepcopy(d) for d in devices if "ieee" in d}
        # A REST snapshot is not a press. Preserve local counters by identity,
        # even if the endpoint ordering changed during the interview.
        for ieee, device in fresh.items():
            previous = self.devices.get(ieee, {})
            counts = {(c.get("endpoint", 1), c.get("id")): c.get("_presses", 0)
                      for c in previous.get("capabilities", []) if isinstance(c, dict)
                      and c.get("kind") == "event"}
            for cap in device.get("capabilities", []):
                if isinstance(cap, dict) and cap.get("kind") == "event":
                    cap["_presses"] = counts.get((cap.get("endpoint", 1), cap.get("id")), 0)
        change.devices = set(fresh) | set(self.devices)
        self.devices = fresh
        self.alarm = copy.deepcopy(alarm) if alarm else {}
        self.network = copy.deepcopy(network) if network else {}
        self.last_seq = max(0, int(newest_seq))
        self.snapshot_taken = True
        change.alarm = True
        change.network = True
        return change

    # ------------------------------------------------------------------ events

    def apply(self, msg: dict[str, Any]) -> Change | str | None:
        """Apply one stream message. Returns a Change, RESYNC, or None when
        the message changes nothing (a duplicate or an unknown type)."""
        mtype = msg.get("type")
        if mtype == "resync":
            return RESYNC
        seq = msg.get("seq")
        if not isinstance(seq, int) or isinstance(seq, bool):
            return None                      # control messages carry no seq
        if seq <= self.last_seq:
            return None                      # duplicate after a replay
        self.last_seq = seq

        handler = getattr(self, f"_on_{mtype}", None)
        if handler is None:
            return None                      # clients ignore unknown types
        return handler(msg)

    def _on_capability(self, msg: dict[str, Any]) -> Change | None:
        dev = self.devices.get(msg.get("device", ""))
        if dev is None:
            return None                      # a device we have not seen: the
                                             # next snapshot will include it
        name = msg.get("capability")
        endpoint = msg.get("endpoint", 1)
        for cap in dev.get("capabilities", []):
            if isinstance(cap, dict) and cap.get("id") == name and cap.get("endpoint", 1) == endpoint:
                cap["value"] = msg.get("value")
                if cap.get("kind") == "event":
                    # A press is momentary: count it, so the same value twice
                    # (two toggles) is still two presses for event.py.
                    cap["_presses"] = int(cap.get("_presses", 0)) + 1
                if "unit" in msg:
                    cap["unit"] = msg["unit"]
                return Change(devices={dev["ieee"]})
        return None

    def _on_device_state(self, msg: dict[str, Any]) -> Change | str | None:
        dev = self.devices.get(msg.get("device", ""))
        if dev is None:
            return RESYNC
        status = msg.get("state")
        heartbeat = msg.get("heard") is True and status == dev.get("state")
        if status == "joined" or (status in ("ready", "degraded") and not heartbeat):
            return RESYNC
        if "state" in msg:
            dev["state"] = msg["state"]
        power = dev.setdefault("power", {})
        if "battery" in msg:
            power["percent"] = msg["battery"]
        if "battery_low" in msg:
            power["low"] = msg["battery_low"]
        return Change(devices={dev["ieee"]})

    def _on_config_changed(self, msg: dict[str, Any]) -> str | None:
        return RESYNC if msg.get("resource") == "device" else None

    def _on_alarm_state(self, msg: dict[str, Any]) -> Change:
        self.alarm["state"] = msg.get("to")
        return Change(alarm=True)

    def _on_mode_change(self, msg: dict[str, Any]) -> Change:
        self.alarm["mode"] = msg.get("mode")
        return Change(alarm=True)

    def _on_network_health(self, msg: dict[str, Any]) -> Change:
        for key in ("health", "factors", "jamming_confidence"):
            if key in msg:
                self.network[key] = msg[key]
        return Change(network=True)

    def _on_automation_notice(self, msg: dict[str, Any]) -> Change:
        return Change(automation_notice={k: v for k, v in msg.items() if k != "type"})

    def _on_security_event(self, msg: dict[str, Any]) -> Change:
        event = {k: v for k, v in msg.items() if k != "type"}
        return Change(security_event=event)
