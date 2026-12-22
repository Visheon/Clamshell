"""The deck: pages of buttons, loaded from config.json on the PC.

The 3DS only ever says "page main, slot 3 was tapped" or "X was pressed". It never
sends an action, so the relay can only run what is written in this file. That makes
config.json the allowlist: no button in the file, no action on the PC.

The config app (webapp.py) edits the same file: problems() checks a whole new
config before ConfigFile.save() writes it.

From milestone 11 every page and button can also have an "icon" (one of ICONS)
and a "color" (one of COLORS, "#RRGGBB", or none to follow the theme), and "panels" says
which top-screen panels the 3DS shows, in L / R order.
"""

import hashlib
import json
import logging
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .actions import ActionError, check_action

log = logging.getLogger("config")

GRIDS = {"3x2": (3, 2), "3x3": (3, 3), "4x3": (4, 3)}   # columns x rows
MAX_PAGES = 8
MAX_LABEL = 24
MAX_OUTPUTS = 4      # sound outputs the Output button can switch between
ID_RE = re.compile(r"^[a-z0-9_-]{1,24}$")   # short, lowercase, safe to show and log
ASK_FIRST_TYPES = ("launch", "hotkey")      # the plan: these ask before Claude runs them

# 3DS keys you can give a job, in the order the config app lists them. A, B, L, R,
# Start and the D-pad's left and right always keep their own jobs.
KEYS = ("x", "y", "select", "up", "down")
# Jobs the 3DS does by itself, instead of pressing a deck button.
BUILT_IN = {"type": "Type a question", "new_chat": "New chat"}
DEFAULT_KEYS = {"y": "type"}   # a config.json from before milestone 9 has no "keys"

# The icons a page or button can show, in groups for the config app's picker.
# The 3DS has the same pictures in 3ds/gfx/iconset.t3s, in the order of ICONS:
# only the name goes over the link. They are Lucide icons (ISC licence, see
# 3ds/gfx/icons/LICENSE-lucide.txt), named for what a button does.
ICON_GROUPS = {
    "Media and sound": (
        "music", "play", "pause", "prev", "next", "volume", "vol-down", "vol-up", "mic", "mic-off",
        "headphones", "radio", "stop", "shuffle", "repeat", "mute", "speaker", "disc", "playlist",
        "waveform", "forward", "rewind", "vocal", "headset",
    ),
    "Streaming and video": (
        "video", "camera", "video-off", "camera-off", "record", "live", "clapper", "film", "tv",
        "cast", "screen-share", "webcam", "image", "scissors", "satellite", "pip", "sparkles",
    ),
    "Apps and web": (
        "chat", "globe", "window", "terminal", "code", "mail", "message", "chats", "send", "phone",
        "calendar", "clock", "notes", "file", "book", "search", "cart", "bookmark", "link", "rss",
        "news", "map", "compass", "calculator", "palette", "pen", "brush", "todo", "bot", "brain",
        "users", "user",
    ),
    "Games and fun": (
        "gamepad", "controller", "dpad", "joystick", "trophy", "swords", "sword", "dice", "puzzle",
        "ghost", "crown", "target", "heart", "shield", "skull", "rocket", "flag", "gem", "party",
        "smile",
    ),
    "PC and system": (
        "monitor", "cpu", "folder", "power", "lock", "gauge", "cloud", "bolt", "gear", "laptop",
        "keyboard", "mouse", "drive", "ram", "server", "database", "wifi", "wifi-off", "bluetooth",
        "battery", "plug", "printer", "usb", "refresh", "undo", "download", "upload", "trash",
        "copy", "clipboard", "sliders", "unlock", "key", "log-out", "moon", "eye", "eye-off",
        "bell", "bell-off", "maximize", "minimize", "grid", "app", "scan",
    ),
    "Home and life": (
        "home", "star", "bulb", "lamp", "coffee", "pizza", "food", "fan", "thermometer", "sun",
        "rain", "umbrella", "car", "plane", "dog", "cat", "leaf", "flame", "droplet", "timer",
        "alarm", "gift", "shirt", "dumbbell",
    ),
    "Symbols": (
        "plus", "minus", "check", "cross", "up", "down", "left", "right", "circle", "triangle",
        "hash", "info", "help", "warning", "wand",
    ),
}
ICONS = tuple(name for names in ICON_GROUPS.values() for name in names)
# Ready-made colours a page or button can have, by name. Any other colour can be
# given as "#RRGGBB". No colour means "use the theme's accent".
COLORS = {
    "orange": "#FF8A3D", "amber": "#F5B83D", "yellow": "#FACC15", "lime": "#A3E635",
    "green": "#5BD17A", "teal": "#2EC4B6", "cyan": "#22D3EE", "sky": "#38BDF8",
    "blue": "#4C9AFF", "indigo": "#818CF8", "purple": "#A78BFA", "fuchsia": "#E879F9",
    "pink": "#F472B6", "rose": "#FB7185", "red": "#F87171", "brown": "#B08968",
    "slate": "#94A3B8", "white": "#F1F5F9",
}
HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def color_ok(color) -> bool:
    """A colour name from COLORS, a "#RRGGBB" colour, or "" (follow the theme)."""
    return color == "" or color in COLORS or (isinstance(color, str) and bool(HEX_COLOR_RE.match(color)))


