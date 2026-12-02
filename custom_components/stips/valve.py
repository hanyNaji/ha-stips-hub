"""Owner-classified standard On/Off valves; state follows reported OnOff."""
from __future__ import annotations
from homeassistant.components.valve import ValveEntity, ValveEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from . import StipsConfigEntry, model
from .entity import StipsDeviceEntity, setup_platform


class StipsValve(StipsDeviceEntity, ValveEntity):
    _attr_reports_position = False
    _attr_supported_features = ValveEntityFeature.OPEN | ValveEntityFeature.CLOSE

    @property
    def is_closed(self) -> bool | None:
        value = self.value()
        return None if value is None else not bool(value)

    async def async_open_valve(self) -> None:
        await self.command("valve", 1)

    async def async_close_valve(self) -> None:
        await self.command("valve", 0)


async def async_setup_entry(hass: HomeAssistant, entry: StipsConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    entry.async_on_unload(setup_platform(hass, entry.runtime_data, model.VALVE,
                                         StipsValve, async_add_entities))
