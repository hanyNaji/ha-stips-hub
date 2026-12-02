"""Switches: On/Off outputs that are not a light's power."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import StipsConfigEntry, model
from .entity import StipsDeviceEntity, setup_platform


class StipsSwitch(StipsDeviceEntity, SwitchEntity):
    @property
    def is_on(self) -> bool | None:
        v = self.value()
        if isinstance(v, bool):
            return v
        return None if v is None else bool(v)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.command(self.spec.capability, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.command(self.spec.capability, False)


async def async_setup_entry(hass: HomeAssistant, entry: StipsConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    entry.async_on_unload(setup_platform(hass, entry.runtime_data, model.SWITCH,
                                         StipsSwitch, async_add_entities))
