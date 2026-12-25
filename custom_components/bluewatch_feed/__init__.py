"""BlueWatch Feed: send Bluetooth proxy readings to a BlueWatch server."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_TOKEN, CONF_URL
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DOMAIN
from .feed import BlueWatchFeed

type BlueWatchFeedConfigEntry = ConfigEntry[BlueWatchFeed]


async def async_setup_entry(
    hass: HomeAssistant, entry: BlueWatchFeedConfigEntry
) -> bool:
    """Start the feed. BlueWatch may be down; the feed keeps retrying."""
    feed = BlueWatchFeed(
        hass,
        async_get_clientsession(hass),
        entry.data[CONF_URL],
        entry.data[CONF_TOKEN],
    )
    entry.runtime_data = feed
    entry.async_create_background_task(hass, feed.run(), DOMAIN)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: BlueWatchFeedConfigEntry
) -> bool:
    """Stop the feed. Home Assistant cancels the entry's background task."""
    return True
