"""Shared entity base and platform set-up for the STIPS HUB integration."""

from __future__ import annotations

from typing import Any, Awaitable, Callable

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity, EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import model
from .errors import StipsApiError, StipsConnectionError, StipsError, StipsRateLimited
from .hub import HUB, NEW_DEVICES, StipsHub


class StipsDeviceEntity(Entity):
    """An entity for one capability (or merged capabilities) of one device."""

    _attr_should_poll = False
    _attr_has_entity_name = True

    def __init__(self, hub: StipsHub, spec: model.EntitySpec) -> None:
        self.hub = hub
        self.spec = spec
        self._attr_unique_id = spec.unique_id
        self._attr_name = spec.name
        if spec.diagnostic:
            self._attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def device(self) -> dict[str, Any] | None:
        return self.hub.state.devices.get(self.spec.ieee)

    @property
    def device_info(self) -> DeviceInfo | None:
        dev = self.device
        if dev is None:
            return None
        return DeviceInfo(**model.device_info(dev, self.hub.hub_id))

    @property
    def available(self) -> bool:
        dev = self.device
        return self.hub.connected and dev is not None and model.device_available(dev)

    def value(self, capability: str | None = None) -> Any:
        dev = self.device
        if dev is None:
            return None
        return model.capability_value(dev, capability or self.spec.capability, self.spec.endpoint)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.hub.add_listener(self.spec.ieee, self._changed))
        self.async_on_remove(self.hub.add_listener(HUB, self._changed))

    @callback
    def _changed(self) -> None:
        self.async_write_ha_state()

    async def command(self, capability: str, value: int | float | bool) -> None:
        await run_command(self.hub.client.set_capability(
            self.spec.ieee, capability, self.spec.endpoint, value))


async def run_command(call: Awaitable[Any]) -> Any:
    """Await a command to the hub; a failure becomes a HomeAssistantError, which
    Home Assistant shows to the user, instead of an unexpected-error traceback."""
    try:
        return await call
    except StipsRateLimited as err:
        raise HomeAssistantError(
            f"The hub is busy; try again in {err.retry_after:.0f} s") from err
    except StipsApiError as err:
        raise HomeAssistantError(f"The hub refused the command: {err.code}") from err
    except StipsConnectionError as err:
        raise HomeAssistantError(f"The hub could not be reached: {err}") from err
    except StipsError as err:
        raise HomeAssistantError(f"The hub command failed: {err}") from err


def setup_platform(
    hass: HomeAssistant,
    hub: StipsHub,
    platform: str,
    factory: Callable[[StipsHub, model.EntitySpec], Entity],
    async_add_entities: AddEntitiesCallback,
) -> Callable[[], None]:
    """Create entities for `platform` now, and again whenever the hub
    reports devices paired since start-up. Returns the unsubscribe."""
    created: set[str] = set()

    @callback
    def add_new() -> None:
        new: list[Entity] = []
        for dev in list(hub.state.devices.values()):
            for spec in model.entities_for_device(dev):
                if spec.platform == platform and spec.unique_id not in created:
                    created.add(spec.unique_id)
                    new.append(factory(hub, spec))
        if new:
            async_add_entities(new)

    add_new()
    return hub.add_listener(NEW_DEVICES, add_new)
