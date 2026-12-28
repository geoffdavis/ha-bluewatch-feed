"""Forward what every Bluetooth scanner in Home Assistant hears to BlueWatch.

This reads each scanner's own cache instead of subscribing to Home Assistant's
Bluetooth callbacks. Callbacks fire only when a device's payload changes, and
only for the one scanner Home Assistant prefers for it. The caches hold every
scanner's latest signal strength for every device, which is what BlueWatch
needs to draw signal curves and pick the nearest proxy.

It only reads. It never starts a scan, changes a scanner's mode or connects.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Iterable, Iterator
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout

from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant, callback

from .const import (
    HEARD_PATH,
    HELLO_PATH,
    MAX_AGE,
    MAX_BACKOFF,
    MAX_BATCH,
    MAX_BATCH_BYTES,
    MAX_BLOB_BYTES,
    MAX_LISTENER,
    MAX_MAP_ENTRIES,
    MAX_NAME,
    MAX_UUIDS,
    PROTOCOL_VERSION,
    REQUEST_TIMEOUT,
    SEND_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

# Scanner names look like "hall-proxy (24:6F:28:00:00:00)".
_TRAILING_ADDRESS = re.compile(r"\s*\((?:[0-9A-F]{2}:){5}[0-9A-F]{2}\)$", re.IGNORECASE)

type _Key = tuple[str, str]  # (scanner source, device address)
type _Reading = tuple[_Key, float, dict[str, Any]]


class FeedError(Exception):
    """BlueWatch could not be reached or refused a batch."""


class FeedAuthError(FeedError):
    """BlueWatch does not accept the ear token."""


def listener_name(name: str | None, source: str) -> str:
    """Return a scanner's name without its address."""
    return (_TRAILING_ADDRESS.sub("", name or "").strip() or source)[:MAX_LISTENER]


def _blobs(data: dict[Any, bytes]) -> dict[str, str]:
    # Home Assistant keeps every entry a device has sent and adds new ones at the
    # end, so the last ones are the most recently added.
    return {
        str(key): bytes(value).hex()
        for key, value in list(data.items())[-MAX_MAP_ENTRIES:]
        if len(value) <= MAX_BLOB_BYTES
    }


def observation(
    address: str, device: Any, adv: Any, listener: str, heard_at: float
) -> dict[str, Any] | None:
    """Build one BlueWatch observation, or None without a usable signal."""
    if adv.rssi is None or not -127 < adv.rssi <= 20:  # -127 means "no reading"
        return None
    item: dict[str, Any] = {
        "mac": address.upper(),
        "rssi": adv.rssi,
        "at": round(heard_at, 3),
        "by": listener,
    }
    name = adv.local_name or device.name
    if name and name.upper().replace("-", ":") != item["mac"]:
        item["name"] = name[:MAX_NAME]
    if blobs := _blobs(adv.manufacturer_data):
        item["m"] = blobs
    if blobs := _blobs(adv.service_data):
        item["s"] = blobs
    if adv.service_uuids:
        item["u"] = list(adv.service_uuids)[:MAX_UUIDS]
    return item


def batches(readings: Iterable[_Reading]) -> Iterator[list[_Reading]]:
    """Split readings so each request stays inside BlueWatch's limits."""
    batch: list[_Reading] = []
    size = 0
    for reading in readings:
        # json.dumps escapes non-ASCII, so this is never less than what is sent.
        length = len(json.dumps(reading[2])) + 1
        if batch and (len(batch) == MAX_BATCH or size + length > MAX_BATCH_BYTES):
            yield batch
            batch, size = [], 0
        batch.append(reading)
        size += length
    if batch:
        yield batch


async def async_hello(session: ClientSession, url: str, token: str) -> dict[str, Any]:
    """Check the address and token. Raise FeedAuthError or FeedError."""
    return await _request(session, "GET", url + HELLO_PATH, token)


