"""Capability-to-entity mapping for the STIPS hub (docs/INTERFACES.md (Part C) s3).

Pure Python with no Home Assistant imports, so it is unit-tested with the
standard library alone. Home Assistant platform modules translate the plain
strings here into their enums.

Entities are generated from the capability model the hub's REST API exposes,
never from a table of known devices: a capability the hub reports produces an
entity whether or not anyone has seen that device before (the brief's fourth
principle). A capability this integration cannot yet control (thermostat,
fan, analog output) still produces a read-only diagnostic sensor rather than
disappearing.

Values arrive already converted to display units by the hub (for example
21.5 for 21.50 degrees C). Actuator values are raw ZCL attribute values, and
the conversions to Home Assistant conventions live here, in one tested place:

* dimmer: ZCL CurrentLevel 0..254  <->  HA brightness 0..255
* cover:  percent open, as the hub reports and takes it (the hub inverts
          ZCL's "percent closed" itself)  ==  HA position, 100 = open
* tilt:   the same, for the slats
* colour: color_xy = x << 16 | y (0..65279 each), color_hs = hue << 8 | sat
          (0..254 each), color_temp in mireds
* lock:   ZCL LockState 1 = locked, 2 = unlocked
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

# --------------------------------------------------------------------------
# Platforms (Home Assistant component names)
# --------------------------------------------------------------------------

BINARY_SENSOR = "binary_sensor"
SENSOR = "sensor"
SWITCH = "switch"
LIGHT = "light"
COVER = "cover"
LOCK = "lock"
SIREN = "siren"
EVENT = "event"
BUTTON = "button"
CLIMATE = "climate"
FAN = "fan"
VALVE = "valve"

PLATFORMS = (BINARY_SENSOR, SENSOR, SWITCH, LIGHT, COVER, LOCK, SIREN, EVENT, BUTTON, CLIMATE, FAN, VALVE)


@dataclass(frozen=True)
class CapMap:
    """How one hub capability becomes (part of) a Home Assistant entity."""

    platform: str
    device_class: str | None = None
    unit: str | None = None           # HA unit; None keeps the hub's unit
    state_class: str | None = None    # "measurement" / "total_increasing"
    diagnostic: bool = False
    feature_of: str | None = None     # merged into this capability's entity


# Every capability name the hub can report (stips_cap_name in
# stips_capability.c). tests/test_model.py fails if the hub gains a name that
# is missing here, so a new capability cannot silently produce no entity.
CAPABILITIES: dict[str, CapMap] = {
    # binary sensors
    "motion": CapMap(BINARY_SENSOR, "motion"),
    "occupancy": CapMap(BINARY_SENSOR, "occupancy"),
    "contact": CapMap(BINARY_SENSOR, "opening"),
    "smoke": CapMap(BINARY_SENSOR, "smoke"),
    "gas": CapMap(BINARY_SENSOR, "gas"),
    "co": CapMap(BINARY_SENSOR, "carbon_monoxide"),
    "water_leak": CapMap(BINARY_SENSOR, "moisture"),
    "vibration": CapMap(BINARY_SENSOR, "vibration"),
    "tamper": CapMap(BINARY_SENSOR, "tamper", diagnostic=True),
    "alarm": CapMap(BINARY_SENSOR, "safety"),
    "low_battery": CapMap(BINARY_SENSOR, "battery", diagnostic=True),
    "presence": CapMap(BINARY_SENSOR, "presence"),
    # numeric sensors
    "temperature": CapMap(SENSOR, "temperature", None, "measurement"),
    "humidity": CapMap(SENSOR, "humidity", None, "measurement"),
    "illuminance": CapMap(SENSOR, "illuminance", None, "measurement"),
    "pressure": CapMap(SENSOR, "pressure", None, "measurement"),
    "flow": CapMap(SENSOR, "volume_flow_rate", None, "measurement"),
    "battery": CapMap(SENSOR, "battery", None, "measurement", diagnostic=True),
    "battery_voltage": CapMap(SENSOR, "voltage", None, "measurement", diagnostic=True),
    "voltage": CapMap(SENSOR, "voltage", None, "measurement"),
    "current": CapMap(SENSOR, "current", None, "measurement"),
    "power": CapMap(SENSOR, "power", None, "measurement"),
    "energy": CapMap(SENSOR, "energy", None, "total_increasing"),
    "co2": CapMap(SENSOR, "carbon_dioxide", None, "measurement"),
    "voc": CapMap(SENSOR, "volatile_organic_compounds_parts", None, "measurement"),
    "pm25": CapMap(SENSOR, "pm25", None, "measurement"),
    "analog_input": CapMap(SENSOR, None, None, "measurement"),
    # actuators
    "switch": CapMap(SWITCH, "switch"),
    "binary_output": CapMap(SWITCH, "switch"),
    "valve": CapMap(VALVE),
    "dimmer": CapMap(LIGHT),
    "color_temp": CapMap(LIGHT, feature_of="dimmer"),
    "color_xy": CapMap(LIGHT, feature_of="dimmer"),
    "color_hs": CapMap(LIGHT, feature_of="dimmer"),
    "lock": CapMap(LOCK),
    "cover": CapMap(COVER),
    "cover_tilt": CapMap(COVER, feature_of="cover"),
    "siren": CapMap(SIREN),
    # not yet controllable from HA: shown read-only rather than dropped
    "thermostat": CapMap(CLIMATE),
    "heating_setpoint": CapMap(CLIMATE, feature_of="thermostat"),
    "cooling_setpoint": CapMap(CLIMATE, feature_of="thermostat"),
    "hvac_mode": CapMap(CLIMATE, feature_of="thermostat"),
    "fan": CapMap(FAN),
    "analog_output": CapMap(SENSOR, None, None, "measurement", diagnostic=True),
    # events and controls
    "button": CapMap(EVENT),
    "scene": CapMap(EVENT),
    "identify": CapMap(BUTTON, "identify", diagnostic=True),
}

# Unknown to this version of the integration: still shown, read-only.
FALLBACK = CapMap(SENSOR, None, None, None, diagnostic=True)


@dataclass
class EntitySpec:
    """One entity to create for one device."""

    unique_id: str
    platform: str
    ieee: str
    endpoint: int
    capability: str                       # the entity's primary capability
    name: str
    device_class: str | None = None
    unit: str | None = None
    state_class: str | None = None
    diagnostic: bool = False
    features: list[str] = field(default_factory=list)   # merged capabilities


def _cap_map(name: str) -> CapMap:
    return CAPABILITIES.get(name, FALLBACK)


def _title(name: str) -> str:
    return name.replace("_", " ").capitalize()


def entities_for_device(device: dict[str, Any]) -> list[EntitySpec]:
    """Entity specs for a device as returned by GET /api/v1/devices/{ieee}.

    Rules, all per endpoint:

    * a switch and a dimmer on the same endpoint are one light, not a light
      and a switch (the On/Off cluster is the light's power);
    * colour capabilities are features of that light, never entities;
    * cover tilt is a feature of the cover;
    * everything else is one entity per capability.
    """
    ieee = device["ieee"]
    caps = device.get("capabilities", [])
    by_ep: dict[int, dict[str, dict[str, Any]]] = {}
    for cap in caps:
        if isinstance(cap, dict):
            by_ep.setdefault(int(cap.get("endpoint", 1)), {})[cap["id"]] = cap

    specs: list[EntitySpec] = []
    multi_ep = len(by_ep) > 1
    for ep in sorted(by_ep):
        present = by_ep[ep]
        light_here = "dimmer" in present
        for name in present:
            m = _cap_map(name)
            if m.feature_of is not None and m.feature_of in present:
                continue            # merged into its parent below
            if name == "switch" and light_here:
                continue            # the light's power, not its own entity
            platform = m.platform
            primary = name
            if platform == CLIMATE and m.feature_of is None and (
                "hvac_mode" not in present or not {"heating_setpoint", "cooling_setpoint"}.intersection(present)
            ):
                platform, m = SENSOR, CapMap(SENSOR, "temperature", None, "measurement")
            if m.feature_of is not None:
                # A colour or tilt capability without its parent: expose the
                # raw value read-only rather than inventing a light or cover.
                platform, m = SENSOR, FALLBACK
            features = [
                f for f in present
                if _cap_map(f).feature_of == primary
            ]
            if platform == LIGHT and "switch" in present:
                features.append("switch")
            label = _title(primary)
            if multi_ep:
                label = f"{label} {ep}"
            specs.append(
                EntitySpec(
                    unique_id=f"stips_{ieee}_{ep}_{primary}",
                    platform=platform,
                    ieee=ieee,
                    endpoint=ep,
                    capability=primary,
                    name=label,
                    device_class=m.device_class,
                    unit=m.unit,
                    state_class=m.state_class,
                    diagnostic=m.diagnostic,
                    features=sorted(features),
                )
            )
    # Diagnostics every device has: link quality and interview state.
    specs.append(EntitySpec(f"stips_{ieee}_lqi", SENSOR, ieee, 0, "_lqi",
                            "Link quality", None, None, "measurement", True))
    specs.append(EntitySpec(f"stips_{ieee}_rssi", SENSOR, ieee, 0, "_rssi",
                            "Signal strength", "signal_strength", "dBm", "measurement", True))
    specs.append(EntitySpec(f"stips_{ieee}_state", SENSOR, ieee, 0, "_state",
                            "Interview state", "enum", None, None, True))
    return specs


def find_capability(device: dict[str, Any], name: str, endpoint: int) -> dict[str, Any] | None:
    """The capability object for (name, endpoint), endpoint 0 meaning any."""
    for cap in device.get("capabilities", []):
        if isinstance(cap, dict) and cap.get("id") == name and (
            endpoint == 0 or int(cap.get("endpoint", 1)) == endpoint
        ):
            return cap
    return None


def capability_value(device: dict[str, Any], name: str, endpoint: int) -> Any:
    cap = find_capability(device, name, endpoint)
    return None if cap is None else cap.get("value")


def capability_unit(device: dict[str, Any], name: str, endpoint: int) -> str | None:
    cap = find_capability(device, name, endpoint)
    return None if cap is None else cap.get("unit")


# --------------------------------------------------------------------------
# Actuator conversions
# --------------------------------------------------------------------------

def level_to_brightness(level: Any) -> int | None:
    """ZCL CurrentLevel (0..254) to HA brightness (0..255)."""
    if not isinstance(level, (int, float)) or isinstance(level, bool):
        return None
    level = max(0, min(254, int(level)))
    return round(level * 255 / 254)


def brightness_to_level(brightness: int) -> int:
    """HA brightness (0..255) to ZCL level (1..254 when on).

    Level 0 is not used for "on at minimum": ZCL reserves the low end for
    off on many devices, so any non-zero brightness maps to at least 1.
    """
    brightness = max(0, min(255, int(brightness)))
    if brightness == 0:
        return 0
    return max(1, round(brightness * 254 / 255))


def cover_position(value: Any) -> int | None:
    """The hub's cover or tilt value is already percent open, as HA's is.

    (An earlier version inverted it here as well, so HA showed an open blind
    as closed and "open" closed it: the hub inverts ZCL's lift once, in
    stips_capability.c.)"""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    return max(0, min(100, int(value)))


def position_command(position: int) -> int:
    """HA position (100 = open) to the hub's command value (also percent open)."""
    return max(0, min(100, int(position)))


# --------------------------------------------------------------------------
# Colour (G-24)
# --------------------------------------------------------------------------

XY_MAX = 65279
HS_MAX = 254


def xy_unpack(value: Any) -> tuple[float, float] | None:
    """color_xy (x << 16 | y, ZCL units) to CIE 1931 (x, y) in 0..1."""
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        return None
    x, y = (value >> 16) & 0xFFFF, value & 0xFFFF
    return (round(x / 65536, 4), round(y / 65536, 4))


def xy_pack(x: float, y: float) -> int:
    xs = max(0, min(XY_MAX, round(float(x) * 65536)))
    ys = max(0, min(XY_MAX, round(float(y) * 65536)))
    return (xs << 16) | ys


def hs_unpack(value: Any) -> tuple[float, float] | None:
    """color_hs (hue << 8 | sat, 0..254 each) to HA (hue 0..360, sat 0..100)."""
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        return None
    hue, sat = (value >> 8) & 0xFF, value & 0xFF
    return (round(hue * 360 / HS_MAX, 1), round(sat * 100 / HS_MAX, 1))


def hs_pack(hue: float, sat: float) -> int:
    h = max(0, min(HS_MAX, round(float(hue) % 360 * HS_MAX / 360)))
    s = max(0, min(HS_MAX, round(float(sat) * HS_MAX / 100)))
    return (h << 8) | s


def mireds_to_kelvin(mireds: Any) -> int | None:
    if not isinstance(mireds, (int, float)) or isinstance(mireds, bool) or mireds <= 0:
        return None
    return round(1_000_000 / mireds)


def kelvin_to_mireds(kelvin: int) -> int:
    return max(1, min(65279, round(1_000_000 / max(1, int(kelvin)))))


# --------------------------------------------------------------------------
# Remote buttons and scenes (G-49)
# --------------------------------------------------------------------------

# A button press is the remote's ZCL command (On/Off: 0 off, 1 on, 2 toggle;
# Level Control: 1 move, 2 step, 3 stop and their with-On/Off forms 5, 6, 7).
BUTTON_EVENTS = {0: "off", 1: "on", 2: "toggle", 3: "stop", 5: "move", 6: "step", 7: "stop"}
BUTTON_EVENT_TYPES = sorted(set(BUTTON_EVENTS.values()) | {"press"})


def event_type(capability: str, value: Any) -> str | None:
    """The HA event type for one press. A scene recall names its scene."""
    if not isinstance(value, int) or isinstance(value, bool):
        return None
    if capability == "scene":
        return f"scene_{value}"
    return BUTTON_EVENTS.get(value, "press")


SCENE_EVENT_TYPES = [f"scene_{i}" for i in range(0, 16)]


LOCK_LOCKED = 1
LOCK_UNLOCKED = 2


def lock_is_locked(value: Any) -> bool | None:
    """ZCL LockState: 0 not fully locked, 1 locked, 2 unlocked."""
    if value == LOCK_LOCKED:
        return True
    if value in (0, LOCK_UNLOCKED):
        return False
    return None


# --------------------------------------------------------------------------
# Alarm panel
# --------------------------------------------------------------------------

_ARMED_BY_MODE = {
    "home": "armed_home",
    "away": "armed_away",
    "night": "armed_night",
}

# HA service -> hub security mode (PUT /security/mode).
SERVICE_MODE = {
    "disarm": "disarmed",
    "arm_home": "home",
    "arm_away": "away",
    "arm_night": "night",
    "arm_custom_bypass": "custom_1",
}


def alarm_state_to_ha(state: str | None, mode: str | None) -> str | None:
    """Hub alarm state + mode to an HA alarm_control_panel state.

    The hub's pre-alarm (warning before the siren) has no HA equivalent; it
    is shown as "pending" because the user can still disarm, which is what
    "pending" tells them.
    """
    if state == "disarmed":
        return "disarmed"
    if state == "arming":
        return "arming"
    if state in ("pending", "pre_alarm"):
        return "pending"
    if state == "triggered":
        return "triggered"
    if state == "armed":
        if mode in _ARMED_BY_MODE:
            return _ARMED_BY_MODE[mode]
        if mode is not None and mode.startswith("custom"):
            return "armed_custom_bypass"
    return None


# --------------------------------------------------------------------------
# Availability
# --------------------------------------------------------------------------

_AVAILABLE_STATES = frozenset({"ready", "degraded", "interviewing", "joined", "rejoining"})


def device_available(device: dict[str, Any]) -> bool:
    """A stale value in a security system is worse than a missing one
    (INTERFACES.md (Part C) s6): offline, removing and error are unavailable."""
    return device.get("state") in _AVAILABLE_STATES


def device_info(device: dict[str, Any], hub_id: str) -> dict[str, Any]:
    """Device-registry fields (INTERFACES.md (Part C) s4) as a plain dict."""
    zone = device.get("zone")
    info: dict[str, Any] = {
        "identifiers": {("stips_hub", device["ieee"])},
        "name": device.get("name") or device["ieee"],
        "manufacturer": device.get("manufacturer") or None,
        "model": device.get("model") or None,
        "via_device": ("stips_hub", hub_id),
    }
    room = device.get("room")
    if isinstance(room, dict) and room.get("name"):
        info["suggested_area"] = room["name"]          # G-41: rooms are areas
    elif isinstance(zone, dict) and zone.get("name"):
        info["suggested_area"] = zone["name"]
    # What the device reports about itself (Basic cluster), once the hub read it.
    fw = device.get("firmware")
    if isinstance(fw, dict):
        sw = fw.get("sw_build") or (
            str(fw["app_version"]) if fw.get("app_version") is not None else None)
        if sw:
            info["sw_version"] = sw
        if fw.get("hw_version") is not None:
            info["hw_version"] = str(fw["hw_version"])
    return info


def all_capability_names() -> Iterable[str]:
    return CAPABILITIES.keys()
