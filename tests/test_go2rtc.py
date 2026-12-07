import importlib
import pathlib
import sys
import types
import unittest
from urllib.parse import parse_qs, urlsplit

# Import the pure API modules without loading HA-specific __init__.py.
PACKAGE = "watcher_test_package"
pkg = types.ModuleType(PACKAGE)
pkg.__path__ = [
    str(pathlib.Path(__file__).parents[1] / "custom_components/flussonic_watcher_dvr")
]
sys.modules[PACKAGE] = pkg
mod = importlib.import_module(PACKAGE + ".go2rtc")
api = importlib.import_module(PACKAGE + ".api")


def camera(
    name="test.kamera.05-hash", token="example+token/&", endpoint="https://stream.example"
):
    return {
        "name": name,
        "stats": {
            "streaming_endpoint": endpoint,
            "playback_token": token,
        },
    }


class FakeWatcher:
    def __init__(self):
        self.cameras = [camera()]
        self.complete = True
        self.fail = False

    async def camera_inventory(self):
        if self.fail:
            raise api.WatcherError("Watcher unavailable")
        return self.cameras, self.complete


class FakeGo2RTC(mod.Go2RTC):
    def __init__(self, watcher):
        super().__init__(watcher, "http://go2rtc.home:1984", "entry1")
        self.remote = {"other_camera": "unmanaged"}
        self.calls = []
        self.fail_patch = False

    async def request(self, method, params=None):
        self.calls.append((method, params))
        if method == "GET":
            return dict(self.remote)
        if method == "PATCH":
            if self.fail_patch:
                raise api.WatcherError("go2rtc unavailable")
            self.remote[params["name"]] = params["src"]
        if method == "DELETE":
            self.remote.pop(params["src"], None)


class RegistrationTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.w = FakeWatcher()
        self.g = FakeGo2RTC(self.w)
        self.name = self.w.cameras[0]["name"]
        self.alias = self.g.alias(self.name)

    async def test_create_and_skip_unchanged(self):
        self.assertEqual(await self.g.ensure(self.name), self.alias)
        self.assertTrue(self.alias.startswith("watcher_"))
        self.assertIn(self.alias, self.g.remote)
        await self.g.sync(force=True)
        self.assertEqual([x[0] for x in self.g.calls], ["GET", "PATCH", "GET"])

    async def test_token_rotation(self):
        await self.g.sync()
        self.w.cameras = [camera(token="new")]
        await self.g.sync(force=True)
        self.assertEqual(
            parse_qs(
                urlsplit(self.g.remote[self.alias].removeprefix("flussonic:")).query
            ),
            {"token": ["new"]},
        )

    async def test_each_camera_uses_its_own_streamer(self):
        other = "camera_2"
        self.w.cameras.append(
            camera(other, token="second", endpoint="https://other.example:8443/media/")
        )
        await self.g.sync()
        self.assertTrue(
            self.g.remote[self.alias].startswith("flussonic:wss://stream.example/")
        )
        self.assertEqual(
            self.g.remote[self.g.alias(other)],
            "flussonic:wss://other.example:8443/media/camera_2/mse_ld?token=second",
        )

    async def test_restart(self):
        await self.g.sync()
        self.g.remote.clear()
        await self.g.sync(force=True)
        self.assertIn(self.alias, self.g.remote)

    async def test_remove_owned_only(self):
        await self.g.sync()
        self.w.cameras = []
        await self.g.sync(force=True)
        self.assertEqual(self.g.remote, {"other_camera": "unmanaged"})

    async def test_incomplete_inventory_never_deletes(self):
        await self.g.sync()
        self.w.cameras = []
        self.w.complete = False
        await self.g.sync(force=True)
        self.assertIn(self.alias, self.g.remote)
        with self.assertRaises(api.WatcherError):
            await self.g.ensure(self.name)

    async def test_api_error_does_not_delete(self):
        await self.g.sync()
        self.w.fail = True
        with self.assertRaises(api.WatcherError):
            await self.g.sync(force=True)
        self.assertIn(self.alias, self.g.remote)

    async def test_failed_patch_retried(self):
        self.g.fail_patch = True
        with self.assertRaises(api.WatcherError):
            await self.g.sync()
        self.g.fail_patch = False
        await self.g.sync()
        self.assertIn(self.alias, self.g.remote)

    async def test_new_manager_cleans_stale_owned(self):
        await self.g.sync()
        self.w.cameras = [camera("new.kamera.05-hash")]
        new = FakeGo2RTC(self.w)
        new.remote = dict(self.g.remote)
        await new.sync()
        self.assertNotIn(self.alias, new.remote)
        self.assertIn("other_camera", new.remote)

    async def test_close_only_owned(self):
        await self.g.sync()
        await self.g.close()
        self.assertEqual(self.g.remote, {"other_camera": "unmanaged"})
        with self.assertRaises(api.WatcherError):
            await self.g.sync()

    def test_namespace_and_collision(self):
        self.assertNotEqual(
            self.g.alias("a.kamera.05-x"), self.g.alias("b.kamera.05-x")
        )
        self.assertFalse(
            self.g.owns(mod.managed_alias(mod.namespace("other-entry"), self.name))
        )

    def test_source_validation(self):
        url = mod.source_url(camera())
        p = urlsplit(url.removeprefix("flussonic:"))
        self.assertEqual(p.scheme, "wss")
        self.assertEqual(p.path, "/test.kamera.05-hash/mse_ld")
        self.assertEqual(parse_qs(p.query), {"token": ["example+token/&"]})
        with self.assertRaises(api.WatcherError):
            mod.source_url(camera("../bad"))
        for endpoint in (
            None,
            "http://stream.example",
            "https://user@stream.example",
            "https://stream.example/media?other=1",
            "https://stream.example/%2e%2e",
        ):
            with self.subTest(endpoint=endpoint), self.assertRaises(api.WatcherError):
                mod.source_url(camera(endpoint=endpoint))

    def test_go2rtc_origin(self):
        self.assertEqual(
            mod.validate_go2rtc("http://go2rtc.home:1984/"), "http://go2rtc.home:1984"
        )
        for url in [
            "file:///tmp/x",
            "http://user:pass@host",
            "http://host/api",
            "http://host/?x=1",
            "https://host/#x",
        ]:
            with self.assertRaises(ValueError):
                mod.validate_go2rtc(url)