async def _request(
    session: ClientSession, method: str, url: str, token: str, body: Any = None
) -> dict[str, Any]:
    try:
        async with session.request(
            method,
            url,
            json=body,
            headers={"Authorization": f"Bearer {token}"},
            timeout=ClientTimeout(total=REQUEST_TIMEOUT),
            allow_redirects=False,  # never carry the token to another host
        ) as response:
            if response.status in (401, 403):
                raise FeedAuthError(f"HTTP {response.status}")
            if response.status != 200:
                raise FeedError(f"HTTP {response.status}")
            data = await response.json(content_type=None)
    except (ClientError, TimeoutError, ValueError) as err:
        raise FeedError(str(err) or type(err).__name__) from err
    if not isinstance(data, dict):
        raise FeedError("unexpected answer")
    return data


class BlueWatchFeed:
    """Send fresh scanner readings to one BlueWatch."""

    def __init__(
        self, hass: HomeAssistant, session: ClientSession, url: str, token: str
    ) -> None:
        """Set up the feed; run() starts it."""
        self._hass = hass
        self._session = session
        self._url = url
        self._token = token
        self._sent: dict[_Key, float] = {}  # monotonic time of the last sent reading
        self._failures = 0
        self.delivered = 0
        self.skipped = 0
        self.last_error: str | None = None
        self.last_success: float | None = None

    @callback
    def scanners(self) -> Iterable[Any]:
        """Return every scanner Home Assistant has, proxies included."""
        return bluetooth.async_current_scanners(self._hass)

    @callback
    def collect(self) -> list[_Reading]:
        """Return readings heard since the last one sent, newest first."""
        now = time.monotonic()
        wall_offset = time.time() - now
        known: dict[_Key, float] = {}
        fresh: list[_Reading] = []
        for scanner in self.scanners():
            listener = listener_name(scanner.name, scanner.source)
            heard = scanner.discovered_device_timestamps
            for address, (
                device,
                adv,
            ) in scanner.discovered_devices_and_advertisement_data.items():
                if (heard_at := heard.get(address)) is None:
                    continue
                key = (scanner.source, address)
                sent = self._sent.get(key)
                if sent is not None:
                    known[key] = sent
                    if heard_at <= sent:
                        continue
                if now - heard_at > MAX_AGE:
                    continue
                item = observation(
                    address, device, adv, listener, heard_at + wall_offset
                )
                if item is not None:
                    fresh.append((key, heard_at, item))
        self._sent = known  # forget devices no scanner remembers any more
        fresh.sort(key=lambda entry: entry[1], reverse=True)
        return fresh

    async def async_send(self) -> None:
        """Send everything fresh. A reading counts as sent once accepted."""
        for batch in batches(self.collect()):
            answer = await _request(
                self._session,
                "POST",
                self._url + HEARD_PATH,
                self._token,
                {
                    "v": PROTOCOL_VERSION,
                    "sent": time.time(),
                    "software": "bluewatch_feed (Home Assistant)",
                    "heard": [item for _, _, item in batch],
                },
            )
            for key, heard_at, _ in batch:
                self._sent[key] = heard_at
            self.delivered += int(answer.get("taken", 0))
            self.skipped += int(answer.get("skipped", 0))
            self.last_success = time.time()

    async def run(self) -> None:
        """Send until cancelled.

        A refused token is retried like any other failure: BlueWatch 2.1.x has
        been seen refusing valid ear tokens for a while (its issue 15).
        """
        while True:
            delay = min(SEND_INTERVAL * 2**self._failures, MAX_BACKOFF)
            await asyncio.sleep(delay)
            try:
                await self.async_send()
            except FeedError as err:
                self._failures = min(self._failures + 1, 5)
                self.last_error = str(err)
                if self._failures == 1:
                    what = (
                        "refused the ear token"
                        if isinstance(err, FeedAuthError)
                        else "is not taking readings"
                    )
                    _LOGGER.warning("BlueWatch %s (%s); retrying", what, err)
            except Exception:  # noqa: BLE001 - one bad reading must not end the feed
                self._failures = min(self._failures + 1, 5)
                self.last_error = "unexpected error, see the log"
                if self._failures == 1:
                    _LOGGER.exception("Could not send readings to BlueWatch; retrying")
            else:
                if self._failures:
                    _LOGGER.info("BlueWatch is taking readings again")
                self._failures = 0
                self.last_error = None
