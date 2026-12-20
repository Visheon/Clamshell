"""TCP server: one task per connected 3DS, reading lines and answering them.

Most messages are one line of JSON. Voice is the exception: a "voice_data" line
says how many bytes of raw audio follow it, and those bytes come straight after
the line, with no newline. See read_audio().
"""

import asyncio
import logging

from . import VERSION
from .actions import ActionError
from .claude import TOOL_NAME, WEATHER_TOOL_NAME, ClaudeError, build_tools
from .config import Settings
from .pairing import PairingError
from .protocol import MAX_AUDIO_CHUNK, MAX_LINE, TCP_PORT, decode, encode
from .voice import IDLE_UNLOAD, MAX_SECONDS, MIN_SECONDS, VoiceError, hint_from_labels
from .weather import WeatherError

log = logging.getLogger("server")

IDLE_TIMEOUT = 15.0      # seconds of silence before we drop a client (3DS pings every 5 s)
TYPING_TIMEOUT = 300.0   # the 3DS can't ping while its keyboard is open, so wait longer
MAX_PROMPT_CHARS = 1000  # longest question passed on to Claude
MAX_HISTORY = 20         # messages of chat history kept per 3DS (10 questions + answers)
CONFIG_CHECK_EVERY = 2.0 # seconds between looks at config.json for changes
MAX_CLAUDE_PRESSES = 6   # most buttons Claude may press in one go
CONFIRM_SECONDS = 20     # the 3DS confirm card cancels itself after this long
CONFIRM_GRACE = 5        # extra wait for the 3DS's answer to arrive before we give up
AUDIO_WAIT = 5.0         # seconds to wait for the bytes after a voice_data line
VOICE_CHECK_EVERY = 30.0 # seconds between checks for an idle speech model to unload
STATS_EVERY = 1.5        # seconds between PC stats updates while the Status panel is showing

NO_CHAT = "Chat is off: no API key on the PC. Run: py -m clamshell_relay --set-key"


class Client:
    """One connected 3DS."""

    def __init__(self, writer: asyncio.StreamWriter):
        self.writer = writer
        self.addr = writer.get_extra_info("peername")[0]
        self.device = None       # device id once paired, None until then
        self.history = []        # chat so far, in the Claude API's message format
        self.chat_task = None    # the Claude request in progress, if any
        self.timeout = IDLE_TIMEOUT
        self.confirm = None      # (id, Future) while a confirm card is up on the 3DS
        self.recording = None    # bytearray of audio while A is held, else None
        self.rate = 0            # samples per second of that recording
        self.wants_stats = False # True while the 3DS shows the Status panel
        self.send_lock = asyncio.Lock()

    async def send(self, msg: dict):
        # The chat task and the read loop can both send; the lock stops their
        # bytes from interleaving.
        async with self.send_lock:
            self.writer.write(encode(msg))
            await self.writer.drain()


