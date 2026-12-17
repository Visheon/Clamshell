"""TCP server: one task per connected 3DS, reading lines and answering them."""

import asyncio
import logging

from . import VERSION
from .actions import ActionError
from .claude import ClaudeError
from .pairing import PairingError
from .protocol import MAX_LINE, TCP_PORT, decode, encode

log = logging.getLogger("server")

IDLE_TIMEOUT = 15.0      # seconds of silence before we drop a client (3DS pings every 5 s)
TYPING_TIMEOUT = 300.0   # the 3DS can't ping while its keyboard is open, so wait longer
MAX_PROMPT_CHARS = 1000  # longest question passed on to Claude
MAX_HISTORY = 20         # messages of chat history kept per 3DS (10 questions + answers)
CONFIG_CHECK_EVERY = 2.0 # seconds between looks at config.json for changes


class Client:
    """One connected 3DS."""

    def __init__(self, writer: asyncio.StreamWriter):
        self.writer = writer
        self.addr = writer.get_extra_info("peername")[0]
        self.device = None       # device id once paired, None until then
        self.history = []        # chat so far, in the Claude API's message format
        self.chat_task = None    # the Claude request in progress, if any
        self.timeout = IDLE_TIMEOUT
        self.send_lock = asyncio.Lock()

    async def send(self, msg: dict):
        # The chat task and the read loop can both send; the lock stops their
        # bytes from interleaving.
        async with self.send_lock:
            self.writer.write(encode(msg))
            await self.writer.drain()


class RelayServer:
    def __init__(self, pc_name: str, pairing, chat=None, config=None, actions=None):
        self.pc_name = pc_name
        self.pairing = pairing   # a Pairing (pairing.py)
        self.chat = chat         # a ClaudeChat (claude.py), or None when there's no API key
        self.config = config     # a ConfigFile (config.py), or None for no deck
        self.actions = actions   # an Actions (actions.py) that runs the buttons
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
                await self.handle_message(client, msg)
        except asyncio.TimeoutError:
            log.info("%s went quiet for %.0f s, dropping it", client.addr, client.timeout)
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
            await client.send({"t": "chat_error", "text":
                               "Chat is off: no API key on the PC. "
                               "Run: py -m clamshell_relay --set-key"})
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
        try:
            # Only add to the history once Claude has answered, so a failed
            # request never leaves a question without an answer in it.
            answer = await self.chat.reply(client.history + [question])
        except ClaudeError as e:
            await self.send_quietly(client, {"t": "chat_error", "text": str(e)})
            return
        except Exception:
            log.exception("chat request failed")
            await self.send_quietly(client, {"t": "chat_error", "text": "Something went wrong on the PC."})
            return
        client.history += [question, {"role": "assistant", "content": answer}]
        del client.history[:-MAX_HISTORY]  # forget the oldest messages
        log.info("%s asked %d chars, Claude answered %d chars", client.addr, len(text), len(answer))
        await self.send_quietly(client, {"t": "chat_reply", "text": answer})

    async def send_quietly(self, client: Client, msg: dict):
        """Send, but don't crash the chat task if the 3DS has been shut mid-way"""
        try:
            await client.send(msg)
        except (ConnectionError, RuntimeError):
            log.info("%s left before the reply arrived", client.addr)

    # ---- Deck buttons ----

    async def press(self, client: Client, page, slot):
        """A button was tapped on the 3DS. Look it up in our own config and run it."""
        if not isinstance(page, str) or isinstance(slot, bool) or not isinstance(slot, int):
            return  # not a real press message
        result = {"t": "action_result", "page": page, "slot": slot}
        button = self.config.deck.find(page, slot) if self.config else None
        if button is None:
            # The 3DS has an old deck: say so, and send it the current one.
            log.warning("%s pressed %s/%s, but there is no button there", client.addr, page, slot)
            await client.send({**result, "ok": False, "text": "That button is gone. Deck updated."})
            if self.config:
                await client.send(self.config.deck.for_3ds())
            return

        action = button.action
        if action["type"] == "page":
            # Switching pages happens on the 3DS; we just tell it where to go.
            await client.send({**result, "ok": True, "text": "", "show": action["page"]})
            return
        try:
            # Windows calls can block for a moment, so run them in a worker thread
            # and keep the event loop free for the other connections.
            done = await asyncio.to_thread(self.actions.run, action)
        except ActionError as e:
            log.warning("%s pressed %r: %s", client.addr, button.id, e)
            await client.send({**result, "ok": False, "text": f"{button.label}: {e}"})
            return
        except Exception:
            log.exception("action %r failed", button.id)
            await client.send({**result, "ok": False, "text": f"{button.label}: failed on the PC"})
            return
        log.info("%s pressed %r: %s", client.addr, button.id, done)
        await client.send({**result, "ok": True, "text": f"{button.label}: {done}"})

    async def push_deck_to_all(self):
        """Send the current deck to every paired 3DS, e.g. after config.json changed."""
        msg = self.config.deck.for_3ds()
        for client in list(self.clients):
            if client.device is not None:
                await self.send_quietly(client, msg)

    async def watch_config(self, every: float = CONFIG_CHECK_EVERY):
        """Runs forever: when you save config.json, load it and update every 3DS."""
        while True:
            await asyncio.sleep(every)
            if self.config.reload_if_changed():
                await self.push_deck_to_all()
