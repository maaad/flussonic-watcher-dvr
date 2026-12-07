import importlib.util
import pathlib
import unittest
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

spec = importlib.util.spec_from_file_location(
    "watcher_preview_api",
    pathlib.Path(__file__).parents[1]
    / "custom_components/flussonic_watcher_dvr/api.py",
)
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)
BASE = "https://media.example/camera/"
TS = 1796599455
MP4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00"


class RedirectTests(unittest.TestCase):
    def test_har_redirect(self):
        for shift in range(1, 6):
            target = f"{BASE}{TS - shift}-preview.mp4?token=UNTRUSTED"
            self.assertEqual(
                api.preview_redirect(target, BASE + f"{TS}-preview.mp4", BASE, TS),
                (BASE + f"{TS - shift}-preview.mp4", TS - shift),
            )

    def test_relative_redirect(self):
        self.assertEqual(
            api.preview_redirect(
                f"{TS - 4}-preview.mp4?token=SECRET",
                BASE + f"{TS}-preview.mp4",
                BASE,
                TS,
            ),
            (BASE + f"{TS - 4}-preview.mp4", TS - 4),
        )

    def test_bad_redirect(self):
        for target in [
            f"https://evil.example/camera/{TS}-preview.mp4",
            f"https://media.example/other/{TS}-preview.mp4",
            BASE + f"{TS + 1}-preview.mp4",
            BASE + f"{TS - 6}-preview.mp4",
            BASE + f"{TS}-preview.mp4?redirect=x",
            BASE + "ranges.json",
            BASE + f"%2e%2e/{TS}-preview.mp4",
            f"https://user@media.example/camera/{TS}-preview.mp4",
        ]:
            with self.subTest(target=target), self.assertRaises(api.WatcherError):
                api.preview_redirect(target, BASE + f"{TS}-preview.mp4", BASE, TS)


class Response:
    def __init__(self, status, body=b"", headers=None):
        self.status = status
        self.body = body
        self.headers = headers or {}
        self.content = self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def iter_chunked(self, n):
        for i in range(0, len(self.body), n):
            yield self.body[i : i + n]


class Session:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return next(self.responses)


class PreviewTests(unittest.IsolatedAsyncioTestCase):
    def watcher(self, responses):
        session = Session(responses)
        watcher = api.Watcher(
            session,
            "https://watcher.example",
            "BEARER",
            BASE.rstrip("/").rsplit("/", 1)[0],
        )
        watcher.camera = AsyncMock(
            return_value=(
                BASE,
                "PLAYBACK",
                {"stats": {"dvr_info": {"from": TS - 3600}}},
            )
        )
        return watcher, session

    async def test_redirect_followed_without_bearer(self):
        w, s = self.watcher(
            [
                Response(
                    302,
                    headers={
                        "Location": BASE + f"{TS - 4}-preview.mp4?token=UNTRUSTED"
                    },
                ),
                Response(200, MP4),
            ]
        )
        self.assertEqual(await w.preview("camera", TS), (MP4, TS - 4))
        self.assertEqual(len(s.calls), 2)
        for url, kw in s.calls:
            self.assertEqual(parse_qs(urlsplit(url).query), {"token": ["PLAYBACK"]})
            self.assertFalse(kw["allow_redirects"])
            self.assertNotIn("Authorization", kw["headers"])

    async def test_reject_cross_camera(self):
        w, s = self.watcher(
            [
                Response(
                    302,
                    headers={
                        "Location": f"https://media.example/other/{TS}-preview.mp4"
                    },
                )
            ]
        )
        with self.assertRaises(api.WatcherError):
            await w.preview("camera", TS)
        self.assertEqual(len(s.calls), 1)

    async def test_reject_bad_payload(self):
        for payload in [b"<html>Access denied</html>", MP4 + b"0" * (1024 * 1024)]:
            w, _ = self.watcher([Response(200, payload)])
            with self.assertRaises(api.WatcherError):
                await w.preview("camera", TS)

    async def test_dvr_boundary(self):
        w, s = self.watcher([])
        with self.assertRaises(api.WatcherError):
            await w.preview("camera", TS - 3601)
        self.assertEqual(s.calls, [])

    async def test_redirect_limit(self):
        w, s = self.watcher(
            [Response(302, headers={"Location": f"{TS}-preview.mp4"}) for _ in range(3)]
        )
        with self.assertRaises(api.WatcherError):
            await w.preview("camera", TS)
        self.assertEqual(len(s.calls), 3)
