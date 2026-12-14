"""Set up, reconfigure, and reauthenticate Flussonic Watcher DVR."""

from typing import Any

import voluptuous as vol
from aiohttp import ClientError
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import Watcher, WatcherAuthError, WatcherError
from .const import (
    CONF_ALLOW_NON_ADMIN,
    CONF_GO2RTC_URL,
    CONF_TOKEN,
    CONF_WATCHER_URL,
    DOMAIN,
    TITLE,
)
from .go2rtc import validate_go2rtc


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 2

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        return WatcherOptions()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        return await self._async_configure("user", user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        return await self._async_configure("reconfigure", user_input)

    async def async_step_reauth(
        self, entry_data: dict[str, Any]
    ) -> config_entries.ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors = {}
        if user_input is not None:
            entry = self._get_reauth_entry()
            token = user_input[CONF_TOKEN].strip()
            errors = await self._async_validate_watcher(
                entry.data[CONF_WATCHER_URL], token
            )
            if not errors:
                # The update listener reloads changed entries. A token that has
                # regained access also needs a reload to resume synchronization.
                if not self.hass.config_entries.async_update_entry(
                    entry, data=entry.data | {CONF_TOKEN: token}
                ):
                    await self.hass.config_entries.async_reload(entry.entry_id)
                return self.async_abort(reason="reauth_successful")

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_TOKEN): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                }
            ),
            errors=errors,
        )

    async def _async_validate_watcher(self, url: str, token: str) -> dict[str, str]:
        if not token:
            return {CONF_TOKEN: "invalid_token"}
        try:
            api = Watcher(async_get_clientsession(self.hass), url, token)
            if not await api.cameras():
                return {"base": "no_cameras"}
        except WatcherAuthError:
            return {CONF_TOKEN: "invalid_auth"}
        except (ClientError, TimeoutError, WatcherError, ValueError, KeyError, TypeError):
            return {"base": "cannot_connect"}
        return {}

    async def _async_configure(
        self, step: str, user_input: dict[str, Any] | None
    ) -> config_entries.ConfigFlowResult:
        entry = self._get_reconfigure_entry() if step == "reconfigure" else None
        stored = entry.data if entry is not None else {}
        errors = {}

        if user_input is not None:
            data = dict(user_input)
            data[CONF_WATCHER_URL] = data[CONF_WATCHER_URL].strip().rstrip("/")
            data.setdefault(
                CONF_ALLOW_NON_ADMIN, stored.get(CONF_ALLOW_NON_ADMIN, False)
            )
            token = data.get(CONF_TOKEN, "").strip()
            previous_url = stored.get(CONF_WATCHER_URL, "").strip().rstrip("/")
            if not token and data[CONF_WATCHER_URL] == previous_url:
                token = stored.get(CONF_TOKEN, "")
            data[CONF_TOKEN] = token
            if not token:
                errors[CONF_TOKEN] = "invalid_token"

            if step == "user":
                try:
                    data[CONF_GO2RTC_URL] = _normalize_go2rtc(data)
                except ValueError:
                    errors[CONF_GO2RTC_URL] = "invalid_go2rtc"

            if not errors:
                errors = await self._async_validate_watcher(
                    data[CONF_WATCHER_URL], token
                )

            if not errors:
                if entry is not None:
                    self.hass.config_entries.async_update_entry(
                        entry, data=entry.data | data
                    )
                    return self.async_abort(reason="reconfigure_successful")
                await self.async_set_unique_id(DOMAIN)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=TITLE, data=data)

        # Never suggest the stored (or just submitted) token in a form response.
        submitted = user_input or {}
        schema = {
            vol.Required(CONF_WATCHER_URL): str,
            (vol.Required if entry is None else vol.Optional)(CONF_TOKEN): TextSelector(
                TextSelectorConfig(type=TextSelectorType.PASSWORD)
            ),
            vol.Optional(
                CONF_ALLOW_NON_ADMIN, default=stored.get(CONF_ALLOW_NON_ADMIN, False)
            ): bool,
        }
        if entry is None:
            schema[vol.Optional(CONF_GO2RTC_URL)] = str
        suggestions = {
            key: submitted.get(key, stored.get(key))
            for key in (
                CONF_WATCHER_URL,
                CONF_ALLOW_NON_ADMIN,
                CONF_GO2RTC_URL,
            )
            if key in submitted or key in stored
        }
        return self.async_show_form(
            step_id=step,
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(schema), suggestions
            ),
            errors=errors,
        )


def _normalize_go2rtc(user_input: dict[str, Any]) -> str:
    url = user_input.get(CONF_GO2RTC_URL, "").strip()
    return validate_go2rtc(url) if url else ""


class WatcherOptions(config_entries.OptionsFlow):
    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors = {}
        if user_input is not None:
            try:
                url = _normalize_go2rtc(user_input)
            except ValueError:
                errors[CONF_GO2RTC_URL] = "invalid_go2rtc"
            else:
                return self.async_create_entry(
                    title="", data={**self.config_entry.options, CONF_GO2RTC_URL: url}
                )

        default = self.config_entry.options.get(
            CONF_GO2RTC_URL, self.config_entry.data.get(CONF_GO2RTC_URL, "")
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Optional(CONF_GO2RTC_URL): str}),
                {CONF_GO2RTC_URL: default},
            ),
            errors=errors,
        )
