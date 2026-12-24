"""Starting Clamshell with Windows: one value in the registry's Run key.

Windows runs every command listed there when you sign in. It's under
HKEY_CURRENT_USER, so it only affects this Windows account and needs no
administrator rights. Task Manager's "Startup apps" tab shows the same entry.
"""

import sys

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "Clamshell"


def available() -> bool:
    """Only the built Clamshell.exe can start with Windows, not `py -m clamshell_relay`."""
    return sys.platform == "win32" and getattr(sys, "frozen", False)


def command() -> str:
    """What Windows should run. The quotes keep a path with spaces in one piece."""
    return f'"{sys.executable}" --background'


def is_on() -> bool:
    """True if Windows starts this copy of Clamshell (an old copy elsewhere doesn't count)."""
    import winreg   # only exists on Windows, so it can't go at the top of the file
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, NAME)
    except FileNotFoundError:
        return False
    return value == command()


def turn(on: bool):
    """Add or remove the entry."""
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if on:
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, command())
        else:
            try:
                winreg.DeleteValue(key, NAME)
            except FileNotFoundError:
                pass   # it was off already
