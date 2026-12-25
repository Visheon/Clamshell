"""The config app: a small web server on this PC only, for editing the deck in a browser.

Open http://localhost:47880 while the relay runs. The page (web/index.html, app.css
and app.js) reads and saves config.json through a few JSON addresses:

    GET  /api/config          the whole config.json, its version and what the editor needs
    PUT  /api/config          save a new config.json (checked first, pushed to every 3DS)
    GET  /api/status          pairing code, paired consoles, which are online, config version
    GET  /api/outputs         the PC's sound outputs, for Settings > Media and sound
    GET  /api/theme           theme.json, the ready-made themes and the wallpaper's colours
    PUT  /api/theme           save a new theme.json (checked first, sent to every 3DS)
    PUT  /api/wallpaper       a picture file as the new wallpaper
    DELETE /api/wallpaper     no wallpaper
    GET  /wallpaper.png       the wallpaper as the 3DS shows it, for the preview
    POST /api/pairing/code    make a new pairing code
    POST /api/pairing/forget  unpair one 3DS
    PUT  /api/key             check and save the Anthropic API key, and turn chat on
    DELETE /api/key           forget the key and turn chat off
    POST /api/startup         start Clamshell with Windows, or stop doing that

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

from keyring.errors import KeyringError

from . import VERSION, apikey, startup
from .actions import MEDIA_KEYS, NAMED_KEYS, TYPES, VOLUME_KEYS, ActionError
from .claude import ClaudeError, check_key
from .config import (BUILT_IN, COLORS, GRIDS, ICON_GROUPS, ICONS, KEYS, MAX_LABEL, MAX_OUTPUTS, MAX_PAGES,
                     MEDIA_BUTTONS, PANELS, problems)
from . import theme as themes

log = logging.getLogger("webapp")

WEB_PORT = 47880
WEB_DIR = Path(__file__).parent / "web"
MAX_HEADER_LINE = 8 * 1024    # longest request line or header we read
MAX_HEADERS = 50
MAX_BODY = 256 * 1024         # a big config.json is about 20 KB
MAX_PICTURE = themes.MAX_PICTURE   # a wallpaper photo can be a few MB
REQUEST_TIMEOUT = 10.0        # seconds a browser gets to send its whole request

# The only files the page is made of. Anything else is a 404, so a path like
# /../../paired.json can never reach a file on the disk.
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/icon.png": ("icon.png", "image/png"),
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
    path = target.split("?")[0]
    if not 0 <= length <= (MAX_PICTURE if path == "/api/wallpaper" else MAX_BODY):
        raise HttpError(413, "too big")
    body = await reader.readexactly(length) if length else b""
    return Request(method, path, headers, body)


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
        self.startup = startup   # swapped in the tests, so they don't touch the registry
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
        if where == ("GET", "/api/theme"):
            return json_response(200, self.get_theme())
        if where == ("PUT", "/api/theme"):
            return await self.put_theme(request.json())
        if where == ("PUT", "/api/wallpaper"):
            return await self.put_wallpaper(request)
        if where == ("DELETE", "/api/wallpaper"):
            await asyncio.to_thread(self.theme().remove_wallpaper)
            await self.relay.push_theme_to_all()
            return json_response(200, self.get_theme())
        if where == ("GET", "/wallpaper.png"):
            path = self.theme().wall_path
            if not path.exists():
                raise HttpError(404, "no wallpaper")
            return response(200, path.read_bytes(), "image/png")
        if where == ("POST", "/api/pairing/code"):
            self.relay.pairing.new_code()
            log.info("new pairing code from the config app: %s", self.relay.pairing.code)
            return json_response(200, self.status())
        if where == ("POST", "/api/pairing/forget"):
            return self.forget(request.json())
        if where == ("PUT", "/api/key"):
            return await self.put_key(request.json())
        if where == ("DELETE", "/api/key"):
            await asyncio.to_thread(apikey.forget_key)
            self.relay.chat = None
            log.info("API key deleted from the config app, chat is off")
            return json_response(200, self.status())
        if where == ("POST", "/api/startup"):
            return self.set_startup(request.json())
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

    # ---- Theme and wallpaper ----

    def theme(self):
        if self.relay.theme is None:
            raise HttpError(404, "themes are off")
        return self.relay.theme

    def get_theme(self) -> dict:
        theme = self.theme()
        data, version = theme.read()
        name, colors = theme.colors()
        return {"theme": data, "version": version, "name": name, "colors": colors,
                "presets": themes.PRESETS, "choices": theme.choices(),
                "wallpaper": theme.wall_id, "palette": theme.palette,
                "wallpaper_colors": themes.colors_from_palette(theme.palette) if theme.palette else None}

    async def put_theme(self, data) -> bytes:
        """Check a whole new theme.json, save it and send the new look to every 3DS."""
        theme = self.theme()
        if not isinstance(data, dict) or not isinstance(data.get("theme"), dict):
            raise HttpError(400, "send {\"theme\": {...}, \"version\": \"...\"}")
        if data.get("version") != theme.version():
            return json_response(409, {"error": "theme.json changed on the PC since you opened it"})
        found = themes.problems(data["theme"])
        if found:
            return json_response(400, {"error": "not saved", "problems": found})
        await asyncio.to_thread(theme.save, data["theme"])
        await self.relay.push_theme_to_all()
        log.info("theme.json saved from the config app, sent to the 3DS")
        return json_response(200, self.get_theme())

    async def put_wallpaper(self, request: Request) -> bytes:
        """A picture file from the page becomes the wallpaper (cut to 400 x 240)."""
        theme = self.theme()
        if not request.headers.get("content-type", "").startswith("image/"):
            raise HttpError(415, "send a picture")
        try:
            # Decoding a big photo takes a moment: keep it off the event loop.
            await asyncio.to_thread(theme.set_wallpaper, request.body)
        except themes.ThemeError as e:
            raise HttpError(400, str(e))
        await self.relay.push_theme_to_all()
        log.info("new wallpaper from the config app, sent to the 3DS")
        return json_response(200, self.get_theme())

    # ---- Sound outputs ----

    async def outputs(self) -> dict:
        """The outputs plugged in now, and which one plays, for the tick boxes in Settings."""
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
            "setup": not pairing.devices,   # nothing paired yet: the page shows the setup steps
            # True or False, or None when it can't start with Windows (not the built app).
            "startup": self.startup.is_on() if self.startup.available() else None,
            "code": pairing.code,
            "locked": locked,   # seconds until pairing works again after 5 wrong codes
            "version": self.relay.config.version(),
            "theme_version": self.relay.theme.version() if self.relay.theme else "",
            "devices": [{"id": d["id"], "name": d.get("name", "?"), "paired_at": d.get("paired_at", 0),
                         "online": d["id"] in online} for d in pairing.devices],
        }

    def forget(self, data) -> bytes:
        device = data.get("id") if isinstance(data, dict) else None
        if not isinstance(device, str) or not self.relay.pairing.forget(device):
            raise HttpError(404, "no 3DS with that id")
        self.relay.drop_device(device)
        return json_response(200, self.status())

    # ---- The API key and starting with Windows ----

    async def put_key(self, data) -> bytes:
        """Try a new API key, save it, and turn chat on without a restart.

        The key only ever travels this way: no answer sends it back to the page.
        """
        key = data.get("key") if isinstance(data, dict) else None
        key = key.strip() if isinstance(key, str) else ""
        if not key or len(key) > 300 or not key.isascii() or not key.isprintable() or " " in key:
            raise HttpError(400, "That doesn't look like an API key.")
        if self.relay.make_chat is None:
            raise HttpError(404, "chat can't be turned on here")
        chat = self.relay.make_chat(key)
        try:
            await check_key(chat.client)
            await asyncio.to_thread(apikey.save_key, key)
        except ClaudeError as e:
            raise HttpError(400, str(e))
        except KeyringError as e:
            log.error("couldn't save the API key: %s", e)
            raise HttpError(500, "Windows couldn't save the key.")
        self.relay.chat = chat
        log.info("new API key from the config app, chat is on")
        return json_response(200, self.status())

    def set_startup(self, data) -> bytes:
        on = data.get("on") if isinstance(data, dict) else None
        if not isinstance(on, bool):
            raise HttpError(400, "send {\"on\": true} or {\"on\": false}")
        if not self.startup.available():
            raise HttpError(404, "only the built Clamshell.exe can start with Windows")
        try:
            self.startup.turn(on)
        except OSError as e:
            log.error("couldn't change Start with Windows: %s", e)
            raise HttpError(500, "Windows didn't allow that.")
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
    "icons": list(ICONS),
    "icon_groups": {group: list(names) for group, names in ICON_GROUPS.items()},
    "colors": COLORS,
    "panels": list(PANELS),
    "media_buttons": MEDIA_BUTTONS,
    "tiles": list(themes.TILES),
    "status_styles": list(themes.STATUS_STYLES),
    "glass": list(themes.GLASS_STEPS),
    "max_darken": themes.MAX_DARKEN,
    "max_saved": themes.MAX_SAVED,
}
