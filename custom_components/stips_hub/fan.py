"""Standard Zigbee FanMode controls with named speed/preset modes."""
from __future__ import annotations
from typing import Any
from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from . import StipsConfigEntry, model
from .entity import StipsDeviceEntity, setup_platform

MODES = {"low": 1, "medium": 2, "high": 3, "on": 4, "auto": 5, "smart": 6}


class StipsFan(StipsDeviceEntity, FanEntity):
    _attr_supported_features = (FanEntityFeature.TURN_ON | FanEntityFeature.TURN_OFF |
                                FanEntityFeature.PRESET_MODE)
    _attr_preset_modes = list(MODES)

    @property
    def is_on(self) -> bool | None:
        v = self.value()
        return None if v is None else v != 0

    @property
    def preset_mode(self) -> str | None:
        return next((name for name, value in MODES.items() if value == self.value()), None)

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        if preset_mode not in MODES: raise ServiceValidationError("Unknown fan preset")
        await self.command("fan", MODES[preset_mode])

    async def async_turn_on(self, percentage: int | None = None,
                            preset_mode: str | None = None, **kwargs: Any) -> None:
        await self.async_set_preset_mode(preset_mode or "on")

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.command("fan", 0)


async def async_setup_entry(hass: HomeAssistant, entry: StipsConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    entry.async_on_unload(setup_platform(hass, entry.runtime_data, model.FAN,
                                         StipsFan, async_add_entities))