def color_hex(color: str) -> str:
    """What the 3DS gets: "#RRGGBB", or "" to follow the theme."""
    return COLORS.get(color, color.upper() if HEX_COLOR_RE.match(color or "") else "")
# The Media page's six buttons on the 3DS (the names server.py's MEDIA_PAGE uses),
# and their colours when config.json's "media_colors" doesn't give one.
MEDIA_BUTTONS = {"previous": "green", "play_pause": "green", "next": "green",
                 "volume_down": "purple", "volume_up": "purple", "output": "purple"}
# Top-screen panels, in the order L and R go through them. Claude always stays,
# because A (talk) and Claude's confirm cards bring it up.
PANELS = ("status", "media", "claude", "wallpaper")
DEFAULT_PANELS = list(PANELS)


def default_icon(action: dict) -> str:
    """The icon a button gets when config.json doesn't choose one (older files)."""
    kind = action.get("type")
    if kind == "media":
        return {"next": "next", "previous": "prev"}.get(action.get("key"), "pause")
    if kind == "volume":
        return {"up": "vol-up", "down": "vol-down"}.get(action.get("change"), "volume")
    return {"launch": "window", "website": "globe", "hotkey": "bolt",
            "audio_output": "headphones", "page": "star"}.get(kind, "bolt")


class ConfigError(Exception):
    """config.json can't be used at all."""


@dataclass
class Button:
    id: str
    slot: int
    label: str
    action: dict
    claude_allowed: bool   # may Claude press this?
    ask_first: bool        # confirm on the 3DS before Claude's press runs?
    description: str       # tells Claude what the button does
    icon: str = "bolt"     # one of ICONS
    color: str = ""        # a name from COLORS, "#RRGGBB", or "" to follow the theme


@dataclass
class Settings:
    """The settings next to "pages" in config.json (milestones 8 and 10)."""
    location: str = ""      # home town for the weather and local web results, e.g. "Leeds"
    units: str = "metric"   # "metric" (C, km/h) or "imperial" (F, mph)
    web: bool = True        # may Claude search the web and read pages?
    # Sound outputs to switch between, by name, e.g. ["Speakers", "Headphones"].
    outputs: list = field(default_factory=list)


@dataclass
class Page:
    id: str
    name: str
    cols: int
    rows: int
    buttons: dict          # slot number -> Button
    icon: str = "star"     # shown in the 3DS's bottom bar
    color: str = ""        # a name from COLORS, "#RRGGBB", or "" to follow the theme


