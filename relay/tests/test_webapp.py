"""Tests for the config app's web server: start a relay and its web app, then send real HTTP.

Run from the relay folder:  py -m unittest discover -v tests
"""

import asyncio
import json
import socket
import tempfile
import unittest
from pathlib import Path

from clamshell_relay.config import ConfigFile
from clamshell_relay.pairing import Pairing
from clamshell_relay.protocol import decode, encode
from clamshell_relay.server import RelayServer
from clamshell_relay.webapp import WebApp

from test_relay import FakeActions, FakeAudio, free_port   # shared with the relay tests


class WebAppTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pairing = Pairing(Path(self.tmp.name) / "paired.json")
        self.config_path = Path(self.tmp.name) / "config.json"
        self.config = ConfigFile(self.config_path)   # the starter deck
        self.relay = RelayServer("TEST-PC", self.pairing, None, self.config, FakeActions())
        self.tcp_port = free_port(socket.SOCK_STREAM)
        self.server = await self.relay.start("127.0.0.1", self.tcp_port)
        self.web = WebApp(self.relay, free_port(socket.SOCK_STREAM))
        self.web_server = await self.web.start()
        self.writers = []

    async def asyncTearDown(self):
        for writer in self.writers:
            writer.close()
        for server in (self.server, self.web_server):
            server.close()
            await server.wait_closed()
        self.tmp.cleanup()

    # ---- helpers ----
    async def http(self, method, path, body=None, headers=None, raw=None):
        """Send one request the way a browser would. Returns (status, headers, body bytes)."""
        sent = {"Host": f"localhost:{self.web.port}"}
        if method != "GET":
            sent["X-Clamshell"] = "1"
            sent["Origin"] = f"http://localhost:{self.web.port}"
        data = b""
        if body is not None:
            data = json.dumps(body).encode()
            sent["Content-Type"] = "application/json"
        sent["Content-Length"] = str(len(data))
        sent.update(headers or {})   # None takes a header out
        sent = {name: value for name, value in sent.items() if value is not None}
        reader, writer = await asyncio.open_connection("127.0.0.1", self.web.port)
        lines = [f"{method} {path} HTTP/1.1"] + [f"{n}: {v}" for n, v in sent.items()]
        writer.write(raw if raw is not None else ("\r\n".join(lines) + "\r\n\r\n").encode() + data)
        await writer.drain()
        answer = await asyncio.wait_for(reader.read(), 2)   # the server closes when done
        writer.close()
        head, _, content = answer.partition(b"\r\n\r\n")
        status_line, *header_lines = head.decode().split("\r\n")
        got = dict(line.split(": ", 1) for line in header_lines)
        return int(status_line.split()[1]), got, content

    async def api(self, method, path, body=None, **kwargs):
        status, _, content = await self.http(method, path, body, **kwargs)
        return status, json.loads(content)

    async def paired_3ds(self):
        """A pretend 3DS, paired and past its welcome and deck."""
        reader, writer = await asyncio.open_connection("127.0.0.1", self.tcp_port)
        self.writers.append(writer)
        writer.write(encode({"t": "pair", "code": self.pairing.code}))
        await writer.drain()
        for kind in ("paired", "welcome", "deck"):
            self.assertEqual(decode(await asyncio.wait_for(reader.readline(), 2))["t"], kind)
        return reader, writer

    # ---- the page itself ----
    async def test_page_files_are_served_with_safe_headers(self):
        status, headers, body = await self.http("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Clamshell config", body)
        self.assertEqual(headers["Content-Type"], "text/html; charset=utf-8")
        self.assertIn("default-src 'self'", headers["Content-Security-Policy"])
        for path in ("/app.js", "/app.css"):
            self.assertEqual((await self.http("GET", path))[0], 200)

    async def test_only_the_page_files_are_served(self):
        for path in ("/../config.py", "/web/app.js", "/index.html/..", "/nope"):
            self.assertEqual((await self.http("GET", path))[0], 404, path)

    async def test_other_host_names_are_refused(self):
        # A website that pointed its own name at 127.0.0.1 (DNS rebinding) sends its name here.
        status, _ = await self.api("GET", "/api/config", headers={"Host": "evil.example:80"})
        self.assertEqual(status, 403)

    async def test_changes_need_the_apps_own_header_and_origin(self):
        new_code = "/api/pairing/code"
        self.assertEqual((await self.api("POST", new_code, {}, headers={"X-Clamshell": None}))[0], 403)
        self.assertEqual((await self.api("POST", new_code, {},
                                         headers={"Origin": "http://evil.example"}))[0], 403)
        self.assertEqual((await self.api("POST", new_code, {}))[0], 200)

    async def test_bad_requests(self):
        status, _ = await self.api("PUT", "/api/config", headers={"Content-Type": "text/plain"})
        self.assertEqual(status, 415)
        status, _ = await self.api("PUT", "/api/config", headers={"Content-Length": "999999999"})
        self.assertEqual(status, 413)
        status, _, _ = await self.http("GET", "/", raw=b"hello there\r\n\r\n")
        self.assertEqual(status, 400)

    # ---- config.json ----
    async def test_get_config(self):
        status, data = await self.api("GET", "/api/config")
        self.assertEqual(status, 200)
        self.assertEqual(data["config"]["pages"][0]["id"], "main")
        self.assertEqual(data["version"], self.config.version())
        self.assertIn("3x3", data["options"]["grids"])
        self.assertEqual(data["options"]["built_in"]["type"], "Type a question")

    async def test_save_reaches_the_3ds_at_once(self):
        reader, _ = await self.paired_3ds()
        _, data = await self.api("GET", "/api/config")
        config = data["config"]
        config["pages"][0]["buttons"].append({"slot": 6, "id": "x", "label": "Too far",
                                              "action": {"type": "media", "key": "next"}})
        config["pages"][0]["grid"] = "3x3"
        status, saved = await self.api("PUT", "/api/config", {"config": config, "version": data["version"]})
        self.assertEqual(status, 200)
        self.assertEqual(saved["version"], self.config.version())
        deck = decode(await asyncio.wait_for(reader.readline(), 2))   # no 2 s file check needed
        self.assertEqual(deck["t"], "deck")
        self.assertEqual(deck["pages"][0]["rows"], 3)
        self.assertEqual(self.config.deck.find("main", 6).label, "Too far")

    async def test_a_config_with_problems_is_not_saved(self):
        _, data = await self.api("GET", "/api/config")
        before = self.config_path.read_text("utf-8")
        data["config"]["pages"][0]["buttons"][0]["action"] = {"type": "launch", "target": ""}
        data["config"]["keys"] = {"x": "gone"}
        status, answer = await self.api("PUT", "/api/config", data)
        self.assertEqual(status, 400)
        self.assertEqual(len(answer["problems"]), 2)
        self.assertEqual(self.config_path.read_text("utf-8"), before)   # untouched

    async def test_saving_over_a_newer_file_is_refused(self):
        _, data = await self.api("GET", "/api/config")
        self.config_path.write_text(self.config_path.read_text("utf-8") + " ", "utf-8")   # Notepad saved
        status, answer = await self.api("PUT", "/api/config", data)
        self.assertEqual(status, 409)
        self.assertIn("changed", answer["error"])

    # ---- pairing ----
    async def test_status_and_a_new_code(self):
        await self.paired_3ds()
        _, status = await self.api("GET", "/api/status")
        self.assertEqual((status["pc"], len(status["devices"])), ("TEST-PC", 1))
        self.assertTrue(status["devices"][0]["online"])
        self.assertEqual(status["code"], self.pairing.code)
        old = self.pairing.code
        _, status = await self.api("POST", "/api/pairing/code", {})
        self.assertEqual(status["code"], self.pairing.code)
        self.assertEqual(len(status["code"]), 6)
        self.assertTrue(old != status["code"] or len(set(old)) == 1)   # almost surely new

    async def test_unpair_drops_the_3ds(self):
        reader, _ = await self.paired_3ds()
        device = self.pairing.devices[0]["id"]
        status, data = await self.api("POST", "/api/pairing/forget", {"id": device})
        self.assertEqual((status, data["devices"]), (200, []))
        self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")   # disconnected
        status, _ = await self.api("POST", "/api/pairing/forget", {"id": device})
        self.assertEqual(status, 404)

    # ---- Sound outputs (milestone 10) ----
    async def test_outputs_say_which_one_plays(self):
        self.relay.audio = FakeAudio()
        status, data = await self.api("GET", "/api/outputs")
        self.assertEqual(status, 200)
        self.assertEqual(data["outputs"], [{"name": "Speakers (Realtek(R) Audio)", "current": True},
                                           {"name": "Headphones (USB Audio)", "current": False}])

    async def test_outputs_without_pycaw_say_why(self):
        status, data = await self.api("GET", "/api/outputs")   # this relay has no audio
        self.assertEqual((status, data["outputs"]), (200, []))
        self.assertIn("requirements.txt", data["error"])

    async def test_saving_outputs_checks_them(self):
        config, version = self.config.read()
        config["outputs"] = "Speakers"
        status, data = await self.api("PUT", "/api/config", {"config": config, "version": version})
        self.assertEqual(status, 400)
        self.assertIn("outputs", data["problems"][0])
        config["outputs"] = ["Speakers (Realtek(R) Audio)", "Headphones (USB Audio)"]
        status, _ = await self.api("PUT", "/api/config", {"config": config, "version": version})
        self.assertEqual(status, 200)
        self.assertEqual(self.config.settings.outputs[1], "Headphones (USB Audio)")


if __name__ == "__main__":
    unittest.main()
