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


@dataclass
class RuntimeData:
    api: Watcher
    allow_non_admin: bool
    go2rtc: Go2RTC | None = None
    sync_task: asyncio.Task | None = None
    sessions: dict[str, "Playback"] = field(default_factory=dict)
    snapshots: dict = field(default_factory=dict)
    snapshot_gate: asyncio.Semaphore = field(
        default_factory=lambda: asyncio.Semaphore(3)
    )
    snapshot_locks: dict = field(default_factory=dict)
    previews: OrderedDict = field(default_factory=OrderedDict)
    preview_gate: asyncio.Semaphore = field(
        default_factory=lambda: asyncio.Semaphore(3)
    )


type WatcherConfigEntry = ConfigEntry[RuntimeData]


def get_runtime(hass: HomeAssistant) -> RuntimeData | None:
    entry: WatcherConfigEntry | None = hass.data.get(DOMAIN)
    return entry.runtime_data if entry is not None else None