@dataclass
class Deck:
    pages: list
    keys: dict = field(default_factory=dict)   # "x" -> a Button, or a BUILT_IN name like "type"
    panels: list = field(default_factory=lambda: list(DEFAULT_PANELS))   # top-screen panels, in order
    media_colors: dict = field(default_factory=lambda: dict(MEDIA_BUTTONS))   # Media page button -> colour

    def find(self, page_id, slot) -> Button | None:
        """The button at this page and slot, or None if there isn't one."""
        for page in self.pages:
            if page.id == page_id:
                return page.buttons.get(slot)
        return None

    def find_by_id(self, button_id) -> Button | None:
        """The button with this id, or None. Claude names buttons by id, not by slot."""
        for page in self.pages:
            for button in page.buttons.values():
                if button.id == button_id:
                    return button
        return None

    def find_key(self, key) -> Button | None:
        """The deck button a 3DS key presses, or None (no job, or a built-in one)."""
        job = self.keys.get(key)
        return job if isinstance(job, Button) else None

    def claude_buttons(self) -> list[Button]:
        """The buttons Claude may press: "claude_allowed" and not just a page switch."""
        return [button for page in self.pages
                for button in sorted(page.buttons.values(), key=lambda b: b.slot)
                if button.claude_allowed and button.action["type"] != "page"]

    def for_3ds(self) -> dict:
        """The "deck" message: only what the 3DS needs to draw, never the actions."""
        keys = []
        for key in KEYS:
            job = self.keys.get(key)
            if isinstance(job, Button):
                keys.append({"key": key, "do": "press", "label": job.label})
            elif job:
                keys.append({"key": key, "do": job})
        # Colours go as "#RRGGBB" (or "" for the theme's accent), so the 3DS needs no colour list.
        return {"t": "deck", "keys": keys, "panels": self.panels,
                "media_colors": {key: color_hex(color) for key, color in self.media_colors.items()}, "pages": [
            {"id": p.id, "name": p.name, "cols": p.cols, "rows": p.rows,
             "icon": p.icon, "color": color_hex(p.color),
             "buttons": [{"slot": b.slot, "label": b.label, "kind": b.action["type"],
                          "icon": b.icon, "color": color_hex(b.color)}
                         for b in sorted(p.buttons.values(), key=lambda b: b.slot)]}
            for p in self.pages]}


def parse_button(raw, slots: int, seen_ids: set) -> Button:
    """Check one button. Raises ConfigError with the reason if it is unusable."""
    if not isinstance(raw, dict):
        raise ConfigError("must be an object")
    slot = raw.get("slot")
    if isinstance(slot, bool) or not isinstance(slot, int) or not 0 <= slot < slots:
        raise ConfigError(f"\"slot\" must be a number from 0 to {slots - 1}")
    button_id = raw.get("id")
    if not isinstance(button_id, str) or not ID_RE.match(button_id):
        raise ConfigError("\"id\" must be 1-24 lowercase letters, digits, - or _")
    if button_id in seen_ids:
        raise ConfigError(f"id {button_id!r} is used twice")
    label = raw.get("label")
    if not isinstance(label, str) or not label.strip():
        raise ConfigError("needs a \"label\"")
    try:
        action = check_action(raw.get("action"))
    except ActionError as e:
        raise ConfigError(str(e))
    icon = raw.get("icon", default_icon(action))
    if icon not in ICONS:
        raise ConfigError(f"\"icon\" {icon!r} isn't one of the icons")
    color = raw.get("color") or ""
    if not color_ok(color):
        raise ConfigError(f"\"color\" must be one of {', '.join(COLORS)}, a colour like \"#FF8A3D\", or left out")
    return Button(
        id=button_id,
        slot=slot,
        label=label.strip()[:MAX_LABEL],
        action=action,
        claude_allowed=raw.get("claude_allowed") is True,
        ask_first=raw.get("ask_first", action["type"] in ASK_FIRST_TYPES) is not False,
        description=str(raw.get("description", ""))[:200],
        icon=icon,
        color=color or "",
    )


