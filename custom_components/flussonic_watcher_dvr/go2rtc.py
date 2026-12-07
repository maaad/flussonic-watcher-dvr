"""Manage ephemeral go2rtc streams in a reserved per-entry namespace."""

import asyncio
import hashlib
import re
import time
from urllib.parse import urlencode, urlsplit, urlunsplit

from .api import WatcherError, camera_alias, origin

SYNC_TTL = 30


def validate_go2rtc(url):
    u = urlsplit(url)
    if (
        u.scheme not in ("http", "https")
        or not u.hostname
        or u.username
        or u.password
        or u.query
        or u.fragment
        or u.path not in ("", "/")
    ):
        raise ValueError("Enter an HTTP(S) go2rtc origin without credentials or path")
    _ = u.port
    return url.rstrip("/")


def namespace(entry_id):
    return "watcher_" + hashlib.sha256(entry_id.encode()).hexdigest()[:12] + "_"


def managed_alias(prefix, name):
    label = camera_alias(name)
    label = re.sub(r"[^a-zA-Z0-9_]", "_", label)[:40]
    return prefix + label + "_" + hashlib.sha256(name.encode()).hexdigest()[:12]


def source_url(stream, streamer):
    # Use the configured, trusted streamer only. Never accept a URL from a browser.
    camera_alias(stream["name"])  # validate path segment
    if origin(stream["stats"]["streaming_endpoint"]) != origin(streamer):
        raise WatcherError("Unexpected streamer origin")
    u = urlsplit(streamer)
    if u.path not in ("", "/") or u.query or u.fragment:
        raise WatcherError("Streamer must be an HTTPS origin")
    return "flussonic:" + urlunsplit(
        (
            "wss",
            u.netloc,
            "/" + stream["name"] + "/mse_ld",
            urlencode({"token": stream["stats"]["playback_token"]}),
            "",
        )
    )


class Go2RTC:
    def __init__(self, watcher, url, entry_id):
        self.watcher = watcher
        self.url = validate_go2rtc(url)
        self.prefix = namespace(entry_id)
        self._lock = asyncio.Lock()
        self._sources = {}
        self._cameras = {}
        self._last = 0
        self._closed = False

    def alias(self, name):
        return managed_alias(self.prefix, name)

    def owns(self, name):
        return bool(
            re.fullmatch(
                re.escape(self.prefix) + r"[A-Za-z0-9_]{1,40}_[0-9a-f]{12}", name
            )
        )

    async def request(self, method, params=None):
        try:
            async with self.watcher.session.request(
                method,
                self.url + "/api/streams",
                params=params,
                timeout=15,
                allow_redirects=False,
            ) as response:
                if response.status not in (200, 204):
                    raise WatcherError(f"go2rtc {method} HTTP {response.status}")
                if method == "GET":
                    data = await response.json(content_type=None)
                    if not isinstance(data, dict):
                        raise WatcherError("Invalid go2rtc stream list")
                    return data
        except WatcherError:
            raise
        except Exception:
            # aiohttp exceptions may include the URL containing the playback token.
            raise WatcherError(f"go2rtc {method} request failed") from None

    async def sync(self, *, force=False):
        async with self._lock:
            if self._closed:
                raise WatcherError("go2rtc manager unloaded")
            if not force and self._last and time.monotonic() - self._last < SYNC_TTL:
                return list(self._cameras.values())
            self._last = 0  # failed reconciliations must be retried
            cameras, complete = await self.watcher.camera_inventory()
            desired = {
                self.alias(s["name"]): source_url(s, self.watcher.streamer)
                for s in cameras
            }
            if len(desired) != len(cameras):
                raise WatcherError("Duplicate camera alias")
            current = await self.request("GET")
            # Never PATCH unchanged streams, especially if a viewer is attached.
            # The digest also avoids relying on go2rtc returning unmasked URLs.
            for alias, source in desired.items():
                digest = hashlib.sha256(source.encode()).hexdigest()
                if alias not in current or self._sources.get(alias) != digest:
                    await self.request("PATCH", {"name": alias, "src": source})
                    self._sources[alias] = digest
            if complete:
                for alias in current.keys() - desired.keys():
                    if self.owns(alias):
                        await self.request("DELETE", {"src": alias})
                        self._sources.pop(alias, None)
            self._cameras = {s["name"]: s for s in cameras}
            self._last = time.monotonic()
            return list(self._cameras.values())

    async def ensure(self, name, *, force=False):
        await self.sync(force=force)
        if name not in self._cameras:
            raise WatcherError("Camera unavailable or access denied")
        return self.alias(name)

    async def close(self):
        async with self._lock:
            self._closed = True
            # Only this entry's reserved names. DELETE also removes YAML entries
            # if present; never use this namespace for manually configured streams.
            current = await self.request("GET")
            for alias in current:
                if self.owns(alias):
                    await self.request("DELETE", {"src": alias})
