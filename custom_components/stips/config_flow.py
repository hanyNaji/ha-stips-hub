"""Config flow: zeroconf discovery or a typed address, then the pairing secret.

The pairing secret printed on the hub's label is exchanged once for a
bearer token (POST /api/v1/auth/pair). Only the token is stored in the
config entry; the secret is never kept. The hub's certificate fingerprint
is pinned at the same moment (see client.py for why).
"""

from __future__ import annotations

from typing import Any, Mapping

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .client import StipsClient, fetch_fingerprint
from .const import (
    CLIENT_NAME,
    CONF_FINGERPRINT,
    CONF_HUB_ID,
    CONF_TLS,
    CONF_TOKEN,
    DEFAULT_TLS_PORT,
    DOMAIN,
    default_api_port,
)
from .errors import StipsApiError, StipsAuthError, StipsConnectionError, StipsRateLimited

CONF_SECRET = "secret"


class StipsConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._host: str | None = None
        self._port: int = DEFAULT_TLS_PORT
        self._tls: bool = True
        self._hub_id: str | None = None

    def _transport_changed(self, hub_id: str, tls: bool) -> bool:
        return any(
            entry.unique_id == hub_id and entry.data.get(CONF_TLS, True) != tls
            for entry in self._async_current_entries()
        )

    # ------------------------------------------------------------ discovery

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo) -> ConfigFlowResult:
        props = discovery_info.properties
        if props.get("api") != "v1":
            return self.async_abort(reason="unsupported_api")
        self._host = discovery_info.host
        self._tls = props.get("tls", "1") != "0"
        self._port = discovery_info.port or default_api_port(self._tls)
        self._hub_id = props.get("id")
        if self._hub_id:
            await self.async_set_unique_id(self._hub_id)
            if self._transport_changed(self._hub_id, self._tls):
                return self.async_abort(reason="transport_changed")
            self._abort_if_unique_id_configured(
                updates={CONF_HOST: self._host, CONF_PORT: self._port})
        self.context["title_placeholders"] = {"name": self._hub_id or self._host}
        return await self.async_step_pair()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._host = user_input[CONF_HOST]
            self._tls = user_input[CONF_TLS]
            self._port = user_input.get(CONF_PORT) or default_api_port(self._tls)
            return await self.async_step_pair()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({
                vol.Required(CONF_HOST): str,
                vol.Optional(CONF_PORT): vol.All(
                    int, vol.Range(min=1, max=65535)),
                vol.Required(CONF_TLS, default=True): bool,
            }),
        )

    # -------------------------------------------------------------- pairing

    async def _pair(self, secret: str) -> tuple[dict[str, Any] | None, str | None]:
        """Returns (entry data, None) or (None, error key)."""
        assert self._host is not None
        fingerprint: str | None = None
        try:
            if self._tls:
                fingerprint = await fetch_fingerprint(self._host, self._port)
            client = StipsClient(async_get_clientsession(self.hass), self._host, self._port,
                                 tls=self._tls, fingerprint=fingerprint)
            paired = await client.pair(secret, CLIENT_NAME)
            version = await client.version()
        except StipsAuthError:
            return None, "invalid_secret"
        except StipsRateLimited:
            return None, "locked_out"
        except StipsApiError as err:
            return None, "not_provisioned" if err.code == "NOT_PROVISIONED" else "unknown"
        except StipsConnectionError:
            return None, "cannot_connect"
        hub_id = version.get("hub_id") or self._hub_id or self._host
        self._hub_id = hub_id
        return {
            CONF_HOST: self._host,
            CONF_PORT: self._port,
            CONF_TLS: self._tls,
            CONF_FINGERPRINT: fingerprint,
            CONF_TOKEN: paired["token"],
            CONF_HUB_ID: hub_id,
        }, None

    async def async_step_pair(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            data, error = await self._pair(user_input[CONF_SECRET])
            if data is not None:
                await self.async_set_unique_id(data[CONF_HUB_ID])
                if self._transport_changed(data[CONF_HUB_ID], data[CONF_TLS]):
                    return self.async_abort(reason="transport_changed")
                self._abort_if_unique_id_configured(updates=data)
                return self.async_create_entry(title=f"STIPS HUB {data[CONF_HUB_ID]}", data=data)
            errors["base"] = error or "unknown"
        return self.async_show_form(
            step_id="pair",
            data_schema=vol.Schema({vol.Required(CONF_SECRET): str}),
            errors=errors,
            description_placeholders={
                "host": self._host or "",
                "tls_warning": "" if self._tls else
                "Development HTTP is unencrypted: access tokens, commands and hub data "
                "are visible on the local network.",
            },
        )

    # --------------------------------------------------------------- reauth

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        self._host = entry_data[CONF_HOST]
        self._port = entry_data[CONF_PORT]
        self._tls = entry_data[CONF_TLS]
        self._hub_id = entry_data.get(CONF_HUB_ID)
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            data, error = await self._pair(user_input[CONF_SECRET])
            if data is not None:
                return self.async_update_reload_and_abort(
                    self._get_reauth_entry(), data_updates=data)
            errors["base"] = error or "unknown"
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_SECRET): str}),
            errors=errors,
        )