def parse_deck(data) -> tuple[Deck, list[str]]:
    """Build a Deck from the JSON in config.json.

    Returns the deck plus a list of warnings: a bad button or page is skipped
    (and named in the warnings) instead of stopping the whole relay.
    """
    if not isinstance(data, dict) or not isinstance(data.get("pages"), list):
        raise ConfigError("config.json needs a \"pages\" list")
    warnings, pages, page_ids, button_ids = [], [], set(), set()

    for i, raw in enumerate(data["pages"][:MAX_PAGES]):
        where = f"page {i + 1}"
        if not isinstance(raw, dict):
            warnings.append(f"{where}: must be an object, skipped")
            continue
        page_id = raw.get("id")
        if not isinstance(page_id, str) or not ID_RE.match(page_id) or page_id in page_ids:
            warnings.append(f"{where}: needs a unique lowercase \"id\", skipped")
            continue
        where = f"page {page_id!r}"
        grid = raw.get("grid", "3x2")
        if not isinstance(grid, str) or grid not in GRIDS:
            warnings.append(f"{where}: \"grid\" must be one of {', '.join(GRIDS)}, skipped")
            continue
        buttons = raw.get("buttons", [])
        if not isinstance(buttons, list):
            warnings.append(f"{where}: \"buttons\" must be a list, skipped")
            continue
        cols, rows = GRIDS[grid]
        icon = raw.get("icon", "home" if not pages else "star")
        if icon not in ICONS:
            warnings.append(f"{where}: \"icon\" {icon!r} isn't one of the icons, using star")
            icon = "star"
        color = raw.get("color") or ""
        if not color_ok(color):
            warnings.append(f"{where}: \"color\" {color!r} isn't one of the colours, using the theme's")
            color = ""
        page = Page(page_id, str(raw.get("name", page_id))[:MAX_LABEL], cols, rows, {}, icon, color)

        for j, raw_button in enumerate(buttons):
            # Name the button by its label if it has one: easier to find than "button 4".
            label = raw_button.get("label") if isinstance(raw_button, dict) else None
            has_label = isinstance(label, str) and label.strip()
            what = f"button {label.strip()!r}" if has_label else f"button {j + 1}"
            try:
                button = parse_button(raw_button, cols * rows, button_ids)
            except ConfigError as e:
                warnings.append(f"{where}, {what}: {e}, skipped")
                continue
            if button.slot in page.buttons:
                warnings.append(f"{where}, {what}: slot {button.slot} is taken, skipped")
                continue
            page.buttons[button.slot] = button
            button_ids.add(button.id)
        pages.append(page)
        page_ids.add(page_id)

    if len(data["pages"]) > MAX_PAGES:
        warnings.append(f"only the first {MAX_PAGES} pages are used")
    if not pages:
        raise ConfigError("config.json has no usable pages")

    # A "go to page" button must point at a page that exists.
    for page in pages:
        for slot, button in list(page.buttons.items()):
            if button.action["type"] == "page" and button.action["page"] not in page_ids:
                warnings.append(f"page {page.id!r}, button {button.id!r}: "
                                f"no page called {button.action['page']!r}, skipped")
                del page.buttons[slot]
    deck = Deck(pages)
    deck.keys = parse_keys(data.get("keys", DEFAULT_KEYS), deck, warnings)
    deck.panels = parse_panels(data.get("panels", DEFAULT_PANELS), warnings)
    deck.media_colors = parse_media_colors(data.get("media_colors", {}), warnings)
    return deck, warnings


def parse_media_colors(raw, warnings: list) -> dict:
    """Read "media_colors": {"previous": "blue", "output": "#FF3388", ...}. Missing ones keep their default."""
    colors = dict(MEDIA_BUTTONS)
    if not isinstance(raw, dict):
        warnings.append("\"media_colors\" must be an object like {\"next\": \"blue\"}, ignored")
        return colors
    for key, color in raw.items():
        if key not in MEDIA_BUTTONS:
            warnings.append(f"media_colors: {key!r} isn't a Media page button (use {', '.join(MEDIA_BUTTONS)})")
        elif not color_ok(color) or not color:
            warnings.append(f"media_colors: {key}: {color!r} isn't a colour, using {MEDIA_BUTTONS[key]}")
        else:
            colors[key] = color
    return colors


def parse_panels(raw, warnings: list) -> list:
    """Read "panels": ["status", "media", "claude", "wallpaper"], the top screen's L / R order."""
    if not isinstance(raw, list):
        warnings.append("\"panels\" must be a list like [\"status\", \"claude\"], using all of them")
        return list(DEFAULT_PANELS)
    panels = []
    for name in raw:
        if name not in PANELS:
            warnings.append(f"panels: {name!r} isn't a panel (use {', '.join(PANELS)})")
        elif name not in panels:
            panels.append(name)
    if "claude" not in panels:
        panels.append("claude")   # A and the confirm cards need it
    return panels


