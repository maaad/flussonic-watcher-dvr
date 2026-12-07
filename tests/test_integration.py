"""Regression tests using Home Assistant and a simulated Watcher server."""

import importlib.util
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

if importlib.util.find_spec("homeassistant") is None:
    raise unittest.SkipTest("Install Home Assistant Core to run integration tests")

from aiohttp import web
from aiohttp.test_utils import make_mocked_request
from homeassistant import auth, loader
from homeassistant.bootstrap import async_load_base_functionality
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    SOURCE_USER,
    ConfigEntries,
    ConfigEntryState,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component

from custom_components.flussonic_watcher_dvr import _async_register_card
from custom_components.flussonic_watcher_dvr.const import DOMAIN
from custom_components.flussonic_watcher_dvr.media import MediaView, Playback
from custom_components.flussonic_watcher_dvr.runtime import get_runtime

SETTINGS = {
    "watcher_url": "https://watcher.example",
    "streamer_url": "https://streamer.example",
}


class IntegrationTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        custom_components = Path(directory.name) / "custom_components"
        custom_components.symlink_to(
            Path(__file__).resolve().parents[1] / "custom_components",
            target_is_directory=True,
        )
        self.hass = HomeAssistant(directory.name)
        self.addAsyncCleanup(self.hass.async_stop, force=True)
        self.hass.config_entries = ConfigEntries(self.hass, {})
        loader.async_setup(self.hass)
        await loader.async_get_custom_components(self.hass)
        await async_load_base_functionality(self.hass)
        self.hass.auth = await auth.auth_manager_from_config(self.hass, [], [])
        with (
            patch(
                "homeassistant.components.http.async_get_source_ip",
                return_value="127.0.0.1",
            ),
            # Newer Core binds during setup, even when the test never starts HTTP.
            patch(
                "homeassistant.components.http.HomeAssistantHTTP.async_bind",
                new_callable=AsyncMock,
                create=True,
            ),
        ):
            self.assertTrue(await async_setup_component(self.hass, DOMAIN, {}))

        response = AsyncMock(status=200)
        response.json.return_value = {
            "streams": [
                {
                    "name": "camera_1",
                    "permissions": {"dvr": True},
                    "stats": {
                        "playback_token": "simulated-playback",
                        "streaming_endpoint": SETTINGS["streamer_url"],
                    },
                }
            ],
            "estimated_count": 1,
        }
        session = MagicMock()
        session.get.return_value.__aenter__.return_value = response
        self.requests = session.get
        for module in (DOMAIN, DOMAIN + ".config_flow"):
            self.enterContext(
                patch(
                    f"custom_components.{module}.async_get_clientsession",
                    return_value=session,
                )
            )
        result = await self.hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}
        )
        result = await self.hass.config_entries.flow.async_configure(
            result["flow_id"], {**SETTINGS, "token": "original"}
        )
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY, result)
        self.entry = result["result"]
        self.assertEqual(self.entry.state, ConfigEntryState.LOADED)

    async def test_token_rotation_reloads_entry_and_revokes_old_media(self):
        runtime = get_runtime(self.hass)
        self.assertIsNotNone(runtime)
        playback = Playback(
            "https://streamer.example/camera_1/", "dummy", "user", time.monotonic() + 60
        )
        url = playback.register(playback.base + "index-1-2.fmp4.m3u8")
        runtime.sessions[playback.sid] = playback
        view = MediaView(self.hass)
        result = await self.hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": SOURCE_RECONFIGURE, "entry_id": self.entry.entry_id},
        )
        result = await self.hass.config_entries.flow.async_configure(
            result["flow_id"], {**SETTINGS, "token": "replacement"}
        )
        self.assertEqual(result["reason"], "reconfigure_successful")
        await self.hass.async_block_till_done()
        self.assertEqual(get_runtime(self.hass).api.token, "replacement")
        self.assertIsNot(get_runtime(self.hass), runtime)
        self.assertEqual(runtime.sessions, {})
        request = make_mocked_request("GET", url)
        with self.assertRaises(web.HTTPNotFound):
            await view.get(request, playback.sid, url.rsplit("/", 1)[-1])

    async def test_new_watcher_url_requires_explicit_token(self):
        result = await self.hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": SOURCE_RECONFIGURE, "entry_id": self.entry.entry_id},
        )
        self.requests.reset_mock()
        result = await self.hass.config_entries.flow.async_configure(
            result["flow_id"], {**SETTINGS, "watcher_url": "https://other.example"}
        )
        self.assertEqual(result["errors"], {"token": "invalid_token"})
        self.requests.assert_not_called()
        self.assertEqual(self.entry.data["watcher_url"], SETTINGS["watcher_url"])

    async def test_go2rtc_options_can_enable_and_clear_runtime_manager(self):
        with patch(
            "custom_components.flussonic_watcher_dvr.Go2RTC", autospec=True
        ) as manager:
            manager.return_value.url = "http://go2rtc.example:1984"
            result = await self.hass.config_entries.options.async_init(
                self.entry.entry_id
            )
            result = await self.hass.config_entries.options.async_configure(
                result["flow_id"], {"go2rtc_url": manager.return_value.url}
            )
            self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY, result)
            await self.hass.async_block_till_done()
            self.assertIs(get_runtime(self.hass).go2rtc, manager.return_value)

            result = await self.hass.config_entries.options.async_init(
                self.entry.entry_id
            )
            result = await self.hass.config_entries.options.async_configure(
                result["flow_id"], {}
            )
            self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY, result)
            await self.hass.async_block_till_done()
            self.assertIsNone(get_runtime(self.hass).go2rtc)
            manager.return_value.close.assert_awaited_once()

    async def test_dashboard_resource_is_registered_and_updated_without_duplicates(self):
        lovelace = self.hass.data["lovelace"]
        resources = (
            lovelace["resources"] if isinstance(lovelace, dict) else lovelace.resources
        )
        integration = await loader.async_get_integration(self.hass, DOMAIN)
        path = "/flussonic_watcher_dvr_static/watcher-dvr-card.js"
        url = f"{path}?v={integration.version}"
        [original] = resources.async_items()
        self.assertEqual(original["url"], url)
        self.assertEqual(original["type"], "module")

        await resources.async_update_item(
            original["id"], {"url": f"{path}?v=old", "res_type": "js"}
        )
        other = await resources.async_create_item(
            {"url": "/local/another-card.js", "res_type": "module"}
        )
        await _async_register_card(self.hass)
        await _async_register_card(self.hass)
        self.assertCountEqual(
            resources.async_items(),
            [{"id": original["id"], "url": url, "type": "module"}, other],
        )

    async def test_dashboard_files_resolve_to_registered_static_route(self):
        for relative_url in (
            "watcher-dvr-card.js?v=test",
            "vendor/hls-1.6.19.mjs",
            "vendor/hls-1.6.19.worker.js",
        ):
            with self.subTest(relative_url=relative_url):
                request = make_mocked_request(
                    "GET",
                    "/flussonic_watcher_dvr_static/" + relative_url,
                    app=self.hass.http.app,
                )
                match = await self.hass.http.app.router.resolve(request)
                self.assertIsNone(match.http_exception)
                request._match_info = match
                response = await match.handler(request)
                self.assertIsInstance(response, web.FileResponse)
