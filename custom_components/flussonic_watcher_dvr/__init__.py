"""Flussonic Watcher DVR integration lifecycle."""

import asyncio
import logging
from contextlib import suppress
from pathlib import Path

from homeassistant.components.http import StaticPathConfig
from homeassistant.components.lovelace import DOMAIN as LOVELACE_DOMAIN
from homeassistant.components.lovelace.resources import ResourceStorageCollection
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .api import Watcher, WatcherAuthError
from .const import (
    CONF_ALLOW_NON_ADMIN,
    CONF_GO2RTC_URL,
    CONF_TOKEN,
    CONF_WATCHER_URL,
    DOMAIN,
    STATIC_URL,
)
from .go2rtc import SYNC_TTL, Go2RTC
from .media import MediaView
from .runtime import RuntimeData, WatcherConfigEntry
from .websocket import async_register_commands

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

_LOGGER = logging.getLogger(__name__)
_CARD_PATH = f"{STATIC_URL}/watcher-dvr-card.js"
_MAX_SYNC_RETRY_DELAY = 300


async def _async_register_card(hass: HomeAssistant) -> None:
    lovelace = hass.data[LOVELACE_DOMAIN]
    resources = (
        lovelace["resources"] if isinstance(lovelace, dict) else lovelace.resources
    )
    if not isinstance(resources, ResourceStorageCollection):
        return

    await resources.async_get_info()
    integration = await async_get_integration(hass, DOMAIN)
    url = f"{_CARD_PATH}?v={integration.version}"
    for item in resources.async_items():
        if item["url"].partition("?")[0].partition("#")[0] == _CARD_PATH:
            if item["url"] != url or item["type"] != "module":
                await resources.async_update_item(
                    item["id"], {"url": url, "res_type": "module"}
                )
            return
    await resources.async_create_item({"url": url, "res_type": "module"})


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    await hass.http.async_register_static_paths(
        [StaticPathConfig(STATIC_URL, str(Path(__file__).parent / "www"), False)]
    )
    hass.http.register_view(MediaView(hass))
    async_register_commands(hass)
    await _async_register_card(hass)
    return True


async def _sync_go2rtc(
    hass: HomeAssistant, entry: WatcherConfigEntry, manager: Go2RTC
) -> None:
    delay = SYNC_TTL
    while True:
        try:
            await manager.sync()
        except WatcherAuthError:
            _LOGGER.warning(
                "Watcher rejected the Bearer token. Update it in Home Assistant "
                "to resume go2rtc synchronization"
            )
            entry.async_start_reauth(hass)
            return
        except Exception:
            if delay == SYNC_TTL:
                _LOGGER.warning(
                    "Watcher/go2rtc synchronization failed, retrying with backoff"
                )
            delay = min(delay * 2, _MAX_SYNC_RETRY_DELAY)
        else:
            if delay != SYNC_TTL:
                _LOGGER.info("go2rtc synchronization recovered")
            delay = SYNC_TTL
        await asyncio.sleep(delay)


async def _reload_entry(hass: HomeAssistant, entry: WatcherConfigEntry) -> None:
    if hass.data.get(DOMAIN) is entry:
        await hass.config_entries.async_reload(entry.entry_id)


async def async_migrate_entry(hass: HomeAssistant, entry: WatcherConfigEntry) -> bool:
    if entry.version == 1:
        data = dict(entry.data)
        data.pop("streamer_url", None)
        hass.config_entries.async_update_entry(entry, data=data, version=2)
    return entry.version == 2


async def async_setup_entry(hass: HomeAssistant, entry: WatcherConfigEntry) -> bool:
    api = Watcher(
        async_get_clientsession(hass),
        entry.data[CONF_WATCHER_URL],
        entry.data[CONF_TOKEN],
    )
    url = entry.options.get(CONF_GO2RTC_URL, entry.data.get(CONF_GO2RTC_URL))
    manager = Go2RTC(api, url, entry.entry_id) if url else None
    runtime = entry.runtime_data = RuntimeData(
        api, entry.data.get(CONF_ALLOW_NON_ADMIN, False), manager
    )
    if manager is not None:
        runtime.sync_task = entry.async_create_background_task(
            hass, _sync_go2rtc(hass, entry, manager), "flussonic_watcher_dvr_sync"
        )
    entry.async_on_unload(entry.add_update_listener(_reload_entry))
    # Domain-wide HTTP/WS endpoints resolve the sole active config entry.
    hass.data[DOMAIN] = entry
    return True


async def async_unload_entry(hass: HomeAssistant, entry: WatcherConfigEntry) -> bool:
    if hass.data.get(DOMAIN) is entry:
        hass.data.pop(DOMAIN)
    runtime = entry.runtime_data
    runtime.sessions.clear()
    if runtime.sync_task is not None:
        runtime.sync_task.cancel()
        with suppress(asyncio.CancelledError):
            await runtime.sync_task
    if runtime.go2rtc is not None:
        try:
            await asyncio.wait_for(runtime.go2rtc.close(), timeout=20)
        except Exception:
            _LOGGER.warning(
                "Could not remove all managed go2rtc streams, reconcile on next setup or restart go2rtc"
            )
    return True
