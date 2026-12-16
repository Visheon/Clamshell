"""End-to-end tests: start a real relay on spare ports and talk to it.

Run from the relay folder:  py -m unittest discover -v tests
"""

import asyncio
import json
import socket
import tempfile
import unittest
from pathlib import Path

from clamshell_relay.claude import ClaudeError
from clamshell_relay.discovery import start_discovery
from clamshell_relay.pairing import Pairing
from clamshell_relay.protocol import DISCOVERY_REQUEST, decode, encode
from clamshell_relay.server import RelayServer


def free_port(kind):
    with socket.socket(socket.AF_INET, kind) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class FakeChat:
    """Stands in for ClaudeChat so the tests don't need an API key or the internet."""

    def __init__(self):
        self.seen = []  # every message list we were asked to answer

    async def reply(self, messages):
        self.seen.append(messages)
        question = messages[-1]["content"]
        if question == "fail":
            raise ClaudeError("pretend failure")
        return "echo: " + question