"""Thermostats exposing measured temperature, setpoints and SystemMode."""
from __future__ import annotations
from typing import Any
from homeassistant.components.climate import ClimateEntity, ClimateEntityFeature, HVACMode
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from . import StipsConfigEntry, model
from .entity import StipsDeviceEntity, setup_platform


class StipsClimate(StipsDeviceEntity, ClimateEntity):
    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_min_temp = -40
    _attr_max_temp = 125
    _attr_target_temperature_step = 0.1
    _attr_supported_features = (ClimateEntityFeature.TARGET_TEMPERATURE |
                                ClimateEntityFeature.TURN_OFF |
                                ClimateEntityFeature.TURN_ON)

    @property
    def hvac_modes(self) -> list[HVACMode]:
        modes = [HVACMode.OFF]
        if "heating_setpoint" in self.spec.features: modes.append(HVACMode.HEAT)
        if "cooling_setpoint" in self.spec.features: modes.append(HVACMode.COOL)
        return modes

    @property
    def hvac_mode(self) -> HVACMode | None:
        return {0: HVACMode.OFF, 3: HVACMode.COOL, 4: HVACMode.HEAT}.get(self.value("hvac_mode"))

    @property
    def current_temperature(self) -> float | None:
        return self.value("thermostat")

    def _setpoint(self) -> str:
        if self.hvac_mode == HVACMode.COOL: return "cooling_setpoint"
        if "heating_setpoint" in self.spec.features: return "heating_setpoint"
        return "cooling_setpoint"

    @property
    def target_temperature(self) -> float | None:
        return self.value(self._setpoint())

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        if hvac_mode not in self.hvac_modes:
            raise ServiceValidationError("This thermostat does not expose that mode")
        await self.command("hvac_mode", {HVACMode.OFF: 0, HVACMode.COOL: 3, HVACMode.HEAT: 4}[hvac_mode])

    async def async_set_temperature(self, **kwargs: Any) -> None:
        if ATTR_TEMPERATURE in kwargs:
            await self.command(self._setpoint(), float(kwargs[ATTR_TEMPERATURE]))

    async def async_turn_off(self) -> None:
        await self.async_set_hvac_mode(HVACMode.OFF)

    async def async_turn_on(self) -> None:
        await self.async_set_hvac_mode(self.hvac_modes[1])


async def async_setup_entry(hass: HomeAssistant, entry: StipsConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    entry.async_on_unload(setup_platform(hass, entry.runtime_data, model.CLIMATE,
                                         StipsClimate, async_add_entities))
