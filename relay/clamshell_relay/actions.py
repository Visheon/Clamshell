"""What each kind of deck button does on Windows.

check_action() looks at an action from config.json and says if it is valid.
Actions.run() carries one out. The three Windows calls it needs (open a file or
app, open a web page, press keys) are passed in, so the tests can swap them for
fakes and nothing on the PC really happens.
"""

import ctypes
import os
import sys
import webbrowser

TYPES = ("launch", "website", "hotkey", "media", "volume", "audio_output", "page")

# Windows "virtual key" codes for the keys a hotkey may use.
NAMED_KEYS = {
    "ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B,
    "enter": 0x0D, "esc": 0x1B, "tab": 0x09, "space": 0x20, "backspace": 0x08,
    "delete": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pagedown": 0x22, "printscreen": 0x2C,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
}
MEDIA_KEYS = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "stop": 0xB2}
VOLUME_KEYS = {"up": 0xAF, "down": 0xAE, "mute": 0xAD}
# Keys Windows wants marked "extended" (they sit outside the classic keyboard block).
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2C, 0x2D, 0x2E, 0x5B,
            0xAD, 0xAE, 0xAF, 0xB0, 0xB1, 0xB2, 0xB3}
VOLUME_PER_PRESS = 2   # each volume key press moves Windows' volume by 2%


class ActionError(Exception):
    """A bad action in config.json, or one that failed. Short enough for the 3DS."""


def key_code(name: str) -> int:
    """The virtual key code for one key name: "ctrl", "m", "5", "f4" and so on."""
    if name in NAMED_KEYS:
        return NAMED_KEYS[name]
    if len(name) == 1 and (name.isascii() and name.isalnum()):
        return ord(name.upper())  # A-Z and 0-9 use their own ASCII codes
    if name.startswith("f") and name[1:].isdigit() and 1 <= int(name[1:]) <= 24:
        return 0x70 + int(name[1:]) - 1  # F1 is 0x70, F2 0x71, ...
    raise ActionError(f"unknown key {name!r}")


def parse_hotkey(text: str) -> list[int]:
    """Turn "ctrl+shift+m" into a list of key codes, in the order they go down."""
    names = [part.strip().lower() for part in text.split("+")]
    if not 1 <= len(names) <= 4 or "" in names:
        raise ActionError("a hotkey is 1 to 4 keys joined with +, like ctrl+shift+m")
    codes = [key_code(name) for name in names]
    if len(set(codes)) != len(codes):
        raise ActionError("a hotkey can't use the same key twice")
    return codes


def check_action(action) -> dict:
    """Check one action from config.json and return a clean copy of it.

    Raises ActionError with a reason if something is missing or wrong.
    """
    if not isinstance(action, dict):
        raise ActionError("action must be an object like {\"type\": \"launch\", ...}")
    kind = action.get("type")
    if kind not in TYPES:
        raise ActionError(f"type must be one of {', '.join(TYPES)}")

    def text(field):
        value = action.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ActionError(f"{kind} needs \"{field}\"")
        return value.strip()

    if kind == "launch":
        args = action.get("args", "")
        if not isinstance(args, str):
            raise ActionError("launch \"args\" must be text")
        return {"type": kind, "target": text("target"), "args": args}
    if kind == "website":
        url = text("url")
        if not url.lower().startswith(("http://", "https://")):
            raise ActionError("website \"url\" must start with http:// or https://")
        return {"type": kind, "url": url}
    if kind == "hotkey":
        keys = text("keys")
        parse_hotkey(keys)  # only to check it; run() parses again
        return {"type": kind, "keys": keys.lower()}
    if kind == "media":
        if action.get("key") not in MEDIA_KEYS:
            raise ActionError(f"media \"key\" must be one of {', '.join(MEDIA_KEYS)}")
        return {"type": kind, "key": action["key"]}
    if kind == "volume":
        if action.get("change") not in VOLUME_KEYS:
            raise ActionError("volume \"change\" must be up, down or mute")
        step = action.get("step", 6)
        if isinstance(step, bool) or not isinstance(step, int) or not 2 <= step <= 20:
            raise ActionError("volume \"step\" must be a whole number from 2 to 20")
        return {"type": kind, "change": action["change"], "step": step}
    if kind == "audio_output":
        # Which outputs to switch between is a setting ("outputs" in config.json),
        # shared by every such button and the 3DS Media page.
        return {"type": kind}
    # kind == "page": the config loader checks that the page exists.
    return {"type": kind, "page": text("page")}


