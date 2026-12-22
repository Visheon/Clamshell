"""The wire format shared by the relay and the 3DS.

Every message is one JSON object on one line, ending in "\n".
Every object has a "t" field that says what kind of message it is.
Two exceptions carry raw bytes straight after their line, before the next line starts:
a {"t": "voice_data", "bytes": N} line from the 3DS is followed by N bytes of audio
(16-bit mono samples), and a {"t": "media_art", "bytes": N, ...} or
{"t": "wallpaper", "bytes": N, ...} line from the relay by N bytes of pixels (RGB565).
"""

import json

TCP_PORT = 47800        # the 3DS connects here
DISCOVERY_PORT = 47801  # the 3DS broadcasts "where are you?" here
DISCOVERY_REQUEST = b"CLAMSHELL_DISCOVER 1"

MAX_LINE = 64 * 1024    # longest line we accept, so a bad client can't eat RAM
MAX_AUDIO_CHUNK = 16 * 1024  # most raw audio bytes allowed after one voice_data line


def encode(msg: dict) -> bytes:
    """Turn a dict into one line of bytes ready to send."""
    return (json.dumps(msg, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")


def decode(line: bytes) -> dict:
    """Turn one received line into a dict. Raises ValueError if it is not a valid message."""
    msg = json.loads(line.decode("utf-8"))
    if not isinstance(msg, dict) or not isinstance(msg.get("t"), str):
        raise ValueError("message must be a JSON object with a string 't' field")
    return msg
