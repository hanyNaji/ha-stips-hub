"""Binary sensors: motion, contact, smoke, gas, CO, leak, tamper..."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import StipsConfigEntry, model
from .entity import StipsDeviceEntity, setup_platform


class StipsBinarySensor(StipsDeviceEntity, BinarySensorEntity):
    def __init__(self, hub, spec) -> None:
        super().__init__(hub, spec)
        try:
            self._attr_device_class = BinarySensorDeviceClass(spec.device_class)
        except ValueError:
            self._attr_device_class = None

    @property
    def is_on(self) -> bool | None:
        v = self.value()
        return v if isinstance(v, bool) else None


async def async_setup_entry(hass: HomeAssistant, entry: StipsConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    entry.async_on_unload(setup_platform(hass, entry.runtime_data, model.BINARY_SENSOR,
                                         StipsBinarySensor, async_add_entities))
