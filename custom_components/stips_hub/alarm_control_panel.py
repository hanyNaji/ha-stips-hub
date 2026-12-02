"""The hub's alarm engine as one alarm panel (docs/INTERFACES.md (Part C) s5).

Home Assistant reflects the hub's state; it does not implement it. Delays are
the hub's real exit and entry delays, driven by pushed alarm_state events.
The code is forwarded to the hub and verified there, by the alarm engine,
never here: code_arm_required only tells the HA UI to ask for one.
"""

from __future__ import annotations

from homeassistant.components.alarm_control_panel import (
    AlarmControlPanelEntity,
    AlarmControlPanelEntityFeature,
    AlarmControlPanelState,
    CodeFormat,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import StipsConfigEntry, model
from .const import DOMAIN
from .errors import StipsApiError, StipsError, StipsRateLimited
from .hub import ALARM, HUB, StipsHub


class StipsAlarmPanel(AlarmControlPanelEntity):
    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_name = None
    _attr_code_format = CodeFormat.NUMBER
    _attr_code_arm_required = True
    _attr_supported_features = (
        AlarmControlPanelEntityFeature.ARM_HOME
        | AlarmControlPanelEntityFeature.ARM_AWAY
        | AlarmControlPanelEntityFeature.ARM_NIGHT
        | AlarmControlPanelEntityFeature.ARM_CUSTOM_BYPASS
    )

    def __init__(self, hub: StipsHub) -> None:
        self.hub = hub
        self._attr_unique_id = f"stips_{hub.hub_id}_alarm"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, hub.hub_id)})

    @property
    def available(self) -> bool:
        return self.hub.connected

    @property
    def alarm_state(self) -> AlarmControlPanelState | None:
        ha = model.alarm_state_to_ha(self.hub.state.alarm.get("state"),
                                     self.hub.state.alarm.get("mode"))
        return None if ha is None else AlarmControlPanelState(ha)

    @property
    def extra_state_attributes(self) -> dict[str, bool]:
        return {
            "storage_fault": bool(self.hub.state.alarm.get("storage_fault", False)),
            "fault_tracking_overflow": bool(self.hub.state.alarm.get("fault_tracking_overflow", False)),
        }

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.hub.add_listener(ALARM, self._changed))
        self.async_on_remove(self.hub.add_listener(HUB, self._changed))

    @callback
    def _changed(self) -> None:
        self.async_write_ha_state()

    async def _set(self, service: str, code: str | None) -> None:
        try:
            await self.hub.client.set_mode(model.SERVICE_MODE[service], code)
        except StipsRateLimited as err:
            raise HomeAssistantError(
                f"Too many attempts; the hub accepts codes again in {err.retry_after:.0f} s"
            ) from err
        except StipsApiError as err:
            if err.code == "INVALID_CODE":
                raise HomeAssistantError("The hub did not accept that code") from err
            if err.code == "ZONE_FAULTED":
                raise HomeAssistantError("A zone is open; close or bypass it first") from err
            raise HomeAssistantError(str(err)) from err
        except StipsError as err:
            # Not reached, or the stream closed while the command was in flight:
            # the hub's pushed alarm state shows whether it was carried out.
            raise HomeAssistantError(f"The hub could not be reached: {err}") from err

    async def async_alarm_disarm(self, code: str | None = None) -> None:
        await self._set("disarm", code)

    async def async_alarm_arm_home(self, code: str | None = None) -> None:
        await self._set("arm_home", code)

    async def async_alarm_arm_away(self, code: str | None = None) -> None:
        await self._set("arm_away", code)

    async def async_alarm_arm_night(self, code: str | None = None) -> None:
        await self._set("arm_night", code)

    async def async_alarm_arm_custom_bypass(self, code: str | None = None) -> None:
        await self._set("arm_custom_bypass", code)


async def async_setup_entry(hass: HomeAssistant, entry: StipsConfigEntry,
                            async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([StipsAlarmPanel(entry.runtime_data)])
