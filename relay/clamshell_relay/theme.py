"""Themes and the wallpaper: how the 3DS (and the config app) look.

theme.json sits next to config.json in %APPDATA%\\Clamshell. It says which theme
is on (a ready-made one, your own colours, one you saved, or colours taken from
the wallpaper), the style of the deck's tiles and of the Status panel, and how
the wallpaper is shown. The picture itself is wallpaper.png in the same folder,
already cut to the top screen's 400 x 240 pixels.

The 3DS never decides a colour itself: the relay sends a "theme" message with
every colour as "#RRGGBB", and the wallpaper's pixels after a "wallpaper" line.
"""

import colorsys
import hashlib
import io
import json
import logging
import os
import re
import shutil
from pathlib import Path

log = logging.getLogger("theme")

# The colours every theme has. "surface" is cards and tiles, "line" outlines and
# dividers, "bar" the 3DS's bottom bar of page icons.
COLOR_KEYS = ("bg", "surface", "line", "text", "muted", "accent", "bar")
# Colours a theme may also give; without one they copy another colour. "bottom" is the
# bottom screen's background, "bar_text" the icons and words in its bar.
EXTRA_COLORS = {"bottom": "bg", "bar_text": "muted"}
HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")

PRESETS = {
    "dark": {"name": "Clamshell Dark", "bg": "#12151C", "surface": "#1B1F29", "line": "#2A2F3B",
             "text": "#E8EAF0", "muted": "#9AA3B5", "accent": "#FF8A3D", "bar": "#0C0E13"},
    "midnight": {"name": "Midnight", "bg": "#0D1320", "surface": "#16203A", "line": "#24304D",
                 "text": "#E6ECF8", "muted": "#93A3C4", "accent": "#4C9AFF", "bar": "#090E18"},
    "moss": {"name": "Moss", "bg": "#101611", "surface": "#18211A", "line": "#26332A",
             "text": "#E6EFE6", "muted": "#9DB09F", "accent": "#5BD17A", "bar": "#0A0F0B"},
    # Liquid Glass: meant for finish "glass" (it always gets it): see-through cards
    # with a light edge over a deep blue that glows sky blue and violet.
    "glass": {"name": "Liquid Glass", "bg": "#0E1A3A", "surface": "#3A4E86", "line": "#5A6EA8",
              "text": "#F4F7FF", "muted": "#C3CDEB", "accent": "#7DD3FC", "bar": "#6D5BD0"},
    "paper": {"name": "Paper", "bg": "#F4F1EA", "surface": "#FFFFFF", "line": "#DDD6C8",
              "text": "#1D1F24", "muted": "#5E6470", "accent": "#C9531A", "bar": "#E4DFD4"},
}
WALLPAPER_THEME = "wallpaper"   # the theme made from the wallpaper's own colours
CUSTOM_THEME = "custom"         # the colours in "custom"
GOOD, BAD = "#4ADE80", "#F87171"
SHINE = "#FFFFFF"               # the light edge on Liquid Glass cards

TILES = ("badge", "tinted", "solid", "outline")        # how a deck button looks
TILE_NAMES = {"badge": "Badge", "tinted": "Tinted", "solid": "Solid", "outline": "Outline"}
STATUS_STYLES = ("cards", "rings", "minimal")         # how the Status panel looks
FINISHES = ("flat", "glass")                          # how cards are drawn: plain, or Liquid Glass
STATUS_NAMES = {"cards": "Cards", "rings": "Rings", "minimal": "Minimal"}
# The Status panel's rings: "track" is the empty part, "fill" the part that fills up,
# "centre" the disc inside. "" means the theme's line colour, each reading's own colour
# and the theme's card colour. The alphas are percent; a centre at 0 is left clear.
RING_DEFAULTS = {"track": "", "track_alpha": 100, "fill": "", "centre": "", "centre_alpha": 0, "glass": False}
GLASS_STEPS = (40, 65, 85, 100)   # how solid cards are over the wallpaper, in percent
MAX_DARKEN = 60                   # percent of black laid over the wallpaper
MAX_SAVED = 8                     # your own named themes
MAX_NAME = 24
SAVED_ID_RE = re.compile(r"^my-[a-z0-9-]{1,24}$")

