"""The config app: a small web server on this PC only, for editing the deck in a browser.

Open http://localhost:47880 while the relay runs. The page (web/index.html, app.css
and app.js) reads and saves config.json through a few JSON addresses:

    GET  /api/config          the whole config.json, its version and what the editor needs
    PUT  /api/config          save a new config.json (checked first, pushed to every 3DS)
    GET  /api/status          pairing code, paired consoles, which are online, config version
    GET  /api/outputs         the PC's sound outputs, for the Media tab
    POST /api/pairing/code    make a new pairing code
    POST /api/pairing/forget  unpair one 3DS

It is plain HTTP/1.1 on asyncio streams, like the 3DS link: read one request,
answer it, close the connection. It only listens on 127.0.0.1, so nothing else on
your Wi-Fi can reach it, and it checks every request came from its own page.
"""

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path

from . import VERSION
from .actions import MEDIA_KEYS, NAMED_KEYS, TYPES, VOLUME_KEYS, ActionError
from .config import BUILT_IN, GRIDS, KEYS, MAX_LABEL, MAX_OUTPUTS, MAX_PAGES, problems

log = logging.getLogger("webapp")

WEB_PORT = 47880
WEB_DIR = Path(__file__).parent / "web"
MAX_HEADER_LINE = 8 * 1024    # longest request line or header we read
MAX_HEADERS = 50
MAX_BODY = 256 * 1024         # a big config.json is about 20 KB
REQUEST_TIMEOUT = 10.0        # seconds a browser gets to send its whole request

# The only files the page is made of. Anything else is a 404, so a path like
# /../../paired.json can never reach a file on the disk.
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}

# Sent with every answer. The browser then refuses to run scripts from anywhere
# else, to show the page inside another site, or to guess file types.
SAFE_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


