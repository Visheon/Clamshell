"""End-to-end tests: start a real relay on spare ports and talk to it.

Run from the relay folder:  py -m unittest discover -v tests
"""

import asyncio
import json
import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clamshell_relay import server
from clamshell_relay.actionlog import ActionLog
from clamshell_relay.actions import ActionError
from clamshell_relay.audio import AudioState, Output
from clamshell_relay.claude import ClaudeError, Reply
from clamshell_relay.config import ConfigFile
from clamshell_relay.discovery import start_discovery
from clamshell_relay.media import Track
from clamshell_relay.pairing import Pairing
from clamshell_relay.protocol import DISCOVERY_REQUEST, decode, encode
from clamshell_relay.server import RelayServer
from clamshell_relay.voice import VoiceError
from clamshell_relay.weather import WeatherError

from test_media import picture


def free_port(kind):
    with socket.socket(socket.AF_INET, kind) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class FakeChat:
    """Stands in for ClaudeChat so the tests don't need an API key or the internet."""

    def __init__(self):
        self.seen = []   # every message list we were asked to answer
        self.tools = []  # the list of tools we were given each time

    def tool(self, name, ask=0):
        """The tool called name that we were given for question number ask, or None."""
        return next((t for t in self.tools[ask] if t["name"] == name), None)

    async def reply(self, messages, tools=None, run_tool=None, on_status=None):
        self.seen.append(messages)
        self.tools.append(tools or [])
        question = messages[-1]["content"]
        reply = Reply()
        if question == "fail":
            raise ClaudeError("pretend failure")
        if question.startswith("web "):
            # Pretend Claude searched the web first, then carry on with the rest.
            reply.used_web = True
            reply.sources = ["example.com"]
            await on_status("Searching: something")
            question = question[4:]
        if question.startswith("press "):
            # Pretend Claude called run_actions with the ids after "press".
            report = await run_tool("run_actions", {"buttons": question.split()[1:]}, reply)
            reply.text = "did:\n" + report
        elif question.startswith("weather"):
            # "weather Paris" asks for Paris; plain "weather" leaves the place empty.
            report = await run_tool("get_weather", {"place": question[8:]}, reply)
            reply.text = "weather:\n" + report
        else:
            reply.text = "echo: " + question
        return reply


class FakeActions:
    """Stands in for Actions so pressing a button in a test doesn't touch Windows."""

    def __init__(self):
        self.ran = []  # every action we were asked to run

    def run(self, action):
        self.ran.append(action)
        if action.get("target") == "broken.exe":
            raise ActionError("Windows could not open it")
        return "done"


class FakeVoice:
    """Stands in for Transcriber: no model, it "hears" whatever self.text says."""

    def __init__(self):
        self.text = "hello"
        self.heard = []   # (number of bytes, rate, hint) for every recording
        self.loads = 0    # how many times load() was called
        self.idle_checks = []

    def load(self):
        self.loads += 1

    def unload_if_idle(self, idle):
        self.idle_checks.append(idle)
        return False

    def transcribe(self, data, rate, hint=""):
        self.heard.append((len(data), rate, hint))
        if self.text == "fail":
            raise VoiceError("pretend voice failure")
        return self.text


class FakeWeather:
    """Stands in for Weather: no network, it reports the place and units it was asked for."""

    def __init__(self):
        self.asked = []

    async def report(self, place, units="metric"):
        self.asked.append((place, units))
        if place == "Atlantis":
            raise WeatherError("No place called 'Atlantis' was found.")
        return f"{place}: 20 {units}"

    async def search_location(self, home):
        return {"type": "approximate", "city": home} if home else None


class FakeStats:
    """Stands in for Stats: no real PC readings, just a counter so tests can tell samples apart."""

    def __init__(self):
        self.samples = 0

    def sample(self):
        self.samples += 1
        return {"t": "stats", "cpu": {"use": 10.0, "temp": None, "name": None}, "gpu": None,
                "ram": {"used": 4.0, "total": 16.0}, "net": {"up": 0, "down": 0},
                "disks": [], "uptime": 60, "sensors": False, "n": self.samples}


