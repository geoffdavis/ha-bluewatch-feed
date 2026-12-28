"""End-to-end check against a real Home Assistant core, with fake proxies and a
stand-in for BlueWatch written from its documented ear API. No BlueWatch code.

Run it in a Python that has Home Assistant and its Bluetooth requirements:
    python tests/e2e.py .
"""

import asyncio, json, logging, pathlib, re, shutil, sys, tempfile, time

from aiohttp import web

ROOT = pathlib.Path(sys.argv[1])
TOKEN = "bwear_" + "x" * 43
MAC = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")


class StandIn:
    """Checks each batch against the v1 rules and records it."""

    def __init__(self):
        self.batches, self.bad, self.mode = [], [], "ok"

    def auth(self, req):
        return req.headers.get("Authorization") == f"Bearer {TOKEN}"

    async def hello(self, req):
        if not self.auth(req):
            return web.json_response({"error": "unknown ear token"}, status=401)
        return web.json_response({"bluewatch": "2.1.1", "protocol": 1, "ear": {"id": 1, "name": "HA"}})

    async def heard(self, req):
        if self.mode == "401" or not self.auth(req):
            return web.json_response({"error": "unknown ear token"}, status=401)
        if self.mode == "redirect":
            return web.Response(status=302, headers={"Location": "http://127.0.0.1:1/"})
        if req.content_length is None or req.content_length > 512 * 1024:
            self.bad.append("size")
            return web.json_response({"error": "batch too large"}, status=413)
        body = await req.json()
        if body["v"] != 1 or not isinstance(body["sent"], float) or len(body["heard"]) > 400:
            self.bad.append("envelope")
        for h in body["heard"]:
            age = body["sent"] - h["at"]
            if not (MAC.match(h["mac"]) and isinstance(h["rssi"], int) and -127 <= h["rssi"] <= 20
                    and -5 <= age <= 60 and 0 < len(h["by"]) <= 48
                    and all(0 <= int(k) <= 0xFFFF and re.fullmatch(r"([0-9a-f]{2})*", v) for k, v in h.get("m", {}).items())
                    and len(h.get("u", [])) <= 24):
                self.bad.append(h)
        self.batches.append((time.monotonic(), body["heard"]))
        return web.json_response({"taken": len(body["heard"]), "skipped": 0})


async def feed_once(entry):
    await entry.runtime_data.async_send()