class HttpError(Exception):
    """Stop and answer with this status and a short reason."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass
class Request:
    method: str
    path: str
    headers: dict    # names in lower case
    body: bytes

    def json(self):
        if self.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            raise HttpError(415, "send JSON")
        try:
            return json.loads(self.body.decode("utf-8"))
        except ValueError:
            raise HttpError(400, "that isn't valid JSON")


async def read_request(reader: asyncio.StreamReader) -> Request:
    """Read one HTTP request: the request line, the headers, then the body."""
    line = (await reader.readline()).decode("latin-1").strip()
    parts = line.split(" ")
    if len(parts) != 3 or not parts[2].startswith("HTTP/1."):
        raise HttpError(400, "not an HTTP request")
    method, target, _ = parts

    headers = {}
    while True:
        line = (await reader.readline()).decode("latin-1")
        if line in ("\r\n", "\n", ""):
            break   # a blank line ends the headers
        if len(headers) >= MAX_HEADERS or ":" not in line:
            raise HttpError(400, "bad headers")
        name, value = line.split(":", 1)
        headers[name.strip().lower()] = value.strip()

    try:
        length = int(headers.get("content-length", "0"))
    except ValueError:
        raise HttpError(400, "bad Content-Length")
    if not 0 <= length <= MAX_BODY:
        raise HttpError(413, "too big")
    body = await reader.readexactly(length) if length else b""
    return Request(method, target.split("?")[0], headers, body)


def response(status: int, body: bytes, content_type: str) -> bytes:
    """The bytes of a whole HTTP answer."""
    head = [f"HTTP/1.1 {status} {HTTPStatus(status).phrase}",
            f"Content-Type: {content_type}",
            f"Content-Length: {len(body)}",
            "Connection: close"]
    head += [f"{name}: {value}" for name, value in SAFE_HEADERS.items()]
    return ("\r\n".join(head) + "\r\n\r\n").encode("latin-1") + body


def json_response(status: int, data) -> bytes:
    return response(status, json.dumps(data).encode("utf-8"), "application/json")


class WebApp:
    def __init__(self, relay, port: int = WEB_PORT):
        self.relay = relay    # the RelayServer: its config, pairing and connected consoles
        self.port = port
        # The names a browser may use for this server. Anything else is a page on
        # another site that tricked DNS into pointing at 127.0.0.1 ("DNS rebinding").
        self.hosts = {f"localhost:{port}", f"127.0.0.1:{port}"}

    @property
    def url(self) -> str:
        return f"http://localhost:{self.port}"

    async def start(self, host: str = "127.0.0.1"):
        server = await asyncio.start_server(self.handle, host, self.port, limit=MAX_HEADER_LINE)
        log.info("config app on %s", self.url)
        return server

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        """Runs once per request: read it, answer it, close."""
        try:
            try:
                request = await asyncio.wait_for(read_request(reader), REQUEST_TIMEOUT)
                answer = await self.route(request)
            except HttpError as e:
                answer = json_response(e.status, {"error": e.message})
            except (ValueError, asyncio.LimitOverrunError):
                answer = json_response(400, {"error": "request too long"})
            writer.write(answer)
            await writer.drain()
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, ConnectionError):
            pass   # the browser gave up or closed the tab; nothing to answer
        except Exception:
            log.exception("config app request failed")
        finally:
            writer.close()

    def check_origin(self, request: Request):
        """Turn away requests that didn't come from this app's own page."""
        if request.headers.get("host") not in self.hosts:
            raise HttpError(403, "wrong host")
        if request.method != "GET":
            # Another website can make your browser send a form here, but it
            # can't add a custom header without the browser asking us first,
            # and we never say yes. So this header proves it's our own page.
            origin = request.headers.get("origin")
            if request.headers.get("x-clamshell") != "1" or (
                    origin and origin.removeprefix("http://") not in self.hosts):
                raise HttpError(403, "not from the config app")

    async def route(self, request: Request) -> bytes:
        """Pick what to do from the method and path."""
        self.check_origin(request)
        where = (request.method, request.path)
        if request.method == "GET" and request.path in STATIC:
            name, content_type = STATIC[request.path]
            return response(200, (WEB_DIR / name).read_bytes(), content_type)
        if where == ("GET", "/api/config"):
            return json_response(200, self.get_config())
        if where == ("PUT", "/api/config"):
            return await self.put_config(request.json())
        if where == ("GET", "/api/status"):
            return json_response(200, self.status())
        if where == ("GET", "/api/outputs"):
            return json_response(200, await self.outputs())
        if where == ("POST", "/api/pairing/code"):
            self.relay.pairing.new_code()
            log.info("new pairing code from the config app: %s", self.relay.pairing.code)
            return json_response(200, self.status())
        if where == ("POST", "/api/pairing/forget"):
            return self.forget(request.json())
        raise HttpError(404, "nothing here")

    # ---- The deck ----

    def get_config(self) -> dict:
        config, version = self.relay.config.read()
        return {"config": config, "version": version, "path": str(self.relay.config.path),
                "options": OPTIONS}

    async def put_config(self, data) -> bytes:
        """Check a whole new config.json, save it and send the new deck to every 3DS."""
        if not isinstance(data, dict) or not isinstance(data.get("config"), dict):
            raise HttpError(400, "send {\"config\": {...}, \"version\": \"...\"}")
        # Someone saved config.json (in Notepad, or another tab) since this page
        # loaded it. Saving now would throw their change away, so refuse.
        if data.get("version") != self.relay.config.version():
            return json_response(409, {"error": "config.json changed on the PC since you opened it"})
        found = problems(data["config"])
        if found:
            return json_response(400, {"error": "not saved", "problems": found})
        version = self.relay.config.save(data["config"])
        await self.relay.push_deck_to_all()
        log.info("config.json saved from the config app, deck sent to the 3DS")
        return json_response(200, {"version": version})

    # ---- Sound outputs ----

    async def outputs(self) -> dict:
        """The outputs plugged in now, and which one plays, for the Media tab's tick boxes."""
        audio = self.relay.audio
        if audio is None:
            return {"outputs": [], "error": "Output switching is off on this PC: run "
                    "py -m pip install -r requirements.txt in the relay folder, then restart the relay."}
        try:
            # Both calls wait on Windows for a moment: keep them off the event loop.
            found = await asyncio.to_thread(audio.outputs)
            now = (await asyncio.to_thread(audio.state)).output
        except ActionError as e:
            return {"outputs": [], "error": f"Couldn't list the outputs: {e}."}
        return {"outputs": [{"name": o.name, "current": bool(now and o.id == now.id)} for o in found]}

    # ---- Pairing and status ----

    def status(self) -> dict:
        pairing = self.relay.pairing
        online = self.relay.online_devices()
        locked = max(0, round(pairing.locked_until - time.monotonic()))
        return {
            "relay": VERSION,
            "pc": self.relay.pc_name,
            "chat": self.relay.chat is not None,
            "code": pairing.code,
            "locked": locked,   # seconds until pairing works again after 5 wrong codes
            "version": self.relay.config.version(),
            "devices": [{"id": d["id"], "name": d.get("name", "?"), "paired_at": d.get("paired_at", 0),
                         "online": d["id"] in online} for d in pairing.devices],
        }

    def forget(self, data) -> bytes:
        device = data.get("id") if isinstance(data, dict) else None
        if not isinstance(device, str) or not self.relay.pairing.forget(device):
            raise HttpError(404, "no 3DS with that id")
        self.relay.drop_device(device)
        return json_response(200, self.status())


# What the editor offers in its drop-downs, from the same lists the relay checks
# against, so the page and the relay can't disagree.
OPTIONS = {
    "grids": list(GRIDS),
    "max_pages": MAX_PAGES,
    "max_label": MAX_LABEL,
    "types": list(TYPES),
    "media_keys": list(MEDIA_KEYS),
    "volume_changes": list(VOLUME_KEYS),
    "named_keys": list(NAMED_KEYS),
    "keys": list(KEYS),
    "built_in": BUILT_IN,
    "max_outputs": MAX_OUTPUTS,
}
