# BlueWatch Feed for Home Assistant

Sends what every Bluetooth scanner in Home Assistant hears to a
[BlueWatch](https://github.com/PolarPatch/BlueWatch) server, using BlueWatch's
ear API. That includes ESPHome Bluetooth proxies, Shelly devices and any other
scanner Home Assistant knows about. Each scanner's own signal strength is kept.

This is an independent project. It isn't the "BlueWatch Ears" integration that
BlueWatch's own pages mention, and it contains no BlueWatch code.

## How it works

- Every 5 seconds it reads the scanners' caches and posts readings newer than
  the last ones sent. It never scans, connects or changes a scanner's mode.
- It sends every scanner's reading of a device. Home Assistant's own Bluetooth
  callbacks report only the scanner it prefers, and only when the payload
  changes.
- Nothing is queued. If BlueWatch is down it retries, up to a minute apart, and
  readings older than 45 seconds are dropped.
- A refused token is retried, not treated as final.
- It creates no entities.

## Requirements

- Home Assistant 2026.12.3 or later, the only release it has been tested on.
- BlueWatch 2.1.1, reachable from Home Assistant.

## Install

With HACS: open the menu, choose **Custom repositories**, add
`https://github.com/geoffdavis/ha-bluewatch-feed` as an **Integration**, then
download **BlueWatch Feed** and restart Home Assistant.

By hand: copy `custom_components/bluewatch_feed` into your `custom_components`
folder and restart Home Assistant.

## Set up

1. In BlueWatch, open **Config > Ears** and create a token.
2. In Home Assistant, open **Settings > Devices & services**, add
   **BlueWatch Feed**, and enter BlueWatch's address and the token.

To change the address or token later, use **Reconfigure** on the entry.

BlueWatch 2.1.1 groups its Ears page by token, so all your proxies appear there
as one ear. Each reading still carries the name of the proxy that heard it.

## Privacy

It sends the addresses, names, signal strengths and advertisement data of nearby
Bluetooth devices to the BlueWatch address you enter, and nowhere else. Over
plain `http://` the readings and the token cross your network unencrypted.
Downloaded diagnostics hold counts and scanner names, never the token or any
device's address.

## Test

`tests/e2e.py` starts a real Home Assistant core with simulated proxies and a
stand-in for BlueWatch's ear API. Run it in a Python environment that has Home
Assistant and its Bluetooth requirements:

```sh
python tests/e2e.py .
```

## License

[MIT](LICENSE)