def parse_keys(raw, deck: Deck, warnings: list) -> dict:
    """Read "keys": {"x": "button-id", "y": "type", ...}. Bad entries become warnings."""
    if not isinstance(raw, dict):
        warnings.append("\"keys\" must be an object like {\"x\": \"mute\"}, ignored")
        return {}
    keys = {}
    for key, job in raw.items():
        if key not in KEYS:
            warnings.append(f"keys: {key!r} can't be changed (use {', '.join(KEYS)})")
        elif job in ("", None):
            continue   # a key with no job
        elif isinstance(job, str) and job in BUILT_IN:
            keys[key] = job
        elif isinstance(job, str) and deck.find_by_id(job):
            keys[key] = deck.find_by_id(job)
        else:
            warnings.append(f"keys: {key!r} points at {job!r}, which is no button, ignored")
    return keys


def problems(data) -> list[str]:
    """Everything wrong with a whole config, for the config app. Empty means it's fine.

    The relay itself skips bad parts with a warning, so a typo can't stop it. The
    config app is stricter: it won't save a file that has anything to skip.
    """
    try:
        _, warnings = parse_deck(data)
    except ConfigError as e:
        return [str(e)]
    _, more = parse_settings(data)
    # "skipped" is what the relay does; the config app saves nothing instead.
    return [warning.removesuffix(", skipped") for warning in warnings + more]


def parse_settings(data: dict) -> tuple[Settings, list[str]]:
    """Read location, units, web and outputs. A bad value falls back to the default with a warning."""
    settings, warnings = Settings(), []
    location = data.get("location", "")
    if isinstance(location, str):
        settings.location = location.strip()[:80]
    else:
        warnings.append("\"location\" must be text like \"Leeds\", ignored")
    units = data.get("units", "metric")
    if units in ("metric", "imperial"):
        settings.units = units
    else:
        warnings.append("\"units\" must be \"metric\" or \"imperial\", using metric")
    web = data.get("web", True)
    if isinstance(web, bool):
        settings.web = web
    else:
        warnings.append("\"web\" must be true or false, using true")
    outputs = data.get("outputs", [])
    if isinstance(outputs, list) and all(isinstance(name, str) for name in outputs):
        names = [name.strip()[:80] for name in outputs if name.strip()]
        settings.outputs = names[:MAX_OUTPUTS]
        if len(names) > MAX_OUTPUTS:
            warnings.append(f"\"outputs\": only the first {MAX_OUTPUTS} are used")
    else:
        warnings.append("\"outputs\" must be a list of names like [\"Speakers\", \"Headphones\"], ignored")
    return settings, warnings


def default_path() -> Path:
    """%APPDATA%\\Clamshell\\config.json on Windows, next to paired.json."""
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "Clamshell" / "config.json"


class ConfigFile:
    """config.json on disk. Notices when you save a change and loads it again."""

    def __init__(self, path: Path):
        self.path = path
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(STARTER_CONFIG, indent=2), "utf-8")
            log.info("made a starter deck in %s", path)
        self.stamp = None
        self.deck = None
        self.settings = Settings()
        self.reload()
        if self.deck is None:
            raise ConfigError(f"fix {path} and start the relay again")

    def _stamp(self):
        """Changes whenever the file is saved: modified time plus size."""
        try:
            info = self.path.stat()
            return (info.st_mtime_ns, info.st_size)
        except OSError:
            return None

    def reload(self) -> bool:
        """Read the file. Returns True if the deck changed.

        If the file is broken, the old deck stays and the problem is logged.
        """
        self.stamp = self._stamp()
        try:
            data = json.loads(self.path.read_text("utf-8-sig"))  # -sig: Notepad may add a BOM
            deck, warnings = parse_deck(data)
        except (OSError, ValueError, ConfigError) as e:
            log.error("can't use %s: %s", self.path, e)
            return False
        settings, more = parse_settings(data)
        for warning in warnings + more:
            log.warning("config.json: %s", warning)
        self.deck = deck
        self.settings = settings
        log.info("deck loaded: %d pages, %d buttons", len(deck.pages),
                 sum(len(p.buttons) for p in deck.pages))
        return True

    def reload_if_changed(self) -> bool:
        if self._stamp() == self.stamp:
            return False
        return self.reload()

    def read(self) -> tuple[dict, str]:
        """The file as JSON, plus its version (for the config app)."""
        raw = self.path.read_bytes()
        return json.loads(raw.decode("utf-8-sig")), version_of(raw)

    def version(self) -> str:
        try:
            return version_of(self.path.read_bytes())
        except OSError:
            return ""

    def save(self, data: dict) -> str:
        """Write a new config.json, then load it. Returns the new version.

        Check it with problems() first. The old file is kept as config.json.bak,
        and the new one is written to a temporary file and then swapped in, so
        the relay can never read a half-written file.
        """
        text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
        if self.path.exists():
            shutil.copyfile(self.path, self.path.with_suffix(".json.bak"))
        temp = self.path.with_suffix(".json.tmp")
        temp.write_bytes(text.encode("utf-8"))  # bytes: Windows would turn \n into \r\n
        os.replace(temp, self.path)
        self.reload()
        return version_of(text.encode("utf-8"))