WALL_W, WALL_H = 400, 240         # the top screen; the bottom one shows the middle 320
MAX_PICTURE = 15 * 1024 * 1024    # biggest picture file the config app may send

DEFAULTS = {
    "theme": "dark",
    "tiles": "badge",
    "finish": "flat",
    "rings": dict(RING_DEFAULTS),
    "status": "cards",
    "glass": 65,
    "darken": 20,
    "wallpaper_bottom": False,
    "custom": {**{key: value for key, value in PRESETS["dark"].items() if key != "name"},
               "bottom": PRESETS["dark"]["bg"], "bar_text": PRESETS["dark"]["muted"]},
    "saved": [],
}


class ThemeError(Exception):
    """A picture that can't be used as the wallpaper."""


def default_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "Clamshell" / "theme.json"


# ---- Colour sums ----

def to_rgb(color: str) -> tuple:
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def to_hex(rgb) -> str:
    return "#" + "".join(f"{max(0, min(255, round(c))):02X}" for c in rgb)


def luminance(color: str) -> float:
    """How bright a colour looks, 0 (black) to 1 (white), as WCAG measures it."""
    def channel(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (channel(c) for c in to_rgb(color))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    """WCAG contrast ratio, 1 to 21. Text wants 4.5 or more."""
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def on_color(color: str) -> str:
    """Black-ish or white text, whichever reads better on this colour."""
    dark = "#14161B"
    return dark if contrast(color, dark) >= contrast(color, "#FFFFFF") else "#FFFFFF"


def hls_hex(h: float, l: float, s: float) -> str:
    return to_hex(c * 255 for c in colorsys.hls_to_rgb(h, l, s))


def palette_of(picture) -> list:
    """The main colours of a picture, most common first (up to 6, as "#RRGGBB")."""
    small = picture.convert("RGB").resize((80, 48))
    quantized = small.quantize(colors=6)
    counts = sorted(quantized.getcolors(), reverse=True)   # [(count, index), ...]
    flat = quantized.getpalette()
    return [to_hex(flat[i * 3:i * 3 + 3]) for _, i in counts]


def colors_from_palette(palette: list) -> dict:
    """A dark theme built from a wallpaper's colours: its main hue for the
    background, and its brightest, most colourful shade for the accent."""
    if not palette:
        return {key: value for key, value in PRESETS["dark"].items() if key != "name"}
    h, _, s = colorsys.rgb_to_hls(*(c / 255 for c in to_rgb(palette[0])))
    s = min(s, 0.35)

    def vivid(color):
        _, l, sat = colorsys.rgb_to_hls(*(c / 255 for c in to_rgb(color)))
        return sat * (1 - abs(l - 0.6))   # colourful, and neither too dark nor too pale
    best = max(palette, key=vivid)
    ah, al, asat = colorsys.rgb_to_hls(*(c / 255 for c in to_rgb(best)))
    accent = hls_hex(ah, min(max(al, 0.55), 0.7), max(asat, 0.6)) if asat > 0.15 else PRESETS["dark"]["accent"]
    return {"bg": hls_hex(h, 0.08, s), "surface": hls_hex(h, 0.13, s), "line": hls_hex(h, 0.21, s),
            "text": hls_hex(h, 0.93, 0.15), "muted": hls_hex(h, 0.68, 0.12),
            "accent": accent, "bar": hls_hex(h, 0.05, s)}


# ---- Checking theme.json ----

def check_colors(raw, where: str, found: list) -> dict:
    """The colours of a custom or saved theme. Bad or missing ones are listed in found;
    a missing extra colour (EXTRA_COLORS) copies the one it goes with."""
    if not isinstance(raw, dict):
        found.append(f"{where}: must be an object of colours")
        return {}
    colors = {}
    for key in COLOR_KEYS + tuple(EXTRA_COLORS):
        value = raw.get(key)
        if isinstance(value, str) and HEX_RE.match(value):
            colors[key] = value.upper()
        elif key in COLOR_KEYS or value is not None:
            found.append(f"{where}: \"{key}\" must be a colour like \"#12151C\"")
    return with_extras(colors)


def with_extras(colors: dict) -> dict:
    """Fill in the extra colours a theme didn't give (the bottom screen copies bg, and so on)."""
    for key, like in EXTRA_COLORS.items():
        if key not in colors and like in colors:
            colors[key] = colors[like]
    return colors


def check_rings(raw, found: list) -> dict:
    """The "rings" settings; a bad one is listed and keeps its default."""
    rings = dict(RING_DEFAULTS)
    if not isinstance(raw, dict):
        found.append("\"rings\" must be an object")
        return rings
    for key in ("track", "fill", "centre"):
        value = raw.get(key, "")
        if value == "" or (isinstance(value, str) and HEX_RE.match(value)):
            rings[key] = value.upper()
        else:
            found.append(f"rings: \"{key}\" must be a colour like \"#12151C\", or \"\" for the theme's")
    for key in ("track_alpha", "centre_alpha"):
        value = raw.get(key, RING_DEFAULTS[key])
        if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 100:
            rings[key] = value
        else:
            found.append(f"rings: \"{key}\" must be a number from 0 to 100")
    glass = raw.get("glass", False)   # liquid glass rings: see-through with light edges
    if isinstance(glass, bool):
        rings["glass"] = glass
    else:
        found.append("rings: \"glass\" must be true or false")
    return rings


def check_theme(data) -> tuple[dict, list]:
    """Read a whole theme.json. Returns (the settings, a list of problems).

    Every problem leaves the default in place, so a typo can't stop the relay;
    the config app refuses to save while there are any.
    """
    found = []
    if not isinstance(data, dict):
        return json.loads(json.dumps(DEFAULTS)), ["theme.json must be an object"]
    theme = json.loads(json.dumps(DEFAULTS))   # a deep copy
    for key, choices in (("tiles", TILES), ("status", STATUS_STYLES), ("finish", FINISHES)):
        value = data.get(key, DEFAULTS[key])
        if value in choices:
            theme[key] = value
        else:
            found.append(f"\"{key}\" must be one of {', '.join(choices)}")
    glass = data.get("glass", DEFAULTS["glass"])
    if glass in GLASS_STEPS and not isinstance(glass, bool):
        theme["glass"] = glass
    else:
        found.append(f"\"glass\" must be one of {', '.join(map(str, GLASS_STEPS))}")
    darken = data.get("darken", DEFAULTS["darken"])
    if isinstance(darken, int) and not isinstance(darken, bool) and 0 <= darken <= MAX_DARKEN:
        theme["darken"] = darken
    else:
        found.append(f"\"darken\" must be a number from 0 to {MAX_DARKEN}")
    bottom = data.get("wallpaper_bottom", False)
    if isinstance(bottom, bool):
        theme["wallpaper_bottom"] = bottom
    else:
        found.append("\"wallpaper_bottom\" must be true or false")
    if "custom" in data:
        custom = check_colors(data["custom"], "custom", found)
        if all(key in custom for key in COLOR_KEYS):
            theme["custom"] = custom
    if "rings" in data:
        theme["rings"] = check_rings(data["rings"], found)

    saved, ids = [], set()
    raw_saved = data.get("saved", [])
    if not isinstance(raw_saved, list):
        found.append("\"saved\" must be a list")
        raw_saved = []
    for i, raw in enumerate(raw_saved[:MAX_SAVED]):
        where = f"saved theme {i + 1}"
        if not isinstance(raw, dict):
            found.append(f"{where}: must be an object")
            continue
        theme_id, name = raw.get("id"), raw.get("name")
        if not isinstance(theme_id, str) or not SAVED_ID_RE.match(theme_id) or theme_id in ids:
            found.append(f"{where}: needs a unique id like \"my-sunset\"")
            continue
        if not isinstance(name, str) or not name.strip():
            found.append(f"{where}: needs a name")
            continue
        colors = check_colors(raw.get("colors"), where, found)
        if all(key in colors for key in COLOR_KEYS):
            saved.append({"id": theme_id, "name": name.strip()[:MAX_NAME], "colors": colors})
            ids.add(theme_id)
    if len(raw_saved) > MAX_SAVED:
        found.append(f"only {MAX_SAVED} saved themes fit")
    theme["saved"] = saved

    chosen = data.get("theme", DEFAULTS["theme"])
    if chosen in PRESETS or chosen in (WALLPAPER_THEME, CUSTOM_THEME) or chosen in ids:
        theme["theme"] = chosen
    else:
        found.append(f"\"theme\" {chosen!r} is no theme here, using Clamshell Dark")
    return theme, found


def problems(data) -> list:
    return check_theme(data)[1]


# ---- The file and the picture ----

class ThemeFile:
    """theme.json and wallpaper.png on disk. Notices changes, like ConfigFile."""

    def __init__(self, path: Path):
        self.path = path
        self.wall_path = path.with_name("wallpaper.png")
        self.data = json.loads(json.dumps(DEFAULTS))
        self.stamp = None
        self.wall_stamp = None
        self.wall_pixels = b""   # the wallpaper as 400 x 240 RGB565 pixels, b"" for none
        self.wall_id = ""        # a short fingerprint of those pixels
        self.palette = []        # the wallpaper's main colours
        self.reload()

    def _stamps(self):
        def stamp(path):
            try:
                info = path.stat()
                return (info.st_mtime_ns, info.st_size)
            except OSError:
                return None
        return stamp(self.path), stamp(self.wall_path)

    def reload(self) -> bool:
        """Read theme.json and wallpaper.png again. Returns True if anything changed."""
        self.stamp, wall_stamp = self._stamps()
        before = (json.dumps(self.data, sort_keys=True), self.wall_id)
        if self.stamp is None:
            self.data = json.loads(json.dumps(DEFAULTS))   # no file yet: the defaults
        else:
            try:
                raw = json.loads(self.path.read_text("utf-8-sig"))
            except (OSError, ValueError) as e:
                log.error("can't use %s: %s", self.path, e)
                raw = None
            if raw is not None:
                self.data, found = check_theme(raw)
                for problem in found:
                    log.warning("theme.json: %s", problem)
        if wall_stamp != self.wall_stamp:
            self.wall_stamp = wall_stamp
            self.load_wallpaper()
        return before != (json.dumps(self.data, sort_keys=True), self.wall_id)

    def reload_if_changed(self) -> bool:
        if self._stamps() == (self.stamp, self.wall_stamp):
            return False
        return self.reload()

    def load_wallpaper(self):
        self.wall_pixels, self.wall_id, self.palette = b"", "", []
        if not self.wall_path.exists():
            return
        try:
            from PIL import Image
            with Image.open(self.wall_path) as picture:
                picture = picture.convert("RGB")
                if picture.size != (WALL_W, WALL_H):
                    picture = picture.resize((WALL_W, WALL_H))
                self.wall_pixels = rgb565(picture)
                self.palette = palette_of(picture)
        except Exception as e:   # Pillow missing, or a broken file
            log.error("can't use %s: %s", self.wall_path, e)
            return
        self.wall_id = hashlib.sha256(self.wall_pixels).hexdigest()[:12]

    def read(self) -> tuple[dict, str]:
        """theme.json as the relay understands it, plus its version (for the config app)."""
        return self.data, self.version()

    def version(self) -> str:
        try:
            raw = self.path.read_bytes()
        except OSError:
            raw = b""
        return hashlib.sha256(raw).hexdigest()[:16]

    def save(self, data: dict) -> str:
        """Write a checked theme.json (see problems()) and load it. Returns the new version."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
        temp = self.path.with_suffix(".json.tmp")
        temp.write_bytes(text.encode("utf-8"))  # bytes: Windows would turn \n into \r\n
        os.replace(temp, self.path)
        self.reload()
        return self.version()

    def set_wallpaper(self, raw: bytes):
        """Use a picture file (JPEG, PNG, ...) as the wallpaper. Raises ThemeError if it can't."""
        try:
            from PIL import Image, ImageOps
        except ImportError:
            raise ThemeError("Pillow isn't installed: run py -m pip install -r requirements.txt")
        try:
            with Image.open(io.BytesIO(raw)) as picture:
                picture = ImageOps.exif_transpose(picture)   # phone photos come sideways otherwise
                # fit() crops the middle to 5:3 first, so nothing is squashed.
                fitted = ImageOps.fit(picture.convert("RGB"), (WALL_W, WALL_H))
        except Exception:
            raise ThemeError("that file isn't a picture Pillow can read")
        self.wall_path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.wall_path.with_suffix(".png.tmp")
        fitted.save(temp, "PNG")
        os.replace(temp, self.wall_path)
        self.reload()

    def remove_wallpaper(self):
        if self.wall_path.exists():
            shutil.move(self.wall_path, self.wall_path.with_suffix(".png.bak"))
        self.reload()

    # ---- What the theme is now ----

    def choices(self) -> list:
        """Every theme you can pick, in the order the 3DS's Theme button goes through them."""
        found = [(key, preset["name"]) for key, preset in PRESETS.items()]
        if self.wall_id:
            found.append((WALLPAPER_THEME, "Match wallpaper"))
        found.append((CUSTOM_THEME, "Custom"))
        found += [(saved["id"], saved["name"]) for saved in self.data["saved"]]
        return found

    def colors(self) -> tuple[str, dict]:
        """The name and colours of the theme that is on now, extras included."""
        name, colors = self._colors()
        return name, with_extras(colors)

    def _colors(self) -> tuple[str, dict]:
        chosen = self.data["theme"]
        if chosen in PRESETS:
            preset = dict(PRESETS[chosen])
            return preset.pop("name"), preset
        if chosen == WALLPAPER_THEME and self.palette:
            return "Match wallpaper", colors_from_palette(self.palette)
        if chosen == CUSTOM_THEME:
            return "Custom", dict(self.data["custom"])
        for saved in self.data["saved"]:
            if saved["id"] == chosen:
                return saved["name"], dict(saved["colors"])
        preset = dict(PRESETS["dark"])
        return preset.pop("name"), preset

    def for_3ds(self) -> dict:
        """The "theme" message: every colour the 3DS draws with, and how to draw."""
        name, colors = self.colors()
        colors.update(on_accent=on_color(colors["accent"]), good=GOOD, bad=BAD, shine=SHINE)
        return {"t": "theme", "name": name, "colors": colors,
                "tiles": self.data["tiles"], "status": self.data["status"], "finish": self.finish(),
                "glass": self.data["glass"], "darken": self.data["darken"],
                "wallpaper": self.wall_id, "wallpaper_bottom": self.data["wallpaper_bottom"],
                "rings": self.rings(colors)}

    def rings(self, colors: dict) -> dict:
        """The rings' colours as the 3DS draws them: "" filled in from the theme."""
        rings = self.data["rings"]
        return {"track": rings["track"] or colors["line"], "track_alpha": rings["track_alpha"],
                "fill": rings["fill"], "centre": rings["centre"] or colors["surface"],
                "centre_alpha": rings["centre_alpha"], "glass": rings["glass"]}

    def finish(self) -> str:
        """"glass" for the Liquid Glass theme, or when "finish" asks for it; else "flat"."""
        return "glass" if self.data["theme"] == "glass" else self.data["finish"]

    def step(self, what: str) -> str:
        """The 3DS's Settings page: move theme, tiles or status on to the next choice
        and save. Returns the new choice's name, for the 3DS to show."""
        data = json.loads(json.dumps(self.data))
        if what == "theme":
            ids = [key for key, _ in self.choices()]
            now = ids.index(data["theme"]) if data["theme"] in ids else -1
            data["theme"] = ids[(now + 1) % len(ids)]
        elif what == "tiles":
            data["tiles"] = TILES[(TILES.index(data["tiles"]) + 1) % len(TILES)]
        elif what == "status":
            data["status"] = STATUS_STYLES[(STATUS_STYLES.index(data["status"]) + 1) % len(STATUS_STYLES)]
        else:
            raise ValueError(f"no setting called {what!r}")
        self.save(data)
        return self.colors()[0] if what == "theme" else (
            TILE_NAMES[data["tiles"]] if what == "tiles" else STATUS_NAMES[data["status"]])


def rgb565(picture) -> bytes:
    """Pixels as RGB565, 2 bytes each, low byte first, rows top to bottom (like media.art_rgb565)."""
    import numpy as np
    pixels = np.asarray(picture.convert("RGB"), dtype=np.uint16)
    red, green, blue = pixels[..., 0], pixels[..., 1], pixels[..., 2]
    packed = ((red >> 3) << 11) | ((green >> 2) << 5) | (blue >> 3)
    return packed.astype("<u2").tobytes()
