"""Zigbee sirens (IAS Warning Device).

The hub's own alarm engine drives sirens during an alarm without Home
Assistant; this entity is for a user who wants to test or silence one.
IAS WD has no readable on/off state, so is_on is unknown rather than guessed.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.siren import SirenEntity, SirenEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import StipsConfigEntry, model
from .entity import StipsDeviceEntity, setup_platform


class StipsSiren(StipsDeviceEntity, SirenEntity):
    _attr_supported_features = SirenEntityFeature.TURN_ON | SirenEntityFeature.TURN_OFF

    @property
    def is_on(self) -> bool | None:
        return None

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.command("siren", True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.command("siren", False)


async def async_setup_entry(hass: HomeAssistant, entry: StipsConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    entry.async_on_unload(setup_platform(hass, entry.runtime_data, model.SIREN,
                                         StipsSiren, async_add_entities))
