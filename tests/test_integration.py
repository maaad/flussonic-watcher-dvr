"""Regression tests using Home Assistant and a simulated Watcher server."""

import asyncio
import importlib.util
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, call, patch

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

from custom_components.flussonic_watcher_dvr import _async_register_card, _sync_go2rtc
from custom_components.flussonic_watcher_dvr.api import WatcherError
from custom_components.flussonic_watcher_dvr.const import DOMAIN
from custom_components.flussonic_watcher_dvr.go2rtc import Go2RTC
from custom_components.flussonic_watcher_dvr.media import MediaView, Playback
from custom_components.flussonic_watcher_dvr.runtime import get_runtime
from custom_components.flussonic_watcher_dvr.websocket import (
    ws_cameras,
    ws_preview,
    ws_snapshot,
)

SETTINGS = {
    "watcher_url": "https://watcher.example",
}
STREAMER = "https://streamer.example"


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
                        "streaming_endpoint": STREAMER,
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

    async def test_archive_uses_each_streamers_playback_url(self):
        second = "https://second.example:8443/video"
        response = self.requests.return_value.__aenter__.return_value
        response.json.return_value = {
            "streams": [
                {
                    "name": name,
                    "permissions": {"dvr": True},
                    "stats": {"streaming_endpoint": endpoint, "playback_token": name},
                }
                for name, endpoint in (
                    ("camera_1", STREAMER),
                    ("camera_2", second + "/"),
                    ("camera_3", None),
                )
            ],
            "estimated_count": 3,
            "ranges": [],
        }
        api = get_runtime(self.hass).api
        self.assertEqual(
            [camera["name"] for camera in await api.cameras()], ["camera_1", "camera_2"]
        )
        for name, endpoint in (("camera_1", STREAMER), ("camera_2", second)):
            self.assertEqual(await api.ranges(name, 100, 200), [])
            request = self.requests.call_args
            self.assertEqual(request.args, (f"{endpoint}/{name}/ranges.json",))
            self.assertEqual(request.kwargs["params"]["token"], name)
            self.assertEqual(request.kwargs["headers"], {})

    async def test_migrate_removes_saved_streamer_url(self):
        self.assertNotIn("streamer_url", self.entry.data)
        await self.hass.config_entries.async_unload(self.entry.entry_id)
        self.hass.config_entries.async_update_entry(
            self.entry,
            version=1,
            data={**self.entry.data, "streamer_url": "https://old.example"},
        )
        self.assertTrue(await self.hass.config_entries.async_setup(self.entry.entry_id))
        self.assertEqual(self.entry.version, 2)
        self.assertNotIn("streamer_url", self.entry.data)
        self.assertEqual(self.entry.data["token"], "original")
        base, _, _ = await get_runtime(self.hass).api.camera("camera_1")
        self.assertEqual(base, STREAMER + "/camera_1/")

    async def test_saved_snapshot_is_returned_only_for_listed_authorized_cameras(self):
        state = get_runtime(self.hass)
        manager = state.go2rtc = MagicMock(url="http://go2rtc.example:1984")
        manager.alias.side_effect = lambda name: name
        previous = {"jpeg": "saved", "timestamp": 1}
        key = (manager.url, "camera_1")
        state.store_snapshot(key, time.monotonic() - 60, previous)
        state.store_snapshot((manager.url, "removed"), time.monotonic(), previous)
        conn = MagicMock(user=SimpleNamespace(is_active=True, is_admin=True))
        request = {"id": 1, "type": f"{DOMAIN}/cameras", "include_snapshots": True}
        await ws_cameras.__wrapped__(self.hass, conn, ws_cameras._ws_schema(request))
        [camera] = conn.send_result.call_args.args[1]
        self.assertEqual(camera["name"], "camera_1")
        self.assertEqual(camera["snapshot"], previous)
        manager.ensure = AsyncMock(return_value="camera_1")
        self.requests.return_value.__aenter__.return_value.status = 503
        await ws_snapshot.__wrapped__(self.hass, conn, {"id": 2, "camera": "camera_1"})
        conn.send_error.assert_called_once_with(
            2, "watcher_error", "go2rtc snapshot HTTP 503"
        )
        self.assertEqual(state.cached_snapshot(key)[1], previous)

        conn.reset_mock()
        conn.user.is_admin = False
        await ws_cameras.__wrapped__(self.hass, conn, request)
        conn.send_result.assert_not_called()
        conn.send_error.assert_called_once_with(1, "unauthorized", "DVR access denied")

    async def test_snapshot_cache_evicts_least_recently_used_and_replaces_accounting(self):
        state = get_runtime(self.hass)
        with patch(f"custom_components.{DOMAIN}.runtime.SNAPSHOT_CACHE_LIMIT", 12):
            state.store_snapshot("a", 1, {"jpeg": "aaaa"})
            state.store_snapshot("b", 1, {"jpeg": "bbbb"})
            state.cached_snapshot("a")
            state.store_snapshot("c", 1, {"jpeg": "cccccccc"})
            self.assertEqual(list(state.snapshots), ["a", "c"])
            state.store_snapshot("c", 2, {"jpeg": "cc"})
            self.assertEqual(state.snapshot_bytes, 6)

    async def test_manual_snapshot_refresh_bypasses_the_recent_cache(self):
        state = get_runtime(self.hass)
        manager = state.go2rtc = MagicMock(url="http://go2rtc.example:1984")
        manager.ensure = AsyncMock(return_value="camera_1")

        async def frames(_size):
            yield b"\xff\xd8image\xff\xd9"

        response = self.requests.return_value.__aenter__.return_value
        response.status = 200
        response.content.iter_chunked = frames
        conn = MagicMock(user=SimpleNamespace(is_active=True, is_admin=True))
        request = {"id": 1, "type": f"{DOMAIN}/snapshot", "camera": "camera_1"}
        before = self.requests.call_count
        clock = SimpleNamespace(
            time=MagicMock(side_effect=[1000.1, 1000.2]), monotonic=time.monotonic
        )
        with patch(f"custom_components.{DOMAIN}.websocket.time", clock):
            await ws_snapshot.__wrapped__(self.hass, conn, ws_snapshot._ws_schema(request))
            first = conn.send_result.call_args.args[1]
            await ws_snapshot.__wrapped__(self.hass, conn, ws_snapshot._ws_schema(request))
            self.assertEqual(conn.send_result.call_args.args[1], first)
            self.assertEqual(self.requests.call_count, before + 1)

            forced = ws_snapshot._ws_schema({**request, "force": True})
            await ws_snapshot.__wrapped__(self.hass, conn, forced)
            fresh = conn.send_result.call_args.args[1]
            self.assertEqual(self.requests.call_count, before + 2)
            self.assertEqual(fresh["jpeg"], first["jpeg"])
            self.assertEqual(fresh["timestamp"], 1000.2)
            self.assertGreater(fresh["timestamp"], first["timestamp"])
            self.assertEqual(state.cached_snapshot((manager.url, "camera_1"))[1], fresh)

    async def test_parallel_snapshot_requests_share_camera_and_use_six_slots(self):
        state = get_runtime(self.hass)
        manager = state.go2rtc = MagicMock(url="http://go2rtc.example:1984")
        manager.ensure = AsyncMock(side_effect=lambda name: name)
        cameras = [f"camera_{i}" for i in range(7)]
        started = []
        six_started = asyncio.Event()
        release = asyncio.Event()

        async def frames(_size):
            await release.wait()
            yield b"\xff\xd8image\xff\xd9"

        def capture(_url, *, params, **kwargs):
            started.append(params["src"])
            if len(started) == 6:
                six_started.set()
            response = MagicMock(status=200)
            response.content.iter_chunked = frames
            context = MagicMock()
            context.__aenter__.return_value = response
            return context

        self.requests.side_effect = capture
        conn = MagicMock(user=SimpleNamespace(is_active=True, is_admin=True))
        tasks = [
            asyncio.create_task(
                ws_snapshot.__wrapped__(self.hass, conn, {"id": i, "camera": name})
            )
            for i, name in enumerate([cameras[0], *cameras], 1)
        ]
        try:
            await asyncio.wait_for(six_started.wait(), 2)
            self.assertCountEqual(started, cameras[:6])
        finally:
            release.set()
            await asyncio.gather(*tasks)
        self.assertCountEqual(started, cameras)
        self.assertEqual(conn.send_result.call_count, len(tasks))

    async def test_concurrent_inventory_and_archive_requests_share_work(self):
        state = get_runtime(self.hass)
        before = self.requests.call_count
        await asyncio.gather(state.api.cameras(), state.api.camera_inventory())
        self.assertEqual(self.requests.call_count, before + 1)
        await state.api.cameras()
        self.assertEqual(self.requests.call_count, before + 2)

        state.api.preview = AsyncMock(return_value=(b"example", 1))
        conn = MagicMock(user=SimpleNamespace(is_active=True, is_admin=True))
        request = {"id": 1, "camera": "camera_1", "timestamp": 1}
        await asyncio.gather(
            ws_preview.__wrapped__(self.hass, conn, request),
            ws_preview.__wrapped__(self.hass, conn, {**request, "id": 2}),
        )
        state.api.preview.assert_awaited_once_with("camera_1", 1)
        self.assertEqual(conn.send_result.call_count, 2)
        for _ in range(3):
            await state.preview_gate.acquire()
        try:
            await asyncio.wait_for(ws_preview.__wrapped__(self.hass, conn, request), 2)
        finally:
            for _ in range(3):
                state.preview_gate.release()
        self.assertEqual(conn.send_result.call_count, 3)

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

    async def test_go2rtc_token_rejection_stops_sync_and_prompts_for_reauth(self):
        response = self.requests.return_value.__aenter__.return_value
        response.status = 401
        with patch.object(Go2RTC, "request", new_callable=AsyncMock) as request:
            request.return_value = {}
            self.hass.config_entries.async_update_entry(
                self.entry, options={"go2rtc_url": "http://go2rtc.example:1984"}
            )
            await self.hass.async_block_till_done()
            original_runtime = get_runtime(self.hass)
            await asyncio.wait_for(asyncio.shield(original_runtime.sync_task), 2)
            await self.hass.async_block_till_done()
            [flow] = self.hass.config_entries.flow.async_progress_by_handler(DOMAIN)
            self.assertEqual(flow["step_id"], "reauth_confirm")
            request.assert_not_awaited()

            response.status = 403
            result = await self.hass.config_entries.flow.async_configure(
                flow["flow_id"], {"token": "rejected"}
            )
            self.assertEqual(result["errors"], {"token": "invalid_auth"})
            self.assertEqual(self.entry.data["token"], "original")
            self.assertIs(get_runtime(self.hass), original_runtime)

            synced = asyncio.Event()

            async def go2rtc_request(method, params=None):
                if method == "PATCH":
                    synced.set()
                return {}

            request.side_effect = go2rtc_request
            response.status = 200
            result = await self.hass.config_entries.flow.async_configure(
                flow["flow_id"], {"token": " replacement "}
            )
            self.assertEqual(result["reason"], "reauth_successful")
            await asyncio.wait_for(synced.wait(), 2)
            self.assertEqual(
                self.hass.config_entries.async_entries(DOMAIN), [self.entry]
            )
            self.assertEqual(self.entry.data["watcher_url"], SETTINGS["watcher_url"])
            self.assertEqual(
                self.entry.options["go2rtc_url"], "http://go2rtc.example:1984"
            )
            self.assertEqual(get_runtime(self.hass).api.token, "replacement")
            self.assertFalse(get_runtime(self.hass).sync_task.done())
            await self.hass.config_entries.async_unload(self.entry.entry_id)

    async def test_go2rtc_sync_caps_backoff_and_resets_after_recovery(self):
        failure = WatcherError("go2rtc GET HTTP 403")
        manager = SimpleNamespace(
            sync=AsyncMock(
                side_effect=[failure] * 5 + [None, failure, asyncio.CancelledError]
            )
        )
        entry = MagicMock()
        sleep = AsyncMock()
        with patch(f"custom_components.{DOMAIN}.asyncio", sleep=sleep):
            with self.assertRaises(asyncio.CancelledError):
                await _sync_go2rtc(self.hass, entry, manager)
        self.assertEqual(
            sleep.await_args_list,
            [call(delay) for delay in (60, 120, 240, 300, 300, 30, 60)],
        )
        entry.async_start_reauth.assert_not_called()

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
