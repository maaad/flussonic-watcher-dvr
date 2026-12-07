"""WebSocket API for the DVR dashboard card."""

import asyncio
import base64
import time

import voluptuous as vol
from homeassistant.components import websocket_api

from .api import WatcherError, check_media
from .media import MAX_SESSIONS, TTL, Playback, prune
from .runtime import get_runtime


def access(hass, conn, msg):
    state = get_runtime(hass)
    if (
        not conn.user
        or not conn.user.is_active
        or (not conn.user.is_admin and (state is None or not state.allow_non_admin))
    ):
        conn.send_error(msg["id"], "unauthorized", "DVR access denied")
        return None
    if state is None:
        conn.send_error(msg["id"], "not_ready", "Configure Flussonic Watcher")
        return None
    return state


def fail(conn, msg, exc):
    conn.send_error(
        msg["id"],
        "watcher_error",
        str(exc) if isinstance(exc, WatcherError) else "Watcher request failed",
    )


@websocket_api.websocket_command(
    {vol.Required("type"): "flussonic_watcher_dvr/cameras"}
)
@websocket_api.async_response
async def ws_cameras(hass, conn, msg):
    state = access(hass, conn, msg)
    if not state:
        return
    try:
        streams = await state.api.cameras()
        conn.send_result(
            msg["id"],
            [
                {
                    "name": s["name"],
                    "title": s.get("title", s["name"]),
                    "alias": state.go2rtc.alias(s["name"]) if state.go2rtc else None,
                    "group": " / ".join(
                        p.get("title", "") for p in s.get("path", [])[1:]
                    ),
                    "dvr_from": s.get("stats", {}).get("dvr_info", {}).get("from"),
                }
                for s in streams
            ],
        )
    except Exception as exc:
        fail(conn, msg, exc)


@websocket_api.websocket_command(
    {vol.Required("type"): "flussonic_watcher_dvr/live", vol.Required("camera"): str}
)
@websocket_api.async_response
async def ws_live(hass, conn, msg):
    state = access(hass, conn, msg)
    if not state:
        return
    try:
        manager = state.go2rtc
        if not manager:
            raise WatcherError("Configure go2rtc URL in integration options")
        # Check the registry again at opening Live, including after a container restart.
        alias = await manager.ensure(msg["camera"], force=True)
        conn.send_result(msg["id"], {"alias": alias})
    except Exception as exc:
        fail(conn, msg, exc)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "flussonic_watcher_dvr/snapshot",
        vol.Required("camera"): str,
    }
)
@websocket_api.async_response
async def ws_snapshot(hass, conn, msg):
    state = access(hass, conn, msg)
    if not state:
        return
    try:
        manager = state.go2rtc
        if not manager:
            raise WatcherError("Configure go2rtc URL in integration options")
        alias = await manager.ensure(msg["camera"])
        url = manager.url
        key = (url, alias)
        # Only known Watcher camera aliases can reach go2rtc; never accept a client URL.
        if len(state.snapshot_locks) > 256 and key not in state.snapshot_locks:
            raise WatcherError("Snapshot cache limit; reload integration")
        lock = state.snapshot_locks.setdefault(key, asyncio.Lock())
        async with lock:
            cached = state.snapshots.get(key)
            if cached and time.monotonic() - cached[0] < 30:
                conn.send_result(msg["id"], cached[1])
                return
            async with state.snapshot_gate:
                async with state.api.session.get(
                    url + "/api/frame.jpeg",
                    params={"src": alias, "width": 480},
                    allow_redirects=False,
                    timeout=15,
                ) as response:
                    if response.status != 200:
                        raise WatcherError(f"go2rtc snapshot HTTP {response.status}")
                    body = bytearray()
                    async for chunk in response.content.iter_chunked(65536):
                        body.extend(chunk)
                        if len(body) > 1024 * 1024:
                            raise WatcherError("Snapshot too large")
                    if not body.startswith(b"\xff\xd8") or not body.endswith(
                        b"\xff\xd9"
                    ):
                        raise WatcherError("go2rtc did not return JPEG")
                    result = {
                        "jpeg": base64.b64encode(body).decode("ascii"),
                        "timestamp": int(time.time()),
                    }
                state.snapshots[key] = (time.monotonic(), result)
            conn.send_result(msg["id"], result)
    except Exception as exc:
        fail(conn, msg, exc)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "flussonic_watcher_dvr/preview",
        vol.Required("camera"): str,
        vol.Required("timestamp"): int,
    }
)
@websocket_api.async_response
async def ws_preview(hass, conn, msg):
    state = access(hass, conn, msg)
    if not state:
        return
    t = msg["timestamp"]
    if not 0 < t <= int(time.time()):
        conn.send_error(msg["id"], "invalid_range", "Invalid preview timestamp")
        return
    api = state.api
    key = (msg["camera"], t)
    try:
        async with state.preview_gate:
            if get_runtime(hass) is not state:
                raise WatcherError("Integration reloaded")
            cache = state.previews
            cached = cache.get(key)
            if cached and time.monotonic() - cached[0] < 120:
                cache.move_to_end(key)
                result = cached[1]
            else:
                body, actual = await api.preview(msg["camera"], t)
                if get_runtime(hass) is not state:
                    raise WatcherError("Integration reloaded")
                result = {
                    "mp4": base64.b64encode(body).decode("ascii"),
                    "timestamp": actual,
                }
                cache[key] = (time.monotonic(), result)
                cache.move_to_end(key)
                while len(cache) > 32:
                    cache.popitem(last=False)
        conn.send_result(msg["id"], result)
    except Exception as exc:
        fail(conn, msg, exc)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "flussonic_watcher_dvr/timeline",
        vol.Required("camera"): str,
        vol.Required("start"): int,
        vol.Required("end"): int,
    }
)
@websocket_api.async_response
async def ws_timeline(hass, conn, msg):
    state = access(hass, conn, msg)
    if not state:
        return
    start, end = msg["start"], msg["end"]
    if not 0 < start < end or end - start > 90000:
        conn.send_error(msg["id"], "invalid_range", "Select one day")
        return
    try:
        ranges = await state.api.ranges(msg["camera"], start, end)
        try:
            events, more = await state.api.episodes(msg["camera"], start, end)
            warning = None
        except Exception:
            events, more, warning = [], False, "Events unavailable"
        conn.send_result(
            msg["id"],
            {
                "ranges": ranges,
                "events": events,
                "events_truncated": more,
                "warning": warning,
            },
        )
    except Exception as exc:
        fail(conn, msg, exc)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "flussonic_watcher_dvr/play",
        vol.Required("camera"): str,
        vol.Required("start"): int,
        vol.Optional("quality", default="auto"): vol.In(["auto", "v1", "v2"]),
    }
)
@websocket_api.async_response
async def ws_play(hass, conn, msg):
    state = access(hass, conn, msg)
    if not state:
        return
    start = msg["start"]
    duration = min(3600, int(time.time()) - start)
    if start <= 0 or duration < 5:
        conn.send_error(
            msg["id"],
            "invalid_range",
            "Select an archive timestamp at least 5 seconds ago",
        )
        return
    try:
        base, token, s = await state.api.camera(msg["camera"])
        earliest = s.get("stats", {}).get("dvr_info", {}).get("from")
        if earliest and start < int(earliest):
            raise WatcherError("Timestamp before available archive")
        if get_runtime(hass) is not state:
            raise WatcherError("Integration reloaded")
        sessions = state.sessions
        prune(sessions)
        if len(sessions) >= MAX_SESSIONS:
            raise WatcherError("Too many active playback sessions")
        playback = Playback(base, token, conn.user.id, time.monotonic() + TTL)
        track = "" if msg["quality"] == "auto" else "tracks-" + msg["quality"] + "/"
        url = check_media(base + track + f"index-{start}-{duration}.fmp4.m3u8", base)
        path = playback.register(url)
        sessions[playback.sid] = playback
        conn.send_result(
            msg["id"],
            {
                "url": path,
                "session": playback.sid,
                "start": start,
                "duration": duration,
            },
        )
    except Exception as exc:
        fail(conn, msg, exc)


@websocket_api.websocket_command(
    {vol.Required("type"): "flussonic_watcher_dvr/close", vol.Required("session"): str}
)
@websocket_api.async_response
async def ws_close(hass, conn, msg):
    state = get_runtime(hass)
    if state is not None:
        playback = state.sessions.get(msg["session"])
        if playback and conn.user and playback.owner == conn.user.id:
            state.sessions.pop(playback.sid, None)
    conn.send_result(msg["id"])


def async_register_commands(hass):
    for command in (
        ws_cameras,
        ws_live,
        ws_snapshot,
        ws_preview,
        ws_timeline,
        ws_play,
        ws_close,
    ):
        websocket_api.async_register_command(hass, command)
