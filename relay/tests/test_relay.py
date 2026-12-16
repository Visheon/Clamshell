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


class RelayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pairing = Pairing(Path(self.tmp.name) / "paired.json")
        self.chat = FakeChat()
        self.tcp_port = free_port(socket.SOCK_STREAM)
        self.udp_port = free_port(socket.SOCK_DGRAM)
        relay = RelayServer("TEST-PC", self.pairing, self.chat)
        self.server = await relay.start("127.0.0.1", self.tcp_port)
        self.discovery = await start_discovery("TEST-PC", self.tcp_port, self.udp_port, "127.0.0.1")
        self.writers = []

    async def asyncTearDown(self):
        for writer in self.writers:
            writer.close()  # the server waits for every connection to end before it closes
        self.discovery.close()
        self.server.close()
        await self.server.wait_closed()
        self.tmp.cleanup()

    # ---- helpers ----
    async def connect(self):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.tcp_port)
        self.writers.append(writer)
        return reader, writer

    async def send(self, writer, msg):
        writer.write(encode(msg))
        await writer.drain()

    async def recv(self, reader):
        return decode(await asyncio.wait_for(reader.readline(), 2))

    async def paired_connection(self):
        """Connect, pair with the current code, and return (reader, writer, token)."""
        reader, writer = await self.connect()
        await self.send(writer, {"t": "hello", "app": "test"})
        self.assertEqual((await self.recv(reader))["t"], "pair_needed")
        await self.send(writer, {"t": "pair", "code": self.pairing.code})
        paired = await self.recv(reader)
        self.assertEqual(paired["t"], "paired")
        self.assertEqual((await self.recv(reader))["t"], "welcome")
        return reader, writer, paired["token"]

    # ---- link basics (from milestone 2) ----
    async def test_ping(self):
        reader, writer = await self.connect()
        await self.send(writer, {"t": "ping"})
        self.assertEqual(await self.recv(reader), {"t": "pong"})

    async def test_bad_line_is_ignored(self):
        reader, writer = await self.connect()
        writer.write(b"not json\n")
        await self.send(writer, {"t": "ping"})
        self.assertEqual(await self.recv(reader), {"t": "pong"})

    async def test_discovery(self):
        loop = asyncio.get_running_loop()
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setblocking(False)
        await loop.sock_sendto(s, DISCOVERY_REQUEST, ("127.0.0.1", self.udp_port))
        data = await asyncio.wait_for(loop.sock_recv(s, 1024), 2)
        reply = json.loads(data)
        self.assertEqual(reply["t"], "here")
        self.assertEqual(reply["port"], self.tcp_port)
        s.close()

    # ---- pairing ----
    async def test_pair_then_reconnect_with_token(self):
        _, writer, token = await self.paired_connection()
        writer.close()
        reader, writer = await self.connect()
        await self.send(writer, {"t": "hello", "app": "test", "token": token})
        welcome = await self.recv(reader)
        self.assertEqual(welcome["t"], "welcome")
        self.assertEqual(welcome["name"], "TEST-PC")

    async def test_wrong_code_is_refused(self):
        reader, writer = await self.connect()
        await self.send(writer, {"t": "pair", "code": "not-it"})
        self.assertEqual((await self.recv(reader))["t"], "pair_failed")

    async def test_made_up_token_is_refused(self):
        reader, writer = await self.connect()
        await self.send(writer, {"t": "hello", "token": "0" * 32})
        self.assertEqual((await self.recv(reader))["t"], "pair_needed")

    async def test_chat_before_pairing_is_ignored(self):
        reader, writer = await self.connect()
        await self.send(writer, {"t": "chat", "text": "hi"})
        await self.send(writer, {"t": "ping"})
        self.assertEqual(await self.recv(reader), {"t": "pong"})  # no chat reply came first
        self.assertEqual(self.chat.seen, [])

    # ---- chat ----
    async def test_chat_reply_and_history(self):
        reader, writer, _ = await self.paired_connection()
        await self.send(writer, {"t": "chat", "text": "first"})
        self.assertEqual(await self.recv(reader), {"t": "chat_status", "state": "thinking"})
        self.assertEqual(await self.recv(reader), {"t": "chat_reply", "text": "echo: first"})
        await self.send(writer, {"t": "chat", "text": "second"})
        await self.recv(reader)  # thinking
        await self.recv(reader)  # reply
        # The second request carried the whole conversation so far.
        self.assertEqual([m["content"] for m in self.chat.seen[1]],
                         ["first", "echo: first", "second"])

    async def test_chat_error_is_passed_on(self):
        reader, writer, _ = await self.paired_connection()
        await self.send(writer, {"t": "chat", "text": "fail"})
        await self.recv(reader)  # thinking
        self.assertEqual(await self.recv(reader), {"t": "chat_error", "text": "pretend failure"})

    async def test_chat_reset_clears_history(self):
        reader, writer, _ = await self.paired_connection()
        await self.send(writer, {"t": "chat", "text": "first"})
        await self.recv(reader)
        await self.recv(reader)
        await self.send(writer, {"t": "chat_reset"})
        await self.send(writer, {"t": "chat", "text": "again"})
        await self.recv(reader)
        await self.recv(reader)
        self.assertEqual([m["content"] for m in self.chat.seen[1]], ["again"])


if __name__ == "__main__":
    unittest.main()