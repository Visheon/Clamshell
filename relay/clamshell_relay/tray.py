"""The icon next to the Windows clock, for when the relay runs without a window.

pystray draws the icon and runs its menu on a thread of its own, while the relay
runs on asyncio in the main thread. So a click never touches the relay directly:
"Quit" is handed over with loop.call_soon_threadsafe, which is the one asyncio
call that's safe from another thread.
"""

import ctypes
import json
import logging
import os
import sys
import urllib.request
import webbrowser
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import startup
from .webapp import WEB_DIR

log = logging.getLogger("tray")

MAX_LOG = 1_000_000   # bytes before relay.log is moved aside to relay.log.1


def log_path() -> Path:
    """%APPDATA%\\Clamshell\\relay.log, next to config.json."""
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "Clamshell" / "relay.log"


def log_to_file(path: Path):
    """Without a window there's nowhere to print, so the log goes in a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(path, maxBytes=MAX_LOG, backupCount=1, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler],
                        format="%(asctime)s %(name)s: %(message)s")
    # A program without a window has no stdout or stderr at all (they're None), and
    # libraries that print to them would crash. The speech model's download bar does.
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")


def show_error(text: str):
    """A plain Windows message box, for problems that stop the relay from starting."""
    log.error("%s", text)
    if sys.platform == "win32":
        ctypes.windll.user32.MessageBoxW(None, text, "Clamshell", 0x10)   # 0x10: the error icon


def already_running(url: str) -> bool:
    """True if another Clamshell answers at the config app's address."""
    try:
        with urllib.request.urlopen(f"{url}/api/status", timeout=2) as answer:
            return "relay" in json.load(answer)
    except (OSError, ValueError):
        return False


def status_line(relay) -> str:
    """The menu's first line."""
    count = len(relay.online_devices())
    if count == 0:
        return "No 3DS connected"
    return "3DS connected" if count == 1 else f"{count} 3DS consoles connected"


class Tray:
    def __init__(self, relay, url: str, loop, stop):
        self.relay = relay
        self.url = url      # the config app's address
        self.loop = loop    # the asyncio loop the relay runs on
        self.stop = stop    # an asyncio.Event; setting it ends the relay
        self.icon = None

    def start(self):
        """Show the icon. Returns straight away; the menu runs on its own thread."""
        import pystray   # imported here because it needs a desktop, which the tests don't have
        from PIL import Image

        item = pystray.MenuItem
        # The texts that change are functions: pystray calls them again each time the menu opens.
        menu = pystray.Menu(
            item(lambda _: status_line(self.relay), None, enabled=False),
            item(lambda _: f"Pairing code: {self.relay.pairing.code}", self.open_pairing),
            pystray.Menu.SEPARATOR,
            item("Open config app", self.open_config, default=True),   # default: double-click
            item("Start with Windows", self.toggle_startup, checked=lambda _: startup.is_on(),
                 visible=startup.available()),
            item("Open the log", self.open_log),
            pystray.Menu.SEPARATOR,
            item("Quit", self.quit))
        self.icon = pystray.Icon("clamshell", Image.open(WEB_DIR / "icon.png"), "Clamshell", menu)
        self.icon.run_detached()

    # pystray calls these on its own thread, with the icon and the item clicked.

    def open_config(self, *_):
        webbrowser.open(self.url)

    def open_pairing(self, *_):
        webbrowser.open(f"{self.url}/#pairing")

    def toggle_startup(self, *_):
        try:
            startup.turn(not startup.is_on())
        except OSError as e:
            log.error("couldn't change Start with Windows: %s", e)

    def open_log(self, *_):
        os.startfile(log_path())

    def quit(self, *_):
        self.loop.call_soon_threadsafe(self.stop.set)

    def close(self):
        """Take the icon away, or it would stay by the clock until you point at it."""
        if self.icon:
            self.icon.stop()
