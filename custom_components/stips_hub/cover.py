"""Covers: blinds and shades by position, and their slats by tilt.

The hub speaks "percent open" in both directions (it inverts ZCL's percent
closed itself), which is exactly Home Assistant's position: no conversion here.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.cover import (
    ATTR_POSITION,
    ATTR_TILT_POSITION,
    CoverEntity,
    CoverEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import StipsConfigEntry, model
from .entity import StipsDeviceEntity, setup_platform


class StipsCover(StipsDeviceEntity, CoverEntity):
    @property
    def _has_tilt(self) -> bool:
        return "cover_tilt" in self.spec.features

    @property
    def supported_features(self) -> CoverEntityFeature:
        features = (CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE
                    | CoverEntityFeature.STOP | CoverEntityFeature.SET_POSITION)
        if self._has_tilt:
            features |= CoverEntityFeature.SET_TILT_POSITION
        return features

    @property
    def current_cover_position(self) -> int | None:
        return model.cover_position(self.value())

    @property
    def current_cover_tilt_position(self) -> int | None:
        return model.cover_position(self.value("cover_tilt")) if self._has_tilt else None

    @property
    def is_closed(self) -> bool | None:
        pos = self.current_cover_position
        return None if pos is None else pos == 0

    async def async_open_cover(self, **kwargs: Any) -> None:
        await self.command("cover", model.position_command(100))

    async def async_close_cover(self, **kwargs: Any) -> None:
        await self.command("cover", model.position_command(0))

    async def async_stop_cover(self, **kwargs: Any) -> None:
        await self.command("cover", -1)          # the hub's Stop

    async def async_set_cover_position(self, **kwargs: Any) -> None:
        await self.command("cover", model.position_command(kwargs[ATTR_POSITION]))

    async def async_set_cover_tilt_position(self, **kwargs: Any) -> None:
        await self.command("cover_tilt", model.position_command(kwargs[ATTR_TILT_POSITION]))


async def async_setup_entry(hass: HomeAssistant, entry: StipsConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    entry.async_on_unload(setup_platform(hass, entry.runtime_data, model.COVER,
                                         StipsCover, async_add_entities))