class FakeMedia:
    """Stands in for WindowsMedia: one song, with a red picture as its album art."""

    def __init__(self):
        self.song = Track("Spotify", "Song", "Artist", "Album", True, 10.0, 200.0)
        self.picture = picture((255, 0, 0))
        self.art_reads = 0

    async def track(self):
        return self.song

    async def art(self):
        self.art_reads += 1
        return self.picture


class FakeAudio:
    """Stands in for WindowsAudio: speakers and headphones, speakers playing."""

    SPEAKERS = Output("id-1", "Speakers (Realtek(R) Audio)")
    HEADPHONES = Output("id-2", "Headphones (USB Audio)")

    def __init__(self):
        self.current = self.SPEAKERS

    def outputs(self):
        return [self.SPEAKERS, self.HEADPHONES]

    def state(self):
        return AudioState(self.current, 42, False)

    def set_output(self, output_id):
        self.current = next(o for o in self.outputs() if o.id == output_id)


class RelayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pairing = Pairing(Path(self.tmp.name) / "paired.json")
        self.chat = FakeChat()
        self.config_path = Path(self.tmp.name) / "config.json"
        self.config = ConfigFile(self.config_path)  # writes the starter deck
        self.actions = FakeActions()
        self.log = ActionLog(Path(self.tmp.name) / "actions.log")
        self.tcp_port = free_port(socket.SOCK_STREAM)
        self.udp_port = free_port(socket.SOCK_DGRAM)
        self.voice = FakeVoice()
        self.stats = FakeStats()
        self.weather = FakeWeather()
        self.media = FakeMedia()
        self.audio = FakeAudio()
        self.relay = RelayServer("TEST-PC", self.pairing, self.chat, self.config, self.actions,
                                 self.log, self.voice, self.stats, self.weather,
                                 media=self.media, audio=self.audio)
        self.server = await self.relay.start("127.0.0.1", self.tcp_port)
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
        self.assertEqual((await self.recv(reader))["t"], "deck")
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


    # ---- deck buttons ----
    async def test_deck_follows_welcome(self):
        _, writer, token = await self.paired_connection()
        writer.close()
        reader, writer = await self.connect()
        await self.send(writer, {"t": "hello", "token": token})
        self.assertEqual((await self.recv(reader))["t"], "welcome")
        deck = await self.recv(reader)
        self.assertEqual([p["id"] for p in deck["pages"]], ["main", "media"])

    async def test_press_runs_the_configured_action(self):
        reader, writer, _ = await self.paired_connection()
        await self.send(writer, {"t": "press", "page": "media", "slot": 1})
        self.assertEqual(await self.recv(reader), {"t": "action_result", "page": "media",
                                                   "slot": 1, "ok": True,
                                                   "text": "Play / Pause: done"})
        self.assertEqual(self.actions.ran, [{"type": "media", "key": "play_pause"}])

    async def test_page_button_switches_page_on_the_3ds(self):
        reader, writer, _ = await self.paired_connection()
        await self.send(writer, {"t": "press", "page": "main", "slot": 5})
        result = await self.recv(reader)
        self.assertEqual(result["show"], "media")
        self.assertEqual(self.actions.ran, [])  # nothing ran on the PC

    async def test_empty_slot_gets_an_error_and_a_fresh_deck(self):
        reader, writer, _ = await self.paired_connection()
        await self.send(writer, {"t": "press", "page": "main", "slot": 11})
        self.assertFalse((await self.recv(reader))["ok"])
        self.assertEqual((await self.recv(reader))["t"], "deck")
        self.assertEqual(self.actions.ran, [])

    async def test_bad_press_messages_are_ignored(self):
        reader, writer, _ = await self.paired_connection()
        for msg in [{"t": "press"}, {"t": "press", "page": "main", "slot": "0"},
                    {"t": "press", "page": "main", "slot": True},
                    {"t": "press", "page": "main", "slot": 0, "action": {"type": "launch"}}]:
            await self.send(writer, msg)
        await self.send(writer, {"t": "ping"})
        # Only the last one is a real press (its extra "action" field is never read).
        self.assertEqual((await self.recv(reader))["t"], "action_result")
        self.assertEqual(await self.recv(reader), {"t": "pong"})
        self.assertEqual(self.actions.ran, [{"type": "launch", "target": "spotify:", "args": ""}])

    async def test_failed_action_is_reported(self):
        self.write_config([{"slot": 0, "id": "bad", "label": "Bad",
                            "action": {"type": "launch", "target": "broken.exe"}}])
        self.config.reload()
        reader, writer, _ = await self.paired_connection()
        await self.send(writer, {"t": "press", "page": "main", "slot": 0})
        result = await self.recv(reader)
        self.assertFalse(result["ok"])
        self.assertEqual(result["text"], "Bad: Windows could not open it")

    async def test_press_before_pairing_is_ignored(self):
        reader, writer = await self.connect()
        await self.send(writer, {"t": "press", "page": "main", "slot": 0})
        await self.send(writer, {"t": "ping"})
        self.assertEqual(await self.recv(reader), {"t": "pong"})
        self.assertEqual(self.actions.ran, [])

    async def test_mapped_key_presses_its_button(self):
        reader, writer, _ = await self.paired_connection()
        await self.send(writer, {"t": "key", "key": "x"})   # the starter deck: X = Play / Pause
        result = await self.recv(reader)
        self.assertEqual(result, {"t": "action_result", "key": "x", "ok": True,
                                  "text": "Play / Pause: done"})
        self.assertEqual(self.actions.ran, [{"type": "media", "key": "play_pause"}])
        self.assertEqual(json.loads(self.log.path.read_text().splitlines()[-1])["by"], "key")

    async def test_key_without_a_button_gets_a_fresh_deck(self):
        reader, writer, _ = await self.paired_connection()
        await self.send(writer, {"t": "key", "key": "y"})   # Y types on the 3DS; nothing to run here
        self.assertFalse((await self.recv(reader))["ok"])
        self.assertEqual((await self.recv(reader))["t"], "deck")
        await self.send(writer, {"t": "key", "key": 5})     # not a key name: ignored
        await self.send(writer, {"t": "ping"})
        self.assertEqual(await self.recv(reader), {"t": "pong"})
        self.assertEqual(self.actions.ran, [])

    async def test_unpaired_3ds_is_dropped(self):
        reader, writer, token = await self.paired_connection()
        device = self.pairing.check_token(token)
        self.assertEqual(self.relay.online_devices(), {device})
        self.pairing.forget(device)
        self.relay.drop_device(device)
        self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")   # connection closed
        reader, writer = await self.connect()
        await self.send(writer, {"t": "hello", "token": token})
        self.assertEqual((await self.recv(reader))["t"], "pair_needed")

    async def test_stopping_hangs_up_on_every_3ds(self):
        reader, _, _ = await self.paired_connection()
        self.relay.drop_all()
        self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")   # the link is closed

    async def test_saving_config_pushes_the_new_deck(self):
        reader, writer, _ = await self.paired_connection()
        watcher = asyncio.create_task(self.relay.watch_config(every=0.05))
        try:
            self.write_config([{"slot": 2, "id": "new", "label": "New one",
                                "action": {"type": "media", "key": "next"}}])
            deck = await self.recv(reader)
        finally:
            watcher.cancel()
        self.assertEqual(deck["pages"][0]["buttons"], [{"slot": 2, "label": "New one",
                                                        "kind": "media", "icon": "next",
                                                        "color": ""}])

    # ---- Claude presses buttons ----
    async def ask(self, writer, reader, text):
        """Send a chat message and read past the "thinking" status."""
        await self.send(writer, {"t": "chat", "text": text})
        self.assertEqual((await self.recv(reader))["t"], "chat_status")

    async def test_tool_offers_only_allowed_buttons(self):
        reader, writer, _ = await self.paired_connection()
        await self.ask(writer, reader, "hi")
        await self.recv(reader)
        ids = self.chat.tool("run_actions")["input_schema"]["properties"]["buttons"]["items"]["enum"]
        # Not "snip" (no claude_allowed) and not "to-media" (only a page switch).
        self.assertEqual(ids, ["spotify", "discord", "discord-mute", "youtube",
                               "prev", "play-pause", "next", "vol-down", "mute", "vol-up"])

    async def test_no_allowed_buttons_means_no_tool(self):
        self.write_config([{"slot": 0, "id": "snip", "label": "Snip",
                            "action": {"type": "hotkey", "keys": "win+shift+s"}}])
        self.config.reload()
        reader, writer, _ = await self.paired_connection()
        await self.ask(writer, reader, "hi")
        await self.recv(reader)
        self.assertIsNone(self.chat.tool("run_actions"))

    async def test_claude_presses_without_confirm(self):
        reader, writer, _ = await self.paired_connection()
        await self.ask(writer, reader, "press play-pause next")
        self.assertEqual(await self.recv(reader), {"t": "chat_action", "ok": True,
                                                   "text": "Play / Pause: done"})
        self.assertEqual((await self.recv(reader))["text"], "Next: done")
        reply = await self.recv(reader)
        self.assertEqual(reply["text"], "did:\nplay-pause: done, done\nnext: done, done")
        self.assertEqual(len(self.actions.ran), 2)

    async def test_ask_first_button_waits_for_a(self):
        reader, writer, _ = await self.paired_connection()
        await self.ask(writer, reader, "press spotify discord-mute")
        card = await self.recv(reader)
        self.assertEqual(card["t"], "confirm_request")
        self.assertEqual(card["items"], ["Spotify"])   # Mute Discord has ask_first false
        self.assertEqual(self.actions.ran, [])         # nothing runs before the answer
        await self.send(writer, {"t": "confirm", "id": card["id"], "ok": True})
        self.assertEqual((await self.recv(reader))["text"], "Spotify: done")
        self.assertEqual((await self.recv(reader))["text"], "Mute Discord: done")
        self.assertEqual((await self.recv(reader))["t"], "chat_reply")
        self.assertEqual(len(self.actions.ran), 2)
        events = [(e["event"], e.get("answer")) for e in self.log.read()]
        self.assertEqual(events, [("claude_asked", None), ("confirm", "yes"),
                                  ("ran", None), ("ran", None)])

    async def test_b_cancels_only_the_ask_first_buttons(self):
        reader, writer, _ = await self.paired_connection()
        await self.ask(writer, reader, "press spotify discord-mute")
        card = await self.recv(reader)
        await self.send(writer, {"t": "confirm", "id": card["id"], "ok": False})
        self.assertEqual(await self.recv(reader), {"t": "chat_action", "ok": False,
                                                   "text": "Spotify: cancelled"})
        self.assertEqual((await self.recv(reader))["text"], "Mute Discord: done")
        reply = await self.recv(reader)
        self.assertIn("spotify: not pressed, the user said no", reply["text"])
        self.assertEqual(self.actions.ran, [{"type": "hotkey", "keys": "ctrl+shift+m"}])

    async def test_answer_for_an_old_card_is_ignored(self):
        reader, writer, _ = await self.paired_connection()
        await self.ask(writer, reader, "press spotify")
        card = await self.recv(reader)
        await self.send(writer, {"t": "confirm", "id": "c999", "ok": True})
        await self.send(writer, {"t": "confirm", "id": card["id"], "ok": False, "timeout": True})
        self.assertEqual((await self.recv(reader))["text"], "Spotify: cancelled")
        self.assertIn("no answer on the 3DS", (await self.recv(reader))["text"])
        self.assertEqual(self.actions.ran, [])

    async def test_no_answer_at_all_cancels(self):
        reader, writer, _ = await self.paired_connection()
        with mock.patch.object(server, "CONFIRM_SECONDS", 0), \
             mock.patch.object(server, "CONFIRM_GRACE", 0.1):
            await self.ask(writer, reader, "press spotify")
            card = await self.recv(reader)
            self.assertEqual(await self.recv(reader), {"t": "confirm_close", "id": card["id"]})
            self.assertEqual((await self.recv(reader))["text"], "Spotify: cancelled")
        self.assertEqual(self.actions.ran, [])

    async def test_ids_are_checked_again_on_the_relay(self):
        reader, writer, _ = await self.paired_connection()
        await self.ask(writer, reader, "press snip to-media made-up")
        for _ in range(3):
            self.assertFalse((await self.recv(reader))["ok"])
        reply = await self.recv(reader)
        self.assertIn("made-up: not pressed", reply["text"])
        self.assertEqual(self.actions.ran, [])
        self.assertEqual([e["event"] for e in self.log.read()], ["refused"] * 3)

    async def test_taps_are_logged_too(self):
        reader, writer, _ = await self.paired_connection()
        await self.send(writer, {"t": "press", "page": "media", "slot": 2})
        await self.recv(reader)
        entry = self.log.read()[0]
        self.assertEqual((entry["by"], entry["button"], entry["ok"]), ("tap", "next", True))

    # ---- voice ----
    async def talk(self, writer, seconds, rate=16360, chunk=3272):
        """Send a recording of this many seconds of silence, like holding A on the 3DS."""
        await self.send(writer, {"t": "voice_start", "rate": rate})
        left = int(seconds * rate) * 2
        while left > 0:
            size = min(chunk, left)
            # The line, then exactly `size` raw bytes with no newline after them.
            writer.write(encode({"t": "voice_data", "bytes": size}) + bytes(size))
            left -= size
        await self.send(writer, {"t": "voice_end"})

    async def test_voice_goes_to_claude(self):
        reader, writer, _ = await self.paired_connection()
        self.voice.text = "press next"
        await self.talk(writer, 1.0)
        self.assertEqual(await self.recv(reader), {"t": "voice_status", "state": "transcribing"})
        self.assertEqual(await self.recv(reader), {"t": "voice_text", "text": "press next"})
        self.assertEqual(await self.recv(reader), {"t": "chat_status", "state": "thinking"})
        self.assertEqual((await self.recv(reader))["text"], "Next: done")   # Claude pressed it
        self.assertEqual((await self.recv(reader))["t"], "chat_reply")
        size, rate, hint = self.voice.heard[0]
        self.assertEqual((size, rate), (16360 * 2, 16360))
        self.assertIn("Spotify", hint)   # button labels help Whisper spell them right
        # Spoken questions join the chat history just like typed ones.
        self.assertEqual(self.chat.seen[0][-1]["content"], "press next")

    async def test_holding_a_starts_loading_the_model(self):
        reader, writer, _ = await self.paired_connection()
        await self.send(writer, {"t": "voice_start", "rate": 16360})
        await self.send(writer, {"t": "ping"})
        await self.recv(reader)              # pong: voice_start has been handled
        await self.relay.voice_loader        # wait for the background load to finish
        self.assertEqual(self.voice.loads, 1)

    async def test_idle_model_is_checked_for_unloading(self):
        watcher = asyncio.create_task(self.relay.watch_voice(every=0.01, idle=60))
        await asyncio.sleep(0.05)
        watcher.cancel()
        self.assertIn(60, self.voice.idle_checks)

    async def test_too_short_is_refused(self):
        reader, writer, _ = await self.paired_connection()
        await self.talk(writer, 0.1)
        self.assertEqual((await self.recv(reader))["t"], "voice_error")
        self.assertEqual(self.voice.heard, [])

    async def test_nothing_heard(self):
        reader, writer, _ = await self.paired_connection()
        self.voice.text = ""
        await self.talk(writer, 1.0)
        await self.recv(reader)   # transcribing
        self.assertIn("Didn't catch that", (await self.recv(reader))["text"])
        self.assertEqual(self.chat.seen, [])

    async def test_voice_error_is_passed_on(self):
        reader, writer, _ = await self.paired_connection()
        self.voice.text = "fail"
        await self.talk(writer, 1.0)
        await self.recv(reader)   # transcribing
        self.assertEqual(await self.recv(reader), {"t": "voice_error", "text": "pretend voice failure"})

    async def test_cancel_throws_the_audio_away(self):
        reader, writer, _ = await self.paired_connection()
        await self.send(writer, {"t": "voice_start", "rate": 16360})
        writer.write(encode({"t": "voice_data", "bytes": 4000}) + bytes(4000))
        await self.send(writer, {"t": "voice_cancel"})
        await self.send(writer, {"t": "voice_end"})   # nothing left to send
        await self.send(writer, {"t": "ping"})
        self.assertEqual(await self.recv(reader), {"t": "pong"})
        self.assertEqual(self.voice.heard, [])

    async def test_recording_is_capped(self):
        reader, writer, _ = await self.paired_connection()
        with mock.patch.object(server, "MAX_SECONDS", 1):
            await self.talk(writer, 2.0, rate=8000, chunk=16000)
            await self.recv(reader)   # transcribing
            await self.recv(reader)   # voice_text
        self.assertEqual(self.voice.heard[0][0], 8000 * 2)   # only the first second

    async def test_voice_off_says_so(self):
        self.relay.voice = None
        reader, writer, _ = await self.paired_connection()
        await self.send(writer, {"t": "voice_start", "rate": 16360})
        self.assertIn("Voice is off", (await self.recv(reader))["text"])

    async def test_audio_before_pairing_is_skipped_cleanly(self):
        reader, writer = await self.connect()
        await self.send(writer, {"t": "voice_start", "rate": 16360})
        # Bytes that look like a message must still be read as audio, not as a line.
        fake = b'{"t":"ping"}\n'
        writer.write(encode({"t": "voice_data", "bytes": len(fake)}) + fake)
        await self.send(writer, {"t": "voice_end"})
        await self.send(writer, {"t": "ping"})
        self.assertEqual(await self.recv(reader), {"t": "pong"})   # only one pong
        await self.send(writer, {"t": "ping"})
        self.assertEqual(await self.recv(reader), {"t": "pong"})
        self.assertEqual(self.voice.heard, [])

    async def test_bad_audio_length_drops_the_connection(self):
        reader, writer, _ = await self.paired_connection()
        await self.send(writer, {"t": "voice_data", "bytes": 10_000_000})
        self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")   # closed

    # ---- PC stats ----
    async def test_stats_come_while_watching_and_stop_after(self):
        reader, writer, _ = await self.paired_connection()
        watcher = asyncio.create_task(self.relay.watch_stats(every=0.05))
        try:
            await self.send(writer, {"t": "stats_watch", "on": True})
            first = await self.recv(reader)            # sent straight away
            self.assertEqual((first["t"], first["n"]), ("stats", 1))
            second = await self.recv(reader)           # then on every tick
            self.assertEqual(second["t"], "stats")
            self.assertGreater(second["n"], first["n"])

            await self.send(writer, {"t": "stats_watch", "on": False})
            await self.send(writer, {"t": "ping"})
            while (await self.recv(reader))["t"] != "pong":
                pass                                   # a reading may have been on its way already
            await asyncio.sleep(0.2)                   # a few ticks with nobody watching
            await self.send(writer, {"t": "ping"})
            self.assertEqual(await self.recv(reader), {"t": "pong"})
        finally:
            watcher.cancel()

    async def test_no_readings_when_nobody_watches(self):
        await self.paired_connection()
        watcher = asyncio.create_task(self.relay.watch_stats(every=0.01))
        await asyncio.sleep(0.1)
        watcher.cancel()
        self.assertEqual(self.stats.samples, 0)

    async def test_stats_before_pairing_are_ignored(self):
        reader, writer = await self.connect()
        await self.send(writer, {"t": "stats_watch", "on": True})
        await self.send(writer, {"t": "ping"})
        self.assertEqual(await self.recv(reader), {"t": "pong"})
        self.assertEqual(self.stats.samples, 0)

    # ---- Web search and weather (milestone 8) ----
    async def test_web_tools_and_home_town_are_offered(self):
        self.write_config([], location="Leeds")
        self.config.reload()
        reader, writer, _ = await self.paired_connection()
        await self.ask(writer, reader, "hi")
        await self.recv(reader)
        self.assertEqual(self.chat.tool("web_search")["user_location"],
                         {"type": "approximate", "city": "Leeds"})
        self.assertIsNotNone(self.chat.tool("web_fetch"))
        self.assertIsNotNone(self.chat.tool("get_weather"))
        self.assertIsNone(self.chat.tool("run_actions"))   # this deck has no buttons

    async def test_web_off_leaves_the_web_tools_out(self):
        self.write_config([], web=False)
        self.config.reload()
        reader, writer, _ = await self.paired_connection()
        await self.ask(writer, reader, "hi")
        await self.recv(reader)
        self.assertIsNone(self.chat.tool("web_search"))
        self.assertIsNotNone(self.chat.tool("get_weather"))   # Open-Meteo still works

    async def test_search_status_and_sources_reach_the_3ds(self):
        reader, writer, _ = await self.paired_connection()
        await self.ask(writer, reader, "web hi")
        self.assertEqual(await self.recv(reader), {"t": "chat_status", "state": "working",
                                                   "text": "Searching: something"})
        self.assertEqual(await self.recv(reader), {"t": "chat_reply", "text": "echo: hi",
                                                   "sources": ["example.com"]})

    async def test_a_web_answer_confirms_every_press(self):
        reader, writer, _ = await self.paired_connection()
        await self.ask(writer, reader, "web press play-pause")
        await self.recv(reader)   # the "Searching" status
        card = await self.recv(reader)
        # Play / Pause never asks first, but this answer used the web.
        self.assertEqual(card["t"], "confirm_request")
        self.assertEqual(card["items"], ["Play / Pause"])
        self.assertTrue(card["web"])
        self.assertEqual(self.actions.ran, [])
        await self.send(writer, {"t": "confirm", "id": card["id"], "ok": True})
        self.assertEqual((await self.recv(reader))["text"], "Play / Pause: done")
        self.assertEqual(len(self.actions.ran), 1)

    async def test_b_after_a_web_answer_runs_nothing(self):
        reader, writer, _ = await self.paired_connection()
        await self.ask(writer, reader, "web press play-pause next")
        await self.recv(reader)
        card = await self.recv(reader)
        await self.send(writer, {"t": "confirm", "id": card["id"], "ok": False})
        self.assertEqual((await self.recv(reader))["text"], "Play / Pause: cancelled")
        self.assertEqual((await self.recv(reader))["text"], "Next: cancelled")
        self.assertEqual(self.actions.ran, [])

    async def test_no_web_card_without_the_web(self):
        reader, writer, _ = await self.paired_connection()
        await self.ask(writer, reader, "press spotify")
        self.assertNotIn("web", await self.recv(reader))   # the usual ask-first card

    async def test_weather_uses_the_home_town_and_units(self):
        self.write_config([], location="Leeds", units="imperial")
        self.config.reload()
        reader, writer, _ = await self.paired_connection()
        await self.ask(writer, reader, "weather")
        self.assertEqual((await self.recv(reader))["text"], "weather:\nLeeds: 20 imperial")
        self.assertEqual(self.weather.asked, [("Leeds", "imperial")])

    async def test_weather_for_a_named_place(self):
        reader, writer, _ = await self.paired_connection()
        await self.ask(writer, reader, "weather Paris, Texas")
        self.assertEqual((await self.recv(reader))["text"], "weather:\nParis, Texas: 20 metric")

    async def test_weather_without_a_home_town(self):
        reader, writer, _ = await self.paired_connection()
        await self.ask(writer, reader, "weather")
        self.assertIn("hasn't set a home town", (await self.recv(reader))["text"])
        self.assertEqual(self.weather.asked, [])

    async def test_weather_problems_go_back_to_claude(self):
        reader, writer, _ = await self.paired_connection()
        await self.ask(writer, reader, "weather Atlantis")
        self.assertEqual((await self.recv(reader))["text"],
                         "weather:\nNo weather: No place called 'Atlantis' was found.")

    # ---- Media panel, Media page and output switching (milestone 10) ----
    async def recv_art(self, reader):
        """Read a media_art line and the pixels after it. Returns (message, pixels)."""
        msg = await self.recv(reader)
        self.assertEqual(msg["t"], "media_art")
        return msg, await asyncio.wait_for(reader.readexactly(msg["bytes"]), 2)

    async def test_media_comes_with_its_art_once(self):
        reader, writer, _ = await self.paired_connection()
        await self.send(writer, {"t": "media_watch", "on": True})
        art, pixels = await self.recv_art(reader)           # the picture comes first
        self.assertEqual((art["w"], art["h"], len(pixels)), (128, 128, 128 * 128 * 2))
        self.assertEqual(pixels[:2], b"\x00\xf8")           # red, in RGB565
        media = await self.recv(reader)
        self.assertEqual((media["t"], media["title"], media["app"], media["art"]),
                         ("media", "Song", "Spotify", art["id"]))
        self.assertEqual((media["output"], media["volume"], media["playing"]), ("Speakers", 42, True))

        watcher = asyncio.create_task(self.relay.watch_media(every=0.05))
        try:
            again = await self.recv(reader)                # the next tick: no picture this time
            self.assertEqual((again["t"], again["art"]), ("media", art["id"]))
            self.assertEqual(self.media.art_reads, 1)

            self.media.song = Track("Spotify", "Next song", "Artist", "Other", True, 0.0, 180.0)
            self.media.picture = picture((0, 0, 255))
            msg = await self.recv(reader)
            while msg["t"] != "media_art":                 # a tick may have been on its way
                msg = await self.recv(reader)
            new_pixels = await reader.readexactly(msg["bytes"])
            self.assertNotEqual(msg["id"], art["id"])
            self.assertEqual(new_pixels[:2], b"\x1f\x00")   # blue
            self.assertEqual((await self.recv(reader))["title"], "Next song")
        finally:
            watcher.cancel()

    async def test_nothing_playing(self):
        reader, writer, _ = await self.paired_connection()
        self.media.song = None
        await self.send(writer, {"t": "media_watch", "on": True})
        media = await self.recv(reader)
        self.assertEqual((media["t"], media["title"], media["art"], media["output"]),
                         ("media", "", "", "Speakers"))

    async def test_watching_again_sends_the_art_again(self):
        reader, writer, _ = await self.paired_connection()
        for _ in range(2):
            await self.send(writer, {"t": "media_watch", "on": True})
            await self.recv_art(reader)
            self.assertEqual((await self.recv(reader))["t"], "media")
            await self.send(writer, {"t": "media_watch", "on": False})
        self.assertEqual(self.media.art_reads, 1)   # read once, sent twice

    async def test_media_page_buttons_run_their_actions(self):
        reader, writer, _ = await self.paired_connection()
        await self.send(writer, {"t": "media_key", "key": "next"})
        self.assertEqual(await self.recv(reader),
                         {"t": "media_result", "key": "next", "ok": True, "text": "done"})
        await self.send(writer, {"t": "media_key", "key": "volume_up"})
        self.assertTrue((await self.recv(reader))["ok"])
        self.assertEqual(self.actions.ran, [{"type": "media", "key": "next"},
                                            {"type": "volume", "change": "up", "step": 6}])
        # Anything that isn't a Media page button is ignored.
        await self.send(writer, {"t": "media_key", "key": "launch"})
        await self.send(writer, {"t": "ping"})
        self.assertEqual(await self.recv(reader), {"t": "pong"})
        self.assertEqual(len(self.actions.ran), 2)

    async def test_output_button_needs_two_outputs_then_switches(self):
        reader, writer, _ = await self.paired_connection()
        await self.send(writer, {"t": "media_key", "key": "output"})
        result = await self.recv(reader)
        self.assertFalse(result["ok"])
        self.assertIn("pick two outputs", result["text"])

        self.write_config([], outputs=["Speakers", "Headphones"])
        self.config.reload()
        await self.send(writer, {"t": "media_key", "key": "output"})
        self.assertEqual((await self.recv(reader))["text"], "now Headphones")
        self.assertEqual(self.audio.current, FakeAudio.HEADPHONES)
        await self.send(writer, {"t": "media_key", "key": "output"})
        self.assertEqual((await self.recv(reader))["text"], "now Speakers")

    async def test_deck_button_and_claude_can_switch_outputs(self):
        self.write_config([{"slot": 0, "id": "output", "label": "Output",
                            "action": {"type": "audio_output"}, "claude_allowed": True}],
                          outputs=["Speakers", "Headphones"])
        self.config.reload()
        reader, writer, _ = await self.paired_connection()
        await self.send(writer, {"t": "press", "page": "main", "slot": 0})
        self.assertEqual((await self.recv(reader))["text"], "Output: now Headphones")
        await self.ask(writer, reader, "press output")
        self.assertEqual(await self.recv(reader), {"t": "chat_action", "ok": True, "text": "Output: now Speakers"})

    async def test_media_before_pairing_is_ignored(self):
        reader, writer = await self.connect()
        await self.send(writer, {"t": "media_watch", "on": True})
        await self.send(writer, {"t": "media_key", "key": "next"})
        await self.send(writer, {"t": "ping"})
        self.assertEqual(await self.recv(reader), {"t": "pong"})
        self.assertEqual(self.actions.ran, [])

    def write_config(self, buttons, **settings):
        """Replace config.json with one page holding these buttons, plus any settings
        such as location="Leeds"."""
        data = {"pages": [{"id": "main", "name": "Main", "grid": "3x2", "buttons": buttons}],
                **settings}
        self.config_path.write_text(json.dumps(data), "utf-8")
        later = self.config_path.stat().st_mtime_ns + 2_000_000_000  # a clearly newer time
        os.utime(self.config_path, ns=(later, later))


if __name__ == "__main__":
    unittest.main()
