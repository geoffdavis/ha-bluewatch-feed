"""Constants for BlueWatch Feed."""

DOMAIN = "bluewatch_feed"

# BlueWatch's ear API, v1 (bluewatch/ears.py in PolarPatch/BlueWatch 2.1.1).
PROTOCOL_VERSION = 1
HELLO_PATH = "/api/ears/v1/hello"
HEARD_PATH = "/api/ears/v1/heard"

SEND_INTERVAL = 5.0  # seconds; BlueWatch suggests 5
MAX_BACKOFF = 60.0
REQUEST_TIMEOUT = 10

MAX_BATCH = 400  # BlueWatch refuses more per batch
MAX_BATCH_BYTES = 400 * 1024  # its body limit is 512 KiB; leaves room for the envelope
MAX_AGE = 45.0  # BlueWatch drops anything older than 60 s
MAX_MAP_ENTRIES = 8
MAX_UUIDS = 24
MAX_BLOB_BYTES = 255
MAX_NAME = 64
MAX_LISTENER = 48
