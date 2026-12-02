"""Locks (ZCL Door Lock: 1 = locked, 2 = unlocked)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.lock import LockEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import StipsConfigEntry, model
from .entity import StipsDeviceEntity, setup_platform


class StipsLock(StipsDeviceEntity, LockEntity):
    @property
    def is_locked(self) -> bool | None:
        return model.lock_is_locked(self.value())

    async def async_lock(self, **kwargs: Any) -> None:
        await self.command("lock", model.LOCK_LOCKED)

    async def async_unlock(self, **kwargs: Any) -> None:
        await self.command("lock", model.LOCK_UNLOCKED)


async def async_setup_entry(hass: HomeAssistant, entry: StipsConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    entry.async_on_unload(setup_platform(hass, entry.runtime_data, model.LOCK,
                                         StipsLock, async_add_entities))
