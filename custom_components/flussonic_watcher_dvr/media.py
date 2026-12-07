"""Serve time-limited HLS capabilities issued by the WebSocket API."""

import secrets
import time
from dataclasses import dataclass, field

from aiohttp import ClientError, web
from homeassistant.components.http import HomeAssistantView

from .api import WatcherError, rewrite_playlist, with_token
from .runtime import get_runtime

PREFIX = "/api/flussonic_watcher_dvr/media"
TTL = 7200
MAX_SESSIONS = 32
MAX_RESOURCES = 4000


@dataclass
class Playback:
    base: str
    token: str
    owner: str
    expires: float
    sid: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    resources: dict = field(default_factory=dict)
    reverse: dict = field(default_factory=dict)

    def register(self, url):
        if url not in self.reverse:
            if len(self.resources) >= MAX_RESOURCES:
                raise WatcherError("Session resource limit")
            rid = secrets.token_urlsafe(16)
            self.resources[rid] = url
            self.reverse[url] = rid
        return f"{PREFIX}/{self.sid}/{self.reverse[url]}"


def prune(sessions):
    for sid, s in list(sessions.items()):
        if s.expires <= time.monotonic():
            sessions.pop(sid, None)


class MediaView(HomeAssistantView):
    url = PREFIX + "/{sid}/{rid}"
    name = "api:flussonic_watcher_dvr:media"
    # Native <video> cannot send HA Authorization. Only unguessable,
    # time-limited, WS-issued capabilities for pre-registered resources work here.
    requires_auth = False

    def __init__(self, hass):
        self.hass = hass

    async def get(self, request, sid, rid):
        state = get_runtime(self.hass)
        if state is None:
            raise web.HTTPNotFound()
        sessions = state.sessions
        prune(sessions)
        s = sessions.get(sid)
        if not s or rid not in s.resources:
            raise web.HTTPNotFound()
        # Revoked HA accounts cannot continue streaming.
        user = await self.hass.auth.async_get_user(s.owner)
        if (
            not user
            or not user.is_active
            or (not user.is_admin and not state.allow_non_admin)
        ):
            sessions.pop(sid, None)
            raise web.HTTPForbidden()
        if get_runtime(self.hass) is not state or sessions.get(sid) is not s:
            raise web.HTTPNotFound()
        url = s.resources[rid]
        headers = {"Accept-Encoding": "identity"}
        if request.headers.get("Range"):
            headers["Range"] = request.headers["Range"]
        try:
            async with state.api.session.get(
                with_token(url, s.token),
                headers=headers,
                allow_redirects=False,
                timeout=30,
            ) as upstream:
                if upstream.status not in (200, 206):
                    return web.Response(
                        status=502, text=f"Media upstream HTTP {upstream.status}"
                    )
                if url.split("?")[0].endswith(".m3u8"):
                    body = await upstream.content.read(2 * 1024 * 1024 + 1)
                    if len(body) > 2 * 1024 * 1024:
                        raise WatcherError("Playlist too large")
                    # read(n) may return less than n; consume until EOF.
                    while not upstream.content.at_eof():
                        body += await upstream.content.read(65536)
                        if len(body) > 2 * 1024 * 1024:
                            raise WatcherError("Playlist too large")
                    text = rewrite_playlist(
                        body.decode("utf-8"), url, s.base, s.register
                    )
                    return web.Response(
                        text=text,
                        content_type="application/vnd.apple.mpegurl",
                        headers={
                            "Cache-Control": "no-store",
                            "Referrer-Policy": "no-referrer",
                        },
                    )
                out = {
                    "Content-Type": "video/mp4",
                    "Cache-Control": "no-store",
                    "Referrer-Policy": "no-referrer",
                }
                for key in ("Content-Range", "Accept-Ranges", "Content-Length"):
                    if key in upstream.headers:
                        out[key] = upstream.headers[key]
                response = web.StreamResponse(status=upstream.status, headers=out)
                await response.prepare(request)
                async for chunk in upstream.content.iter_chunked(65536):
                    await response.write(chunk)
                await response.write_eof()
                return response
        except (TimeoutError, ClientError, WatcherError, UnicodeError):
            return web.Response(status=502, text="Archive media request failed")
