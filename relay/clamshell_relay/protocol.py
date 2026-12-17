"""The wire format shared by the relay and the 3DS.

Every message is one JSON object on one line, ending in "\n".
Every object has a "t" field that says what kind of message it is.
"""

import json

TCP_PORT = 47800        # the 3DS connects here
DISCOVERY_PORT = 47801  # the 3DS broadcasts "where are you?" here
DISCOVERY_REQUEST = b"CLAMSHELL_DISCOVER 1"

MAX_LINE = 64 * 1024    # longest line we accept, so a bad client can't eat RAM


def encode(msg: dict) -> bytes:
    """Turn a dict into one line of bytes ready to send."""
    return (json.dumps(msg, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")


def decode(line: bytes) -> dict:
    """Turn one received line into a dict. Raises ValueError if it is not a valid message."""
    msg = json.loads(line.decode("utf-8"))
    if not isinstance(msg, dict) or not isinstance(msg.get("t"), str):
        raise ValueError("message must be a JSON object with a string 't' field")
    return msg