# ---- Windows calls ----

class KEYBDINPUT(ctypes.Structure):
    # Fixed-size types (not ctypes.wintypes) so the layout matches Windows on any OS.
    _fields_ = [("wVk", ctypes.c_uint16), ("wScan", ctypes.c_uint16),
                ("dwFlags", ctypes.c_uint32), ("time", ctypes.c_uint32),
                ("dwExtraInfo", ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):
    # Never used, but it is the biggest member of the union, so it sets INPUT's size.
    _fields_ = [("dx", ctypes.c_int32), ("dy", ctypes.c_int32),
                ("mouseData", ctypes.c_uint32), ("dwFlags", ctypes.c_uint32),
                ("time", ctypes.c_uint32), ("dwExtraInfo", ctypes.c_size_t)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint32), ("u", _INPUTUNION)]


INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002


def windows_send_keys(codes: list[int]):
    """Press the keys in order, then let go in reverse order, through SendInput."""
    if sys.platform != "win32":
        raise ActionError("key presses only work on Windows")
    events = [(code, 0) for code in codes] + [(code, KEYEVENTF_KEYUP) for code in reversed(codes)]
    inputs = (INPUT * len(events))()
    for item, (code, flags) in zip(inputs, events):
        item.type = INPUT_KEYBOARD
        item.u.ki.wVk = code
        item.u.ki.dwFlags = flags | (KEYEVENTF_EXTENDEDKEY if code in EXTENDED else 0)
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.SendInput.argtypes = (ctypes.c_uint, ctypes.POINTER(INPUT), ctypes.c_int)
    sent = user32.SendInput(len(inputs), inputs, ctypes.sizeof(INPUT))
    if sent != len(inputs):
        raise ActionError("Windows blocked the key press")


def windows_start(target: str, args: str):
    """Open an app, file, shortcut or link the same way double-clicking it would."""
    if sys.platform != "win32":
        raise ActionError("launching apps only works on Windows")
    target = os.path.expandvars(target)  # so %LOCALAPPDATA%\... works
    try:
        if args:
            os.startfile(target, arguments=args)
        else:
            os.startfile(target)
    except OSError:
        raise ActionError("Windows could not open it. Check the path in config.json.")


def open_url(url: str):
    if not webbrowser.open(url):
        raise ActionError("no web browser found")


class Actions:
    def __init__(self, start=windows_start, open_web=open_url, send_keys=windows_send_keys):
        self.start = start
        self.open_web = open_web
        self.send_keys = send_keys

    def run(self, action: dict) -> str:
        """Carry out one checked action. Returns what happened, e.g. "opened".

        Blocking: the server calls it in a worker thread.
        """
        kind = action["type"]
        if kind == "launch":
            self.start(action["target"], action["args"])
            return "opened"
        if kind == "website":
            self.open_web(action["url"])
            return "opened in your browser"
        if kind == "hotkey":
            self.send_keys(parse_hotkey(action["keys"]))
            return "pressed " + action["keys"]
        if kind == "media":
            self.send_keys([MEDIA_KEYS[action["key"]]])
            return "sent " + action["key"].replace("_", "/")
        if kind == "volume":
            if action["change"] == "mute":
                self.send_keys([VOLUME_KEYS["mute"]])
                return "mute on/off"
            presses = max(1, round(action["step"] / VOLUME_PER_PRESS))
            for _ in range(presses):
                self.send_keys([VOLUME_KEYS[action["change"]]])
            return f"volume {action['change']} {presses * VOLUME_PER_PRESS}%"
        raise ActionError(f"can't run a {kind} action here")