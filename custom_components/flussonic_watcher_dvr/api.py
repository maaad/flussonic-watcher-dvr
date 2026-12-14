"""Watcher API and constrained, token-free HLS playlist rewriting."""

import asyncio
import re
from urllib.parse import parse_qsl, quote, urlencode, urljoin, urlsplit, urlunsplit


def camera_alias(name):
    if not re.fullmatch(r"[A-Za-z0-9._-]+", name) or name in (".", ".."):
        raise WatcherError("Unsupported camera name")
    match = re.search(r"kamera\.(\d+)", name)
    return f"camera_{match[1]}" if match else name


class WatcherError(Exception):
    pass


class WatcherAuthError(WatcherError):
    """Watcher rejected the Bearer token."""


async def share_request(pending, key, load):
    task = pending.get(key)
    if task is None or task.done():
        task = pending[key] = asyncio.create_task(load())

        def finish(completed):
            if pending.get(key) is completed:
                del pending[key]
            if not completed.cancelled():
                completed.exception()

        task.add_done_callback(finish)
    # A disconnected client must not cancel the request shared by other callers.
    return await asyncio.shield(task)


def origin(url):
    u = urlsplit(url)
    if u.scheme != "https" or not u.hostname or u.username or u.password or u.fragment:
        raise WatcherError("HTTPS URL required")
    return u.scheme, u.netloc.lower()


def streamer_endpoint(url):
    if not isinstance(url, str) or re.search(r"[\s\x00-\x1f\x7f\\]", url):
        raise WatcherError("Invalid streamer URL")
    endpoint = url.rstrip("/")
    origin(endpoint)
    parsed = urlsplit(endpoint)
    if (
        "@" in parsed.netloc
        or "%" in parsed.netloc
        or "?" in endpoint
        or "#" in endpoint
        or not re.fullmatch(r"(?:/[A-Za-z0-9._~-]+)*", parsed.path)
        or any(part in (".", "..") for part in parsed.path.split("/"))
    ):
        raise WatcherError("Invalid streamer URL")
    _ = parsed.port
    return endpoint


def camera_base(stream):
    name = stream.get("name")
    if not isinstance(name, str):
        raise WatcherError("Invalid camera name")
    camera_alias(name)  # Validate the path segment.
    endpoint = streamer_endpoint((stream.get("stats") or {}).get("streaming_endpoint"))
    return f"{endpoint}/{quote(name, safe='')}/"


