"""The STIPS HUB integration: local push over the hub's own API (ADR-013).

No MQTT, no broker, no YAML. Home Assistant is one more authenticated client
of the hub's local REST and WebSocket API, exactly like the STIPS app.
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import StipsClient
from .const import CONF_FINGERPRINT, CONF_HUB_ID, CONF_TLS, CONF_TOKEN, DOMAIN, EVENT_SECURITY, EVENT_AUTOMATION_NOTICE
from .errors import StipsAuthError, StipsError
from .hub import StipsHub

PLATFORMS: list[Platform] = [
    Platform.ALARM_CONTROL_PANEL,
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CLIMATE,
    Platform.COVER,
    Platform.EVENT,
    Platform.FAN,
    Platform.LIGHT,
    Platform.LOCK,
    Platform.SENSOR,
    Platform.SIREN,
    Platform.SWITCH,
    Platform.VALVE,
]

type StipsConfigEntry = ConfigEntry[StipsHub]


async def async_setup_entry(hass: HomeAssistant, entry: StipsConfigEntry) -> bool:
    client = StipsClient(
        async_get_clientsession(hass),
        entry.data[CONF_HOST],
        entry.data[CONF_PORT],
        tls=entry.data.get(CONF_TLS, True),
        fingerprint=entry.data.get(CONF_FINGERPRINT),
        token=entry.data[CONF_TOKEN],
    )
    hub_id = entry.data[CONF_HUB_ID]

    def on_security_event(event: dict) -> None:
        hass.bus.async_fire(EVENT_SECURITY, {"hub_id": hub_id, **event})

    def on_auth_failed() -> None:
        entry.async_start_reauth(hass)

    def on_automation_notice(event: dict) -> None:
        hass.bus.async_fire(EVENT_AUTOMATION_NOTICE, {"hub_id": hub_id, **event})

    hub = StipsHub(client, hub_id, on_security_event=on_security_event,
                   on_automation_notice=on_automation_notice,
                   on_auth_failed=on_auth_failed)

    # One snapshot before the platforms load, so entities are created for
    # every device the hub already knows. Failures map onto HA's retry and
    # reauth machinery instead of creating entities that never work.
    try:
        await hub.snapshot()
        version = await client.version()
    except StipsAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except StipsError as err:
        raise ConfigEntryNotReady(str(err)) from err

    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, hub_id)},
        manufacturer="STIPS",
        model="STIPS HUB",
        name=f"STIPS HUB {hub_id}",
        sw_version=version.get("hub_firmware"),
    )

    entry.runtime_data = hub
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    hub.start()
    entry.async_on_unload(lambda: hass.async_create_task(hub.stop()))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: StipsConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok:
        await entry.runtime_data.stop()
    return ok
