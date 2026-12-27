"""Unit tests for startup.py, with a pretend registry (winreg only exists on Windows)."""

import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from clamshell_relay import VERSION, startup


class FakeRegistry:
    """Just enough of the winreg module: one key, whose values sit in a dict."""

    HKEY_CURRENT_USER = "HKCU"
    REG_SZ = 1

    def __init__(self):
        self.values = {}

    def OpenKey(self, root, path):
        assert (root, path) == ("HKCU", startup.RUN_KEY)
        return self

    CreateKey = OpenKey

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def QueryValueEx(self, key, name):
        if name not in self.values:
            raise FileNotFoundError(name)
        return self.values[name], self.REG_SZ

    def SetValueEx(self, key, name, _, kind, value):
        self.values[name] = value

    def DeleteValue(self, key, name):
        if name not in self.values:
            raise FileNotFoundError(name)
        del self.values[name]


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.registry = FakeRegistry()
        for patch in (mock.patch.dict(sys.modules, winreg=self.registry),
                      mock.patch.object(sys, "executable", r"C:\My Apps\Clamshell.exe")):
            patch.start()
            self.addCleanup(patch.stop)

    def test_turning_it_on_and_off(self):
        self.assertFalse(startup.is_on())
        startup.turn(True)
        self.assertEqual(self.registry.values,
                         {"Clamshell": r'"C:\My Apps\Clamshell.exe" --background'})
        self.assertTrue(startup.is_on())
        startup.turn(False)
        self.assertEqual(self.registry.values, {})
        startup.turn(False)   # already off: nothing to do, no error

    def test_a_copy_that_moved_counts_as_off(self):
        self.registry.values["Clamshell"] = r'"C:\Old\Clamshell.exe" --background'
        self.assertFalse(startup.is_on())

    def test_only_the_built_app_on_windows_can(self):
        for platform, frozen, expected in (("win32", True, True), ("win32", False, False),
                                           ("linux", True, False)):
            with mock.patch.object(startup, "sys", SimpleNamespace(platform=platform, frozen=frozen)):
                self.assertEqual(startup.available(), expected)


class ReleaseTests(unittest.TestCase):
    def test_both_halves_have_the_same_version(self):
        makefile = Path(__file__).resolve().parents[2] / "3ds" / "Makefile"
        if not makefile.exists():
            self.skipTest("no 3ds folder next to the relay")
        found = re.search(r"^VERSION\s*:=\s*(\S+)", makefile.read_text("utf-8"), re.MULTILINE)
        self.assertEqual(found.group(1), VERSION)


if __name__ == "__main__":
    unittest.main()
