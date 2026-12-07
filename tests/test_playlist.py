import importlib.util
import pathlib
import unittest
from urllib.parse import parse_qs, urlsplit

spec = importlib.util.spec_from_file_location(
    "watcher_api",
    pathlib.Path(__file__).parents[1]
    / "custom_components/flussonic_watcher_dvr/api.py",
)
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)
BASE = "https://media.example/camera/"


class PlaylistTest(unittest.TestCase):
    def test_master(self):
        urls = []

        def register(url):
            urls.append(url)
            return "/api/proxy/" + str(len(urls))

        body = "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=110000\ntracks-v2/index-123-3600.fmp4.m3u8?token=SECRET\n"
        self.assertIn(
            "/api/proxy/1",
            api.rewrite_playlist(
                body, BASE + "index-123-3600.fmp4.m3u8", BASE, register
            ),
        )
        self.assertEqual(urls, [BASE + "tracks-v2/index-123-3600.fmp4.m3u8"])

    def test_media(self):
        urls = []

        def register(url):
            urls.append(url)
            return "/p/" + str(len(urls))

        body = '#EXTM3U\n#EXT-X-MAP:URI="init-123000.hls.fmp4?token=SECRET"\n#EXTINF:6.0,\ndvr-123000.hls.fmp4?segment_number=1&token=SECRET\n'
        result = api.rewrite_playlist(
            body, BASE + "tracks-v1/index-123-3600.fmp4.m3u8", BASE, register
        )
        self.assertNotIn("SECRET", result)
        self.assertIn('URI="/p/1"', result)
        self.assertEqual(
            urls[1], BASE + "tracks-v1/dvr-123000.hls.fmp4?segment_number=1"
        )
        self.assertEqual(
            parse_qs(urlsplit(api.with_token(urls[1], "NEW")).query),
            {"segment_number": ["1"], "token": ["NEW"]},
        )

    def test_reject(self):
        for url in [
            "https://evil.example/camera/index-1-2.fmp4.m3u8",
            BASE + "../admin",
            BASE + "%2e%2e/index-1-2.fmp4.m3u8",
            BASE + "other/index-1-2.fmp4.m3u8",
            BASE + "index-1-2.fmp4.m3u8?redirect=x",
            BASE + "ranges.json",
        ]:
            with self.subTest(url=url), self.assertRaises(api.WatcherError):
                api.check_media(url, BASE)


class OverviewTest(unittest.TestCase):
    def test_alias(self):
        self.assertEqual(api.camera_alias("example.kamera.05-abc"), "camera_05")
        self.assertEqual(api.camera_alias("camera_1"), "camera_1")
        for name in ["../bad", "https://bad", "..", "camera?src=x"]:
            with self.assertRaises(api.WatcherError):
                api.camera_alias(name)


if __name__ == "__main__":
    unittest.main()