class RelayServer:
    def __init__(self, pc_name: str, pairing, chat=None, config=None, actions=None, action_log=None,
                 voice=None, stats=None, weather=None):
        self.pc_name = pc_name
        self.pairing = pairing   # a Pairing (pairing.py)
        self.chat = chat         # a ClaudeChat (claude.py), or None when there's no API key
        self.config = config     # a ConfigFile (config.py), or None for no deck
        self.actions = actions   # an Actions (actions.py) that runs the buttons
        self.action_log = action_log  # an ActionLog (actionlog.py), or None for no log
        self.voice = voice       # a Transcriber (voice.py), or None when voice is off
        self.voice_loader = None # the task loading the speech model, while it runs
        self.stats = stats       # a Stats (stats.py) that reads CPU, memory and so on, or None
        self.stats_lock = asyncio.Lock()  # one reading at a time, so network speeds come out right
        self.weather = weather   # a Weather (weather.py), or None to leave get_weather out
        self.confirm_count = 0   # numbers the confirm cards: c1, c2, ...
        self.clients = set()
        self.histories = {}      # device id -> chat history, so a chat survives a reconnect

    async def start(self, host: str = "0.0.0.0", port: int = TCP_PORT):
        """Open the listening socket. Returns the asyncio Server."""
        server = await asyncio.start_server(self.handle_client, host, port, limit=MAX_LINE)
        log.info("listening on TCP %d", port)
        return server

    async def handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        """Runs once per connection, until the 3DS leaves or goes quiet."""
        client = Client(writer)
        log.info("%s connected", client.addr)
        self.clients.add(client)
        try:
            while True:
                line = await asyncio.wait_for(reader.readline(), client.timeout)
                if not line:
                    break  # the 3DS closed the connection
                client.timeout = IDLE_TIMEOUT  # any message ends a "typing" pause
                try:
                    msg = decode(line)
                except ValueError as e:
                    log.warning("%s sent a bad message: %s", client.addr, e)
                    continue
                if msg["t"] == "voice_data":
                    # The audio bytes follow the line: read them now, whatever
                    # else happens, or they'd be mistaken for the next message.
                    self.add_audio(client, await self.read_audio(reader, msg))
                else:
                    await self.handle_message(client, msg)
        except asyncio.TimeoutError:
            log.info("%s went quiet for %.0f s, dropping it", client.addr, client.timeout)
        except asyncio.IncompleteReadError:
            log.info("%s left in the middle of sending audio", client.addr)
        except (ConnectionError, asyncio.LimitOverrunError, ValueError) as e:
            log.info("%s connection error: %s", client.addr, e)
        finally:
            if client.chat_task:
                client.chat_task.cancel()
            self.clients.discard(client)
            writer.close()
            log.info("%s disconnected", client.addr)

    async def handle_message(self, client: Client, msg: dict):
        """Answer one message from a 3DS."""
        kind = msg["t"]

        # These work before pairing.
        if kind == "ping":
            await client.send({"t": "pong"})
        elif kind == "typing":
            client.timeout = TYPING_TIMEOUT
        elif kind == "hello":
            log.info("%s says hello (app %s)", client.addr, msg.get("app", "?"))
            device = self.pairing.check_token(msg.get("token"))
            if device:
                await self.welcome(client, device)
            else:
                log.info("%s is not paired yet. Pairing code: %s", client.addr, self.pairing.code)
                await client.send({"t": "pair_needed"})
        elif kind == "pair":
            await self.pair(client, msg.get("code"))

        # Everything else needs a paired 3DS.
        elif client.device is None:
            log.warning("%s sent %r before pairing, ignored", client.addr, kind)
        elif kind == "chat":
            await self.start_chat(client, msg.get("text"))
        elif kind == "chat_reset":
            if client.chat_task:
                client.chat_task.cancel()
            client.history.clear()
            log.info("%s started a new chat", client.addr)
        elif kind == "press":
            await self.press(client, msg.get("page"), msg.get("slot"))
        elif kind == "key":
            await self.press_key(client, msg.get("key"))
        elif kind == "confirm":
            self.answer_confirm(client, msg)
        elif kind == "voice_start":
            await self.voice_start(client, msg.get("rate"))
        elif kind == "voice_end":
            await self.voice_end(client)
        elif kind == "voice_cancel":
            client.recording = None
            log.info("%s cancelled a recording", client.addr)
        elif kind == "stats_watch":
            await self.stats_watch(client, msg.get("on") is True)
        else:
            log.warning("%s sent unknown message type %r", client.addr, kind)

    async def welcome(self, client: Client, device: str):
        """Mark the client as paired and send the welcome."""
        client.device = device
        client.history = self.histories.setdefault(device, [])
        await client.send({"t": "welcome", "name": self.pc_name, "relay": VERSION,
                           "chat": self.chat is not None})
        if self.config:
            await client.send(self.config.deck.for_3ds())

    async def pair(self, client: Client, code):
        try:
            token = self.pairing.try_pair(code, client.addr)
        except PairingError as e:
            log.info("%s pairing failed: %s", client.addr, e)
            await client.send({"t": "pair_failed", "reason": str(e)})
            return
        await client.send({"t": "paired", "token": token})
        await self.welcome(client, self.pairing.check_token(token))

    async def start_chat(self, client: Client, text):
        """Check a chat message, then ask Claude in the background."""
        if not isinstance(text, str) or not text.strip():
            return
        if self.chat is None:
            await client.send({"t": "chat_error", "text": NO_CHAT})
            return
        if client.chat_task and not client.chat_task.done():
            await client.send({"t": "chat_error", "text": "Still answering your last message."})
            return
        await client.send({"t": "chat_status", "state": "thinking"})
        # create_task runs ask_claude alongside the read loop, so pings keep
        # getting answered while Claude thinks.
        client.chat_task = asyncio.create_task(self.ask_claude(client, text.strip()[:MAX_PROMPT_CHARS]))

    async def ask_claude(self, client: Client, text: str):
        question = {"role": "user", "content": text}
        # The tools are built fresh for every question, so they always match the
        # current config.json. No allowed buttons and web off: no tools, just chat.
        settings = self.config.settings if self.config else Settings()
        buttons = self.config.deck.claude_buttons() if self.config else []
        location = None
        if settings.web and self.weather:
            location = await self.weather.search_location(settings.location)
        tools = build_tools(buttons, web=settings.web, weather=self.weather is not None,
                            location=location)
        log.info("%s asked a question; Claude's tools: %s", client.addr,
                 ", ".join(tool["name"] for tool in tools) or "none")

        async def run_tool(name, tool_input, reply):
            return await self.run_tool(client, name, tool_input, reply, text, settings)

        async def on_status(status):
            # Shown on the 3DS in place of "Claude is thinking".
            await self.send_quietly(client, {"t": "chat_status", "state": "working", "text": status})

        try:
            # Only add to the history once Claude has answered, so a failed
            # request never leaves a question without an answer in it.
            reply = await self.chat.reply(client.history + [question], tools, run_tool, on_status)
        except ClaudeError as e:
            await self.send_quietly(client, {"t": "chat_error", "text": str(e)})
            return
        except Exception:
            log.exception("chat request failed")
            await self.send_quietly(client, {"t": "chat_error", "text": "Something went wrong on the PC."})
            return
        answer = reply.text
        client.history += [question, {"role": "assistant", "content": answer}]
        del client.history[:-MAX_HISTORY]  # forget the oldest messages
        log.info("%s asked %d chars, Claude answered %d chars%s", client.addr, len(text),
                 len(answer), " (used the web)" if reply.used_web else "")
        msg = {"t": "chat_reply", "text": answer}
        if reply.sources:
            msg["sources"] = reply.sources   # website names, shown under the answer
        await self.send_quietly(client, msg)

    async def run_tool(self, client: Client, name: str, tool_input, reply, question: str,
                       settings: Settings) -> str:
        """Claude called one of the relay's own tools. Returns the report for Claude."""
        if name == TOOL_NAME:
            return await self.claude_presses(client, tool_input, question, web=reply.used_web)
        if name == WEATHER_TOOL_NAME and self.weather:
            place = tool_input.get("place", "") if isinstance(tool_input, dict) else ""
            place = (place if isinstance(place, str) else "").strip() or settings.location
            if not place:
                return ("The user hasn't set a home town. Ask which place they mean, and tell "
                        "them they can add \"location\" to config.json on the PC.")
            try:
                return await self.weather.report(place, settings.units)
            except WeatherError as e:
                return f"No weather: {e}"
        return f"There is no tool called {name}."

    async def send_quietly(self, client: Client, msg: dict):
        """Send, but don't crash the chat task if the 3DS has been shut mid-way"""
        try:
            await client.send(msg)
        except (ConnectionError, RuntimeError):
            log.info("%s left before the reply arrived", client.addr)

    # ---- Voice ----

    async def read_audio(self, reader: asyncio.StreamReader, msg: dict) -> bytes:
        """Read the raw audio that follows a voice_data line: {"t": "voice_data", "bytes": 3272}.

        If the length is missing or silly we can't tell where the audio ends and
        the next line starts, so the only safe thing is to drop the connection.
        """
        size = msg.get("bytes")
        if isinstance(size, bool) or not isinstance(size, int) or not 0 < size <= MAX_AUDIO_CHUNK:
            raise ValueError(f"bad voice_data length {size!r}")
        return await asyncio.wait_for(reader.readexactly(size), AUDIO_WAIT)

    async def voice_start(self, client: Client, rate):
        """A was pressed: get ready to collect audio."""
        if self.voice is None:
            await client.send({"t": "voice_error", "text":
                               "Voice is off on the PC. Install it with: "
                               "py -m pip install -r requirements.txt"})
            return
        if client.chat_task and not client.chat_task.done():
            await client.send({"t": "voice_error", "text": "Still answering your last message."})
            return
        if isinstance(rate, bool) or not isinstance(rate, int) or not 8000 <= rate <= 48000:
            await client.send({"t": "voice_error", "text": "The 3DS sent a strange sample rate."})
            return
        client.recording = bytearray()
        client.rate = rate
        log.info("%s started talking", client.addr)
        self.warm_up()

    def warm_up(self):
        """Start loading the speech model now, while the user is still talking.

        By the time A is released the model is usually ready, so the wait for the
        text is the same as if it had been loaded all along.
        """
        if self.voice_loader is None or self.voice_loader.done():
            self.voice_loader = asyncio.create_task(self.load_voice())

    async def load_voice(self):
        try:
            await asyncio.to_thread(self.voice.load)
        except VoiceError as e:
            # hear() tries again and tells the 3DS, so a log line is enough here.
            log.warning("%s", e)

    async def watch_voice(self, every: float = VOICE_CHECK_EVERY, idle: float = IDLE_UNLOAD):
        """Runs forever: frees the speech model's memory once voice hasn't been used for a while."""
        while True:
            await asyncio.sleep(every)
            await asyncio.to_thread(self.voice.unload_if_idle, idle)

    def add_audio(self, client: Client, data: bytes):
        """Keep the audio from one voice_data message, up to MAX_SECONDS in total."""
        if client.device is None or client.recording is None:
            return   # not paired, or no recording started: drop it
        room = MAX_SECONDS * client.rate * 2 - len(client.recording)   # 2 bytes per sample
        client.recording += data[:max(room, 0)]

    async def voice_end(self, client: Client):
        """A was released: transcribe in the background, then ask Claude."""
        audio, client.recording = client.recording, None
        if audio is None:
            return   # no recording going (it was cancelled, or voice is off)
        seconds = len(audio) / 2 / client.rate
        if seconds < MIN_SECONDS:
            await client.send({"t": "voice_error", "text": "Too short. Hold A while you talk."})
            return
        await client.send({"t": "voice_status", "state": "transcribing"})
        log.info("%s sent %.1f s of audio", client.addr, seconds)
        client.chat_task = asyncio.create_task(self.hear(client, bytes(audio), client.rate))

    async def hear(self, client: Client, audio: bytes, rate: int):
        """Turn the recording into text, show it on the 3DS, then ask Claude like a typed question."""
        labels = [b.label for page in self.config.deck.pages for b in page.buttons.values()
                  if b.action["type"] != "page"] if self.config else []
        try:
            # Whisper keeps a CPU core busy for a second or two: run it in a worker
            # thread so pings and other consoles still get answered meanwhile.
            text = await asyncio.to_thread(self.voice.transcribe, audio, rate, hint_from_labels(labels))
        except VoiceError as e:
            await self.send_quietly(client, {"t": "voice_error", "text": str(e)})
            return
        except Exception:
            log.exception("transcription failed")
            await self.send_quietly(client, {"t": "voice_error", "text": "Couldn't transcribe that on the PC."})
            return
        if not text:
            await self.send_quietly(client, {"t": "voice_error",
                                             "text": "Didn't catch that. Try again, a bit closer to the mic."})
            return
        text = text[:MAX_PROMPT_CHARS]
        log.info("%s said: %s", client.addr, text)
        # Show what we heard before Claude answers, so a mishearing is obvious.
        await self.send_quietly(client, {"t": "voice_text", "text": text})
        if self.chat is None:
            await self.send_quietly(client, {"t": "chat_error", "text": NO_CHAT})
            return
        await self.send_quietly(client, {"t": "chat_status", "state": "thinking"})
        await self.ask_claude(client, text)

    # ---- PC stats for the Status panel ----

    async def stats_watch(self, client: Client, on: bool):
        """The 3DS switched to the Status panel (on) or away from it (off)."""
        client.wants_stats = on
        log.info("%s %s PC stats", client.addr, "wants" if on else "no longer wants")
        if on and self.stats:
            # Send a reading straight away, so the tiles fill in without waiting for the next tick.
            msg = await self.read_stats()
            if msg:
                await self.send_quietly(client, msg)

    async def read_stats(self):
        """One reading of the PC's stats, or None if it failed."""
        async with self.stats_lock:
            try:
                # Reading the sensors can take up to half a second: keep it off the event loop.
                return await asyncio.to_thread(self.stats.sample)
            except Exception:
                log.exception("reading the PC's stats failed")
                return None

    async def watch_stats(self, every: float = STATS_EVERY):
        """Runs forever: while any 3DS shows the Status panel, send it fresh stats.

        Nobody watching means no readings at all, so the relay costs nothing when
        the panel isn't up.
        """
        while True:
            await asyncio.sleep(every)
            watching = [c for c in self.clients if c.device is not None and c.wants_stats]
            if not watching:
                continue
            msg = await self.read_stats()
            if msg is None:
                continue
            for client in watching:
                await self.send_quietly(client, msg)

    # ---- Deck buttons ----

    async def press(self, client: Client, page, slot):
        """A button was tapped on the 3DS. Look it up in our own config and run it."""
        if not isinstance(page, str) or isinstance(slot, bool) or not isinstance(slot, int):
            return  # not a real press message
        button = self.config.deck.find(page, slot) if self.config else None
        await self.press_button(client, button, {"t": "action_result", "page": page, "slot": slot},
                                f"{page}/{slot}", "tap")

    async def press_key(self, client: Client, key):
        """A 3DS key with a job (X, SELECT, ...) was pressed: run the button it is mapped to."""
        if not isinstance(key, str):
            return
        button = self.config.deck.find_key(key) if self.config else None
        await self.press_button(client, button, {"t": "action_result", "key": key}, key, "key")

    async def press_button(self, client: Client, button, result: dict, where: str, by: str):
        """Run a button the 3DS pressed, by tap or key, and send the action_result."""
        if button is None:
            # The 3DS has an old deck: say so, and send it the current one.
            log.warning("%s pressed %s, but there is no button there", client.addr, where)
            await client.send({**result, "ok": False, "text": "That button is gone. Deck updated."})
            if self.config:
                await client.send(self.config.deck.for_3ds())
            return

        if button.action["type"] == "page":
            # Switching pages happens on the 3DS; we just tell it where to go.
            await client.send({**result, "ok": True, "text": "", "show": button.action["page"]})
            return
        ok, text = await self.run_button(client, button, by)
        await client.send({**result, "ok": ok, "text": f"{button.label}: {text}"})

    async def run_button(self, client: Client, button, by: str) -> tuple[bool, str]:
        """Run one button's action. Used by taps and by Claude.

        Returns (worked, what happened), e.g. (True, "opened"). Every run goes in the action log.
        """
        try:
            # Windows calls can block for a moment, so run them in a worker thread
            # and keep the event loop free for the other connections.
            ok, text = True, await asyncio.to_thread(self.actions.run, button.action)
        except ActionError as e:
            ok, text = False, str(e)
        except Exception:
            log.exception("action %r failed", button.id)
            ok, text = False, "failed on the PC"
        log.info("%s %s pressed %r: %s", client.addr, by, button.id, text)
        self.note("ran", by=by, device=client.device, button=button.id, ok=ok, result=text)
        return ok, text

    def note(self, event: str, **fields):
        """Write one line to the action log, if there is one."""
        if self.action_log:
            if fields.get("device"):
                fields["device"] = fields["device"][:8]   # enough to tell consoles apart
            self.action_log.write(event, **fields)

    # ---- Claude presses buttons ----

    async def claude_presses(self, client: Client, tool_input, question: str, web: bool = False) -> str:
        """Claude called run_actions. Check every id, confirm if needed, then run.

        web is True when Claude searched or read a page while answering. Then
        every button waits for A, ask_first or not: a page could have told
        Claude to press it.
        Returns the report that goes back to Claude as the tool_result.
        """
        ids = tool_input.get("buttons") if isinstance(tool_input, dict) else None
        if not isinstance(ids, list):
            return "Nothing pressed: the input must be {\"buttons\": [ids]}."

        # Check every id against config.json as it is now. Strict mode already
        # limits Claude to the ids we offered, but the file may have changed
        # since, and the relay never trusts what comes back from the network.
        allowed = {b.id for b in self.config.deck.claude_buttons()} if self.config else set()
        report, to_run = [], []
        for button_id in ids[:MAX_CLAUDE_PRESSES]:
            if not isinstance(button_id, str) or button_id not in allowed:
                report.append(f"{button_id}: not pressed, it isn't a button you may press")
                self.note("refused", by="claude", device=client.device, button=str(button_id)[:40])
                await self.show_press(client, False, f"{str(button_id)[:24]}: not allowed")
                continue
            button = self.config.deck.find_by_id(button_id)
            if button not in to_run:
                to_run.append(button)   # the same button twice runs once
        if len(ids) > MAX_CLAUDE_PRESSES:
            report.append(f"Only the first {MAX_CLAUDE_PRESSES} buttons were looked at.")
        if not to_run:
            return "\n".join(report)
        self.note("claude_asked", device=client.device, question=question[:200],
                  buttons=[b.id for b in to_run], web=web)

        # Buttons marked ask_first wait for A on the 3DS, and after a web search
        # all of them do. One card covers them all.
        needs_ok = [b for b in to_run if b.ask_first or web]
        answer = await self.ask_to_confirm(client, needs_ok, web) if needs_ok else "yes"

        for button in to_run:
            if button in needs_ok and answer != "yes":
                why = "the user said no" if answer == "no" else "no answer on the 3DS in time"
                report.append(f"{button.id}: not pressed, {why}")
                await self.show_press(client, False, f"{button.label}: cancelled")
                continue
            ok, text = await self.run_button(client, button, "claude")
            report.append(f"{button.id}: {'done, ' if ok else 'failed, '}{text}")
            await self.show_press(client, ok, f"{button.label}: {text}")
        return "\n".join(report)

    async def ask_to_confirm(self, client: Client, buttons, web: bool = False) -> str:
        """Show a confirm card on the 3DS and wait. Returns "yes", "no" or "timeout".

        web adds a line to the card saying the answer came after a web search.
        """
        self.confirm_count += 1
        confirm_id = f"c{self.confirm_count}"
        # A Future is an empty box we can wait on. answer_confirm() fills it
        # when the 3DS's reply arrives through the read loop.
        answer = asyncio.get_running_loop().create_future()
        client.confirm = (confirm_id, answer)
        try:
            request = {"t": "confirm_request", "id": confirm_id,
                       "items": [b.label for b in buttons], "seconds": CONFIRM_SECONDS}
            if web:
                request["web"] = True
            await client.send(request)
            result = await asyncio.wait_for(answer, CONFIRM_SECONDS + CONFIRM_GRACE)
        except asyncio.TimeoutError:
            # The 3DS should have said "timeout" itself; close its card in case it's stuck.
            result = "timeout"
            await self.send_quietly(client, {"t": "confirm_close", "id": confirm_id})
        finally:
            client.confirm = None
        log.info("%s confirm %s: %s", client.addr, confirm_id, result)
        self.note("confirm", device=client.device, buttons=[b.id for b in buttons], answer=result)
        return result

    def answer_confirm(self, client: Client, msg: dict):
        """The 3DS answered a confirm card: {"t": "confirm", "id": "c1", "ok": true}."""
        if client.confirm is None:
            return   # no card is up (it may have timed out already)
        confirm_id, answer = client.confirm
        if msg.get("id") != confirm_id or answer.done():
            return   # an answer to an old card
        if msg.get("ok") is True:
            answer.set_result("yes")
        else:
            answer.set_result("timeout" if msg.get("timeout") is True else "no")

    async def show_press(self, client: Client, ok: bool, text: str):
        """Tell the 3DS about one of Claude's presses, for a line in the chat."""
        await self.send_quietly(client, {"t": "chat_action", "ok": ok, "text": text})

    async def push_deck_to_all(self):
        """Send the current deck to every paired 3DS, e.g. after config.json changed."""
        msg = self.config.deck.for_3ds()
        for client in list(self.clients):
            if client.device is not None:
                await self.send_quietly(client, msg)

    def online_devices(self) -> set:
        """Device ids of the paired 3DS consoles connected right now."""
        return {client.device for client in self.clients if client.device is not None}

    def drop_device(self, device: str):
        """Close the connection of a 3DS that was just unpaired. It will be asked for a code."""
        for client in list(self.clients):
            if client.device == device:
                log.info("%s was unpaired, closing its connection", client.addr)
                client.writer.close()
        self.histories.pop(device, None)   # its chat goes too

    async def watch_config(self, every: float = CONFIG_CHECK_EVERY):
        """Runs forever: when you save config.json, load it and update every 3DS."""
        while True:
            await asyncio.sleep(every)
            if self.config.reload_if_changed():
                await self.push_deck_to_all()
