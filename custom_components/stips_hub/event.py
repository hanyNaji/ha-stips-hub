"""Remote buttons and scene recalls as Home Assistant events (G-49).

A press is momentary: the hub sends it as a capability event every time, even
when the value repeats (two toggles are two presses), and state.py counts them.
This entity fires once per counted press, so an automation can react to each.
"""

from __future__ import annotations

from homeassistant.components.event import EventDeviceClass, EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import StipsConfigEntry, model
from .entity import StipsDeviceEntity, setup_platform


class StipsEvent(StipsDeviceEntity, EventEntity):
    _attr_device_class = EventDeviceClass.BUTTON

    def __init__(self, hub, spec) -> None:
        super().__init__(hub, spec)
        self._attr_event_types = (model.SCENE_EVENT_TYPES if spec.capability == "scene"
                                  else model.BUTTON_EVENT_TYPES)
        self._seen = self._presses()

    def _presses(self) -> int:
        dev = self.device
        cap = None if dev is None else model.find_capability(dev, self.spec.capability,
                                                              self.spec.endpoint)
        return 0 if cap is None else int(cap.get("_presses", 0))

    @callback
    def _changed(self) -> None:
        presses = self._presses()
        previous, self._seen = self._seen, presses
        if presses > previous:
            kind = model.event_type(self.spec.capability, self.value())
            if kind is not None and kind in self._attr_event_types:
                self._trigger_event(kind)
        self.async_write_ha_state()


async def async_setup_entry(hass: HomeAssistant, entry: StipsConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    entry.async_on_unload(setup_platform(hass, entry.runtime_data, model.EVENT,
                                         StipsEvent, async_add_entities))
