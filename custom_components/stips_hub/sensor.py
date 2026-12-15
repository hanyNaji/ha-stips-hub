"""Sensors: measurements, plus read-only views of anything not yet
controllable, plus per-device link quality and interview state."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import StipsConfigEntry, model
from .entity import StipsDeviceEntity, setup_platform

INTERVIEW_STATES = ["joined", "interviewing", "ready", "degraded", "offline",
                    "rejoining", "removing", "error"]


class StipsSensor(StipsDeviceEntity, SensorEntity):
    def __init__(self, hub, spec) -> None:
        super().__init__(hub, spec)
        try:
            self._attr_device_class = (SensorDeviceClass(spec.device_class)
                                       if spec.device_class else None)
        except ValueError:
            self._attr_device_class = None
        try:
            self._attr_state_class = (SensorStateClass(spec.state_class)
                                      if spec.state_class else None)
        except ValueError:
            self._attr_state_class = None
        if spec.capability == "_state":
            self._attr_options = INTERVIEW_STATES

    @property
    def available(self) -> bool:
        # Link quality and interview state stay visible for an offline
        # device: that is exactly when the user needs them.
        if self.spec.capability in ("_lqi", "_rssi", "_state"):
            return self.hub.connected and self.device is not None
        return super().available

    @property
    def native_value(self) -> Any:
        dev = self.device
        if dev is None:
            return None
        if self.spec.capability == "_lqi":
            return (dev.get("link") or {}).get("quality")
        if self.spec.capability == "_rssi":
            value = (dev.get("link") or {}).get("rssi")
            return value if isinstance(value, (int, float)) and not isinstance(value, bool) and -128 < value < 0 else None
        if self.spec.capability == "_state":
            state = dev.get("state")
            return state if state in INTERVIEW_STATES else None
        v = self.value()
        if isinstance(v, bool):
            return int(v)
        return v

    @property
    def native_unit_of_measurement(self) -> str | None:
        dev = self.device
        if self.spec.capability == "_rssi":
            return "dBm"
        if dev is None or self.spec.capability.startswith("_"):
            return None
        return model.capability_unit(dev, self.spec.capability, self.spec.endpoint)


async def async_setup_entry(hass: HomeAssistant, entry: StipsConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    entry.async_on_unload(setup_platform(hass, entry.runtime_data, model.SENSOR,
                                         StipsSensor, async_add_entities))