async def main():
    from homeassistant import bootstrap, config_entries, data_entry_flow
    from homeassistant.runner import RuntimeConfig

    hub = StandIn()
    app = web.Application()
    app.router.add_get("/api/ears/v1/hello", hub.hello)
    app.router.add_post("/api/ears/v1/heard", hub.heard)
    runner = web.AppRunner(app); await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 18080).start()

    cfg = pathlib.Path(tempfile.mkdtemp(prefix="hacfg"))
    shutil.copytree(ROOT / "custom_components/bluewatch_feed", cfg / "custom_components/bluewatch_feed")
    (cfg / "configuration.yaml").write_text("homeassistant:\nhttp:\n  server_port: 18123\n  server_host: 127.0.0.1\ndiagnostics:\nbluetooth:\n")
    hass = await bootstrap.async_setup_hass(RuntimeConfig(config_dir=str(cfg), skip_pip=True))
    assert hass is not None, "core did not start"
    await hass.async_block_till_done()

    from habluetooth import BaseHaRemoteScanner
    from homeassistant.components import bluetooth

    class Proxy(BaseHaRemoteScanner):
        def hear(self, mac, rssi, name=None, mfr=None, uuids=(), sdata=None):
            self._async_on_advertisement(mac, rssi, name, list(uuids), sdata or {}, mfr or {}, -127, {}, time.monotonic())

    den = Proxy("24:6F:28:00:00:01", "hall-proxy", None, False)
    west = Proxy("54:32:04:00:00:02", "porch-proxy", None, False)
    for s in (den, west):
        s.async_setup(); bluetooth.async_register_scanner(hass, s)

    flow = hass.config_entries.flow
    async def attempt(url, token):
        r = await flow.async_init("bluewatch_feed", context={"source": config_entries.SOURCE_USER})
        return await flow.async_configure(r["flow_id"], {"url": url, "token": token})
    r = await attempt("ftp://x", TOKEN); assert r["errors"] == {"url": "invalid_url"}, r
    r = await attempt("http://127.0.0.1:1", TOKEN); assert r["errors"] == {"base": "cannot_connect"}, r
    r = await attempt("http://127.0.0.1:18080/", "wrong"); assert r["errors"] == {"token": "invalid_auth"}, r
    assert "wrong" not in repr(r["data_schema"].schema), "token echoed"
    r = await attempt("http://127.0.0.1:18080/some/path", f" {TOKEN} ")
    assert r["type"] is data_entry_flow.FlowResultType.CREATE_ENTRY and r["data"]["url"] == "http://127.0.0.1:18080", r
    entry = hass.config_entries.async_entries("bluewatch_feed")[0]
    print("config flow ok; entry", entry.state)

    PHONE = "5A:11:22:33:44:55"
    # Same payload every time, signal changing, on both proxies: HA's own
    # callbacks would report this once.
    seen_cb = []
    bluetooth.async_register_callback(hass, lambda i, c: seen_cb.append(i.rssi) if i.address == PHONE else None, {"connectable": False}, bluetooth.BluetoothScanningMode.PASSIVE)
    apple = {76: bytes.fromhex("0c0e00112233445566778899aabbccdd")}  # a type HA filters out
    for i in range(12):
        den.hear(PHONE, -80 + i, mfr={76: b"\x10\x05\x01\x02\x03\x04\x05"}); west.hear(PHONE, -60 - i, mfr={76: b"\x10\x05\x01\x02\x03\x04\x05"})
        den.hear("6B:00:00:00:00:01", -70, mfr=apple)
        den.hear("C0:00:00:00:00:02", -127, name="no-signal")
        den.hear("C0:00:00:00:00:03", -66, name="Bike é" + "x" * 80, uuids=["0000180d-0000-1000-8000-00805f9b34fb"], sdata={"0000fe2c-0000-1000-8000-00805f9b34fb": b"\x01\x02"})
        await asyncio.sleep(1)
    items = [h for _, b in hub.batches for h in b]
    den_r = [h["rssi"] for h in items if h["mac"] == PHONE and h["by"] == "hall-proxy"]
    west_r = [h["rssi"] for h in items if h["mac"] == PHONE and h["by"] == "porch-proxy"]
    print("phone via den", den_r, "via west", west_r, "| HA callbacks:", seen_cb)
    assert len(set(den_r)) >= 2 and len(set(west_r)) >= 2
    assert any(h["mac"] == "6B:00:00:00:00:01" for h in items), "HA-filtered Apple advert missing"
    assert not any(h["mac"] == "C0:00:00:00:00:02" for h in items)
    bike = next(h for h in items if h["mac"].endswith(":03")); assert len(bike["name"]) == 64 and bike["u"] and bike["s"]

    # HA keeps every manufacturer entry a device ever sent, oldest first.
    # BlueWatch takes 8, so the newest must be the ones that arrive.
    for i in range(12):
        den.hear("C0:00:00:00:00:04", -61, mfr={0x1000 + i: bytes([i])})
    await feed_once(entry)
    many = [h for _, b in hub.batches for h in b if h["mac"].endswith(":04")][-1]
    assert list(many["m"]) == [str(0x1000 + i) for i in range(4, 12)], many["m"]
    print("newest entries ok")

    # Silence: nothing is replayed from the caches.
    await asyncio.sleep(5.5); n = len(hub.batches); await asyncio.sleep(5.5)
    assert len(hub.batches) == n, "replayed stale readings"
    print("no replay ok")

    # A refused token, then recovery without losing the reading.
    feed = entry.runtime_data
    hub.mode = "401"; den.hear(PHONE, -50, mfr={76: b"\x10\x05\x01\x02\x03\x04\x05"}); await asyncio.sleep(5.6)
    assert feed.last_error == "HTTP 401", feed.last_error
    hub.mode = "ok"; await asyncio.sleep(10.5)
    assert feed.last_error is None and any(h["rssi"] == -50 for h in hub.batches[-1][1]); print("401 recovery ok")
    hub.mode = "redirect"; den.hear(PHONE, -49); 
    try: await feed.async_send(); raise SystemExit("followed redirect")
    except Exception as e: assert "302" in str(e)
    hub.mode = "ok"

    # Many devices split into batches.
    before = len(hub.batches)
    for i in range(450): den.hear("7C:00:00:00:%02X:%02X" % divmod(i, 256), -75)
    t = time.perf_counter(); fresh = feed.collect(); ms = (time.perf_counter() - t) * 1000
    await feed.async_send(); sizes = [len(b) for _, b in hub.batches[before:]]
    print("batches", sizes, f"collect {ms:.1f} ms for {len(fresh)}"); assert max(sizes) <= 400 and len(sizes) > 1 and sum(sizes) >= 450

    # Big payloads must split by size too: BlueWatch refuses bodies over 512 KiB.
    before = len(hub.batches)
    big = {i: bytes(255) for i in range(8)}
    for i in range(200): den.hear("7D:00:00:00:00:%02X" % i, -75, mfr=big)
    await feed.async_send(); sizes = [len(b) for _, b in hub.batches[before:]]
    print("big batches", sizes); assert len(sizes) > 1 and sum(sizes) >= 200

    from custom_components.bluewatch_feed.diagnostics import async_get_config_entry_diagnostics as diag
    d = await diag(hass, entry); assert TOKEN not in json.dumps(d) and PHONE not in json.dumps(d); print("diagnostics", d)

    # Reconfigure, then unload: the loop must stop.
    r = await flow.async_init("bluewatch_feed", context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id})
    r = await flow.async_configure(r["flow_id"], {"url": "http://127.0.0.1:18080", "token": TOKEN}); assert r["reason"] == "reconfigure_successful", r
    await hass.async_block_till_done(); assert await hass.config_entries.async_unload(entry.entry_id)
    n = len(hub.batches); den.hear(PHONE, -40); await asyncio.sleep(6); assert len(hub.batches) == n; print("unload ok")
    assert not hub.bad, hub.bad[:3]
    assert den.requested_mode is None and west.requested_mode is None
    await hass.async_stop(force=True); await runner.cleanup()
    print("ALL OK")


logging.basicConfig(level=logging.WARNING)
asyncio.run(main())
