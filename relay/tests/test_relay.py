"""End-to-end tests: start a real relay on spare ports and talk to it.

Run from the relay folder:  py -m unittest discover tests
"""

import asyncio
import json
import socket
import unittest

from clamshell_relay.discovery import start_discovery
from clamshell_relay.protocol import DISCOVERY_REQUEST, decode, encode
from clamshell_relay.server import RelayServer


def free_port(kind):
    with socket.socket(socket.AF_INET, kind) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class RelayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tcp_port = free_port(socket.SOCK_STREAM)
        self.udp_port = free_port(socket.SOCK_DGRAM)
        self.server = await RelayServer("TEST-PC").start("127.0.0.1", self.tcp_port)
        self.discovery = await start_discovery("TEST-PC", self.tcp_port, self.udp_port, "127.0.0.1")

    async def asyncTearDown(self):
        self.discovery.close()
        self.server.close()
        await self.server.wait_closed()

    async def test_hello_and_ping(self):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.tcp_port)
        writer.write(encode({"t": "hello", "app": "test"}))
        welcome = decode(await reader.readline())
        self.assertEqual(welcome["t"], "welcome")
        self.assertEqual(welcome["name"], "TEST-PC")
        writer.write(encode({"t": "ping"}))
        self.assertEqual(decode(await reader.readline()), {"t": "pong"})
        writer.close()

    async def test_bad_line_is_ignored(self):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.tcp_port)
        writer.write(b"not json\n")
        writer.write(encode({"t": "ping"}))
        self.assertEqual(decode(await reader.readline()), {"t": "pong"})
        writer.close()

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


if __name__ == "__main__":
    unittest.main()
