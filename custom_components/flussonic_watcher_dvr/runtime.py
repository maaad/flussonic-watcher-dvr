"""Live state owned by the active config entry."""

import asyncio
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .api import Watcher
from .const import DOMAIN
from .go2rtc import Go2RTC

if TYPE_CHECKING:
    from .media import Playback

SNAPSHOT_CACHE_LIMIT = 16 * 1024 * 1024


@dataclass
class RuntimeData:
    api: Watcher
    allow_non_admin: bool
    go2rtc: Go2RTC | None = None
    sync_task: asyncio.Task | None = None
    sessions: dict[str, "Playback"] = field(default_factory=dict)
    snapshots: OrderedDict = field(default_factory=OrderedDict)
    snapshot_bytes: int = 0
    snapshot_gate: asyncio.Semaphore = field(
        default_factory=lambda: asyncio.Semaphore(6)
    )
    snapshot_requests: dict = field(default_factory=dict)
    previews: OrderedDict = field(default_factory=OrderedDict)
    preview_requests: dict = field(default_factory=dict)
    preview_gate: asyncio.Semaphore = field(
        default_factory=lambda: asyncio.Semaphore(3)
    )

    def cached_snapshot(self, key):
        cached = self.snapshots.get(key)
        if cached is not None:
            self.snapshots.move_to_end(key)
        return cached

    def store_snapshot(self, key, recorded, result):
        previous = self.snapshots.pop(key, None)
        if previous is not None:
            self.snapshot_bytes -= len(previous[1]["jpeg"])
        self.snapshots[key] = (recorded, result)
        self.snapshot_bytes += len(result["jpeg"])
        while self.snapshot_bytes > SNAPSHOT_CACHE_LIMIT:
            _, (_, evicted) = self.snapshots.popitem(last=False)
            self.snapshot_bytes -= len(evicted["jpeg"])


type WatcherConfigEntry = ConfigEntry[RuntimeData]


def get_runtime(hass: HomeAssistant) -> RuntimeData | None:
    entry: WatcherConfigEntry | None = hass.data.get(DOMAIN)
    return entry.runtime_data if entry is not None else None
