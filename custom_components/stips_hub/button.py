"""Identify as a button (G-49): makes the device blink or beep so a person can
find it. Not every device has a visible indicator (the TS0225 radar accepts
Identify and shows nothing), which is the device's business, not an error.
"""

from __future__ import annotations

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import StipsConfigEntry, model
from .entity import StipsDeviceEntity, run_command, setup_platform

IDENTIFY_SECONDS = 10


class StipsIdentifyButton(StipsDeviceEntity, ButtonEntity):
    _attr_device_class = ButtonDeviceClass.IDENTIFY

    async def async_press(self) -> None:
        await run_command(self.hub.client.identify(self.spec.ieee, IDENTIFY_SECONDS))


async def async_setup_entry(hass: HomeAssistant, entry: StipsConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    entry.async_on_unload(setup_platform(hass, entry.runtime_data, model.BUTTON,
                                         StipsIdentifyButton, async_add_entities))
