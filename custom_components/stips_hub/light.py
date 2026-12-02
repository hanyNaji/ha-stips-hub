"""Lights: a dimmer, with the On/Off cluster as its power when present, and the
colour modes its Color Control capabilities offer (G-24, G-49).

Colour values travel packed in one capability value each (model.py): color_xy
is x << 16 | y, color_hs is hue << 8 | saturation, color_temp is in mireds.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_HS_COLOR,
    ATTR_XY_COLOR,
    ColorMode,
    LightEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import StipsConfigEntry, model
from .entity import StipsDeviceEntity, setup_platform


class StipsLight(StipsDeviceEntity, LightEntity):
    _attr_min_color_temp_kelvin = 2000
    _attr_max_color_temp_kelvin = 6500

    def __init__(self, hub, spec) -> None:
        super().__init__(hub, spec)
        modes: set[ColorMode] = set()
        if "color_hs" in spec.features:
            modes.add(ColorMode.HS)
        if "color_xy" in spec.features:
            modes.add(ColorMode.XY)
        if "color_temp" in spec.features:
            modes.add(ColorMode.COLOR_TEMP)
        # Home Assistant does not allow BRIGHTNESS next to a colour mode: every
        # colour mode already includes brightness.
        self._attr_supported_color_modes = modes or {ColorMode.BRIGHTNESS}
        self._mode = next(iter(sorted(self._attr_supported_color_modes)))

    @property
    def color_mode(self) -> ColorMode:
        return self._mode

    @property
    def _has_power(self) -> bool:
        return "switch" in self.spec.features

    @property
    def brightness(self) -> int | None:
        return model.level_to_brightness(self.value("dimmer"))

    @property
    def hs_color(self) -> tuple[float, float] | None:
        return model.hs_unpack(self.value("color_hs"))

    @property
    def xy_color(self) -> tuple[float, float] | None:
        return model.xy_unpack(self.value("color_xy"))

    @property
    def color_temp_kelvin(self) -> int | None:
        return model.mireds_to_kelvin(self.value("color_temp"))

    @property
    def is_on(self) -> bool | None:
        if self._has_power:
            v = self.value("switch")
            if isinstance(v, bool):
                return v
        level = self.value("dimmer")
        return None if level is None else level > 0

    async def async_turn_on(self, **kwargs: Any) -> None:
        if ATTR_HS_COLOR in kwargs:
            self._mode = ColorMode.HS
            await self.command("color_hs", model.hs_pack(*kwargs[ATTR_HS_COLOR]))
        elif ATTR_XY_COLOR in kwargs:
            self._mode = ColorMode.XY
            await self.command("color_xy", model.xy_pack(*kwargs[ATTR_XY_COLOR]))
        elif ATTR_COLOR_TEMP_KELVIN in kwargs:
            self._mode = ColorMode.COLOR_TEMP
            await self.command("color_temp", model.kelvin_to_mireds(kwargs[ATTR_COLOR_TEMP_KELVIN]))
        if ATTR_BRIGHTNESS in kwargs:
            await self.command("dimmer", model.brightness_to_level(kwargs[ATTR_BRIGHTNESS]))
        if self._has_power:
            await self.command("switch", True)
        elif ATTR_BRIGHTNESS not in kwargs:
            await self.command("dimmer", 254)

    async def async_turn_off(self, **kwargs: Any) -> None:
        if self._has_power:
            await self.command("switch", False)
        else:
            await self.command("dimmer", 0)


async def async_setup_entry(hass: HomeAssistant, entry: StipsConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    entry.async_on_unload(setup_platform(hass, entry.runtime_data, model.LIGHT,
                                         StipsLight, async_add_entities))