def version_of(raw: bytes) -> str:
    """A short fingerprint of the file. Any change to it gives a new one."""
    return hashlib.sha256(raw).hexdigest()[:16]


# Written to config.json the first time the relay runs. Edit the file to make it yours.
STARTER_CONFIG = {
    "version": 1,
    "location": "",
    "units": "metric",
    "web": True,
    "outputs": [],
    "keys": {"y": "type", "x": "play-pause"},
    "panels": ["status", "media", "claude", "wallpaper"],
    "pages": [
        {"id": "main", "name": "Main", "grid": "3x2", "icon": "home", "color": "orange", "buttons": [
            {"slot": 0, "id": "spotify", "label": "Spotify", "icon": "music", "color": "green",
             "action": {"type": "launch", "target": "spotify:"},
             "claude_allowed": True, "description": "Open the Spotify app"},
            {"slot": 1, "id": "discord", "label": "Discord", "icon": "chat", "color": "purple",
             "action": {"type": "launch", "target": "discord:"},
             "claude_allowed": True, "description": "Open the Discord app"},
            {"slot": 2, "id": "discord-mute", "label": "Mute Discord", "icon": "mic-off", "color": "amber",
             "action": {"type": "hotkey", "keys": "ctrl+shift+m"},
             "claude_allowed": True, "ask_first": False,
             "description": "Mute or unmute my microphone in Discord"},
            {"slot": 3, "id": "youtube", "label": "YouTube", "icon": "video", "color": "red",
             "action": {"type": "website", "url": "https://www.youtube.com"},
             "claude_allowed": True, "description": "Open YouTube in the browser"},
            {"slot": 4, "id": "snip", "label": "Screenshot", "icon": "camera", "color": "teal",
             "action": {"type": "hotkey", "keys": "win+shift+s"},
             "description": "Start the Windows screenshot tool"},
            {"slot": 5, "id": "to-media", "label": "Media >", "icon": "music", "color": "green",
             "action": {"type": "page", "page": "media"},
             "description": "Show the media page on the 3DS"},
        ]},
        {"id": "media", "name": "Media", "grid": "3x2", "icon": "music", "color": "green", "buttons": [
            {"slot": 0, "id": "prev", "label": "Previous", "icon": "prev", "color": "green",
             "action": {"type": "media", "key": "previous"},
             "claude_allowed": True, "description": "Previous track"},
            {"slot": 1, "id": "play-pause", "label": "Play / Pause", "icon": "pause", "color": "green",
             "action": {"type": "media", "key": "play_pause"},
             "claude_allowed": True, "description": "Play or pause the music"},
            {"slot": 2, "id": "next", "label": "Next", "icon": "next", "color": "green",
             "action": {"type": "media", "key": "next"},
             "claude_allowed": True, "description": "Next track"},
            {"slot": 3, "id": "vol-down", "label": "Volume -", "icon": "vol-down", "color": "purple",
             "action": {"type": "volume", "change": "down", "step": 6},
             "claude_allowed": True, "description": "Turn the PC volume down"},
            {"slot": 4, "id": "mute", "label": "Mute", "icon": "volume", "color": "purple",
             "action": {"type": "volume", "change": "mute"},
             "claude_allowed": True, "description": "Mute or unmute the PC sound"},
            {"slot": 5, "id": "vol-up", "label": "Volume +", "icon": "vol-up", "color": "purple",
             "action": {"type": "volume", "change": "up", "step": 6},
             "claude_allowed": True, "description": "Turn the PC volume up"},
        ]},
    ],
}
