"""The deck: pages of buttons, loaded from config.json on the PC.

The 3DS only ever says "page main, slot 3 was tapped". It never sends an action,
so the relay can only run what is written in this file. That makes config.json
the allowlist: no button in the file, no action on the PC.
"""

import json
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path

from .actions import ActionError, check_action

log = logging.getLogger("config")

GRIDS = {"3x2": (3, 2), "3x3": (3, 3), "4x3": (4, 3)}   # columns x rows
MAX_PAGES = 8
MAX_LABEL = 24
ID_RE = re.compile(r"^[a-z0-9_-]{1,24}$")   # short, lowercase, safe to show and log
ASK_FIRST_TYPES = ("launch", "hotkey")      # the plan: these ask before Claude runs them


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


@dataclass
class Settings:
    """The settings next to "pages" in config.json (milestone 8)."""
    location: str = ""      # home town for the weather and local web results, e.g. "Leeds"
    units: str = "metric"   # "metric" (C, km/h) or "imperial" (F, mph)
    web: bool = True        # may Claude search the web and read pages?


@dataclass
class Page:
    id: str
    name: str
    cols: int
    rows: int
    buttons: dict          # slot number -> Button


@dataclass
class Deck:
    pages: list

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

    def claude_buttons(self) -> list[Button]:
        """The buttons Claude may press: "claude_allowed" and not just a page switch."""
        return [button for page in self.pages
                for button in sorted(page.buttons.values(), key=lambda b: b.slot)
                if button.claude_allowed and button.action["type"] != "page"]

    def for_3ds(self) -> dict:
        """The "deck" message: only what the 3DS needs to draw, never the actions."""
        return {"t": "deck", "pages": [
            {"id": p.id, "name": p.name, "cols": p.cols, "rows": p.rows,
             "buttons": [{"slot": b.slot, "label": b.label, "kind": b.action["type"]}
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
    return Button(
        id=button_id,
        slot=slot,
        label=label.strip()[:MAX_LABEL],
        action=action,
        claude_allowed=raw.get("claude_allowed") is True,
        ask_first=raw.get("ask_first", action["type"] in ASK_FIRST_TYPES) is not False,
        description=str(raw.get("description", ""))[:200],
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
        page = Page(page_id, str(raw.get("name", page_id))[:MAX_LABEL], cols, rows, {})

        for j, raw_button in enumerate(buttons):
            try:
                button = parse_button(raw_button, cols * rows, button_ids)
            except ConfigError as e:
                warnings.append(f"{where}, button {j + 1}: {e}, skipped")
                continue
            if button.slot in page.buttons:
                warnings.append(f"{where}, button {j + 1}: slot {button.slot} is taken, skipped")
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
    return Deck(pages), warnings


def parse_settings(data: dict) -> tuple[Settings, list[str]]:
    """Read location, units and web. A bad value falls back to the default with a warning."""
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


# Written to config.json the first time the relay runs. Edit the file to make it yours.
STARTER_CONFIG = {
    "version": 1,
    "location": "",
    "units": "metric",
    "web": True,
    "pages": [
        {"id": "main", "name": "Main", "grid": "3x2", "buttons": [
            {"slot": 0, "id": "spotify", "label": "Spotify",
             "action": {"type": "launch", "target": "spotify:"},
             "claude_allowed": True, "description": "Open the Spotify app"},
            {"slot": 1, "id": "discord", "label": "Discord",
             "action": {"type": "launch", "target": "discord:"},
             "claude_allowed": True, "description": "Open the Discord app"},
            {"slot": 2, "id": "discord-mute", "label": "Mute Discord",
             "action": {"type": "hotkey", "keys": "ctrl+shift+m"},
             "claude_allowed": True, "ask_first": False,
             "description": "Mute or unmute my microphone in Discord"},
            {"slot": 3, "id": "youtube", "label": "YouTube",
             "action": {"type": "website", "url": "https://www.youtube.com"},
             "claude_allowed": True, "description": "Open YouTube in the browser"},
            {"slot": 4, "id": "snip", "label": "Screenshot",
             "action": {"type": "hotkey", "keys": "win+shift+s"},
             "description": "Start the Windows screenshot tool"},
            {"slot": 5, "id": "to-media", "label": "Media >",
             "action": {"type": "page", "page": "media"},
             "description": "Show the media page on the 3DS"},
        ]},
        {"id": "media", "name": "Media", "grid": "3x2", "buttons": [
            {"slot": 0, "id": "prev", "label": "Previous",
             "action": {"type": "media", "key": "previous"},
             "claude_allowed": True, "description": "Previous track"},
            {"slot": 1, "id": "play-pause", "label": "Play / Pause",
             "action": {"type": "media", "key": "play_pause"},
             "claude_allowed": True, "description": "Play or pause the music"},
            {"slot": 2, "id": "next", "label": "Next",
             "action": {"type": "media", "key": "next"},
             "claude_allowed": True, "description": "Next track"},
            {"slot": 3, "id": "vol-down", "label": "Volume -",
             "action": {"type": "volume", "change": "down", "step": 6},
             "claude_allowed": True, "description": "Turn the PC volume down"},
            {"slot": 4, "id": "mute", "label": "Mute",
             "action": {"type": "volume", "change": "mute"},
             "claude_allowed": True, "description": "Mute or unmute the PC sound"},
            {"slot": 5, "id": "vol-up", "label": "Volume +",
             "action": {"type": "volume", "change": "up", "step": 6},
             "claude_allowed": True, "description": "Turn the PC volume up"},
        ]},
    ],
}