def with_token(url, token):
    u = urlsplit(url)
    q = [(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if k != "token"]
    return urlunsplit(
        (u.scheme, u.netloc, u.path, urlencode(q + [("token", token)]), "")
    )


def clean_url(url):
    u = urlsplit(url)
    return urlunsplit(
        (
            u.scheme,
            u.netloc,
            u.path,
            urlencode(
                [
                    (k, v)
                    for k, v in parse_qsl(u.query, keep_blank_values=True)
                    if k != "token"
                ]
            ),
            "",
        )
    )


def check_media(url, base):
    u, b = urlsplit(url), urlsplit(base)
    if (
        origin(url) != origin(base)
        or not u.path.startswith(b.path)
        or "%" in u.path
        or "\\" in u.path
        or any(p in (".", "..") for p in u.path.split("/"))
    ):
        raise WatcherError("Unexpected media URL")
    relative = u.path[len(b.path) :]
    if not re.fullmatch(
        r"(?:tracks-v[12]/)?(?:index-\d+-\d+\.fmp4\.m3u8|(?:init|dvr)-\d+\.hls\.fmp4)",
        relative,
    ):
        raise WatcherError("Unsupported HLS resource")
    if any(
        k not in ("token", "segment_number")
        or (k == "segment_number" and not v.isdigit())
        for k, v in parse_qsl(u.query, keep_blank_values=True)
    ):
        raise WatcherError("Unexpected media query")
    return clean_url(url)


def preview_redirect(location, current, base, requested):
    """Follow only the observed same-camera keyframe redirect, never arbitrary URLs."""
    target = urljoin(current, location)
    u, b = urlsplit(target), urlsplit(base)
    if origin(target) != origin(base) or not u.path.startswith(b.path):
        raise WatcherError("Unexpected preview redirect")
    match = re.fullmatch(r"(\d+)-preview\.mp4", u.path[len(b.path) :])
    if not match or not 0 <= requested - int(match[1]) <= 5:
        raise WatcherError("Unexpected preview timestamp")
    if any(k != "token" for k, v in parse_qsl(u.query, keep_blank_values=True)):
        raise WatcherError("Unexpected preview query")
    return clean_url(target), int(match[1])


def rewrite_playlist(body, current, base, register):
    if not body.startswith("#EXTM3U"):
        raise WatcherError("Invalid HLS playlist")

    def replace(uri):
        return register(check_media(urljoin(current, uri), base))

    lines = []
    for line in body.splitlines():
        if line.startswith("#"):
            line = re.sub(
                r'URI="([^"]+)"', lambda m: 'URI="' + replace(m.group(1)) + '"', line
            )
        elif line.strip():
            line = replace(line.strip())
        lines.append(line)
    return "\n".join(lines) + "\n"


class Watcher:
    def __init__(self, session, url, token):
        self.session = session
        self.url = url.rstrip("/")
        self.token = token
        self._inventory_requests = {}
        origin(self.url)

    async def json(self, url, *, params=None, watcher=False):
        headers = {"Authorization": "Bearer " + self.token} if watcher else {}
        async with self.session.get(
            url, params=params, headers=headers, allow_redirects=False, timeout=20
        ) as r:
            if watcher and r.status in (401, 403):
                raise WatcherAuthError(
                    f"Watcher rejected the Bearer token (HTTP {r.status})"
                )
            if r.status != 200:
                raise WatcherError(f"Upstream HTTP {r.status}")
            return await r.json(content_type=None)

    async def camera_inventory(self):
        return await share_request(
            self._inventory_requests, "inventory", self._fetch_inventory
        )

    async def _fetch_inventory(self):
        data = await self.json(
            self.url + "/watcher/client-api/v3/streams",
            watcher=True,
            params={"limit": 100},
        )
        raw = data["streams"]
        # Do not delete streams on incomplete inventory (e.g. pagination).
        count = data.get("estimated_count")
        complete = (
            not (data.get("next") or data.get("next_cursor"))
            and isinstance(count, int)
            and count <= len(raw)
        )
        cameras = []
        for stream in raw:
            if (
                not (stream.get("permissions") or {}).get("dvr")
                or stream.get("disabled")
                or not (stream.get("stats") or {}).get("playback_token")
            ):
                continue
            try:
                camera_base(stream)
            except (WatcherError, ValueError):
                continue
            cameras.append(stream)
        return cameras, complete

    async def cameras(self):
        cameras, _ = await self.camera_inventory()
        return cameras

    async def camera(self, name):
        for s in await self.cameras():
            if s["name"] == name:
                return (
                    camera_base(s),
                    s["stats"]["playback_token"],
                    s,
                )
        raise WatcherError("Camera unavailable or access denied")

    async def ranges(self, name, start, end):
        base, token, _ = await self.camera(name)
        data = await self.json(
            base + "ranges.json",
            params={
                "token": token,
                "closed_at_gte": start * 1000,
                "opened_at_lte": end * 1000,
                "limit": 1000,
                "resolution": 0,
            },
        )
        return [
            {"from": int(r["from"]), "duration": int(r["duration"])}
            for r in data["ranges"]
        ]

    async def episodes(self, name, start, end):
        await self.camera(name)
        data = await self.json(
            self.url + "/watcher/client-api/v3/episodes",
            watcher=True,
            params={
                "media": name,
                "sort": "-opened_at",
                "opened_at_gt": start * 1000,
                "opened_at_lte": end * 1000,
                "limit": 100,
            },
        )
        return [
            {
                "from": int(e["opened_at"]) / 1000,
                "to": int(e.get("closed_at") or e["opened_at"]) / 1000,
            }
            for e in data["episodes"]
        ], bool(data.get("next"))

    async def preview(self, name, timestamp):
        base, token, camera = await self.camera(name)
        earliest = camera.get("stats", {}).get("dvr_info", {}).get("from")
        if earliest and timestamp < int(earliest):
            raise WatcherError("Timestamp before available archive")
        current = base + f"{timestamp}-preview.mp4"
        actual = timestamp
        # HAR confirms playback-only requests and a preceding-keyframe redirect.
        # Never forward the Bearer token to the streamer.
        for hop in range(3):
            async with self.session.get(
                with_token(current, token),
                headers={"Accept": "video/mp4", "Accept-Encoding": "identity"},
                allow_redirects=False,
                timeout=15,
            ) as response:
                if response.status in (301, 302, 307, 308):
                    if not response.headers.get("Location"):
                        raise WatcherError("Preview redirect without location")
                    current, actual = preview_redirect(
                        response.headers["Location"], current, base, timestamp
                    )
                    continue
                if response.status != 200:
                    raise WatcherError(f"Preview HTTP {response.status}")
                body = bytearray()
                async for chunk in response.content.iter_chunked(65536):
                    body.extend(chunk)
                    if len(body) > 1024 * 1024:
                        raise WatcherError("Preview too large")
                if len(body) < 16 or body[4:8] != b"ftyp":
                    raise WatcherError("Preview is not MP4")
                return bytes(body), actual
        raise WatcherError("Too many preview redirects")
