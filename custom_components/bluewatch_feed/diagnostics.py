"""Diagnostics for BlueWatch Feed."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from . import BlueWatchFeedConfigEntry
from .feed import listener_name


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: BlueWatchFeedConfigEntry
) -> dict[str, Any]:
    """Return counts only: no token, and no device addresses or names."""
    feed = entry.runtime_data
    return {
        "delivered": feed.delivered,
        "skipped_by_bluewatch": feed.skipped,
        "last_success": feed.last_success,
        "last_error": feed.last_error,
        "devices_per_listener": {
            listener_name(scanner.name, scanner.source): len(
                scanner.discovered_device_timestamps
            )
            for scanner in feed.scanners()
        },
    }
