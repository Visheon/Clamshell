"""Unit tests for actions.py. Fake Windows calls record what would have happened."""

import ctypes
import unittest

from clamshell_relay.actions import (INPUT, ActionError, Actions, check_action,
                                     parse_hotkey)


class FakeWindows:
    def __init__(self):
        self.calls = []

    def start(self, target, args):
        self.calls.append(("start", target, args))

    def open_web(self, url):
        self.calls.append(("web", url))

    def send_keys(self, codes):
        self.calls.append(("keys", codes))


class HotkeyTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_hotkey("Ctrl+Shift+M"), [0x11, 0x10, ord("M")])
        self.assertEqual(parse_hotkey("alt+f4"), [0x12, 0x73])
        self.assertEqual(parse_hotkey("win + 5"), [0x5B, ord("5")])

    def test_bad_hotkeys(self):
        for bad in ["", "ctrl+", "ctrl+banana", "a+a", "ctrl+shift+alt+win+m", "f25"]:
            with self.subTest(bad=bad), self.assertRaises(ActionError):
                parse_hotkey(bad)


class CheckTests(unittest.TestCase):
    def test_good_actions(self):
        self.assertEqual(check_action({"type": "launch", "target": " spotify: "}),
                         {"type": "launch", "target": "spotify:", "args": ""})
        self.assertEqual(check_action({"type": "volume", "change": "up"})["step"], 6)
        self.assertEqual(check_action({"type": "hotkey", "keys": "CTRL+M"})["keys"], "ctrl+m")
        # The outputs come from the settings, so anything else in the action is dropped.
        self.assertEqual(check_action({"type": "audio_output", "x": 1}), {"type": "audio_output"})

    def test_bad_actions(self):
        bad = [
            None, "launch", {"type": "shell", "command": "del *"},
            {"type": "launch"}, {"type": "launch", "target": "x", "args": 5},
            {"type": "website", "url": "file:///C:/Windows"},
            {"type": "website", "url": "javascript:alert(1)"},
            {"type": "hotkey", "keys": "ctrl+nope"},
            {"type": "media", "key": "rewind"},
            {"type": "volume", "change": "up", "step": 50},
            {"type": "volume", "change": "up", "step": True},
            {"type": "page"},
        ]
        for action in bad:
            with self.subTest(action=action), self.assertRaises(ActionError):
                check_action(action)


class RunTests(unittest.TestCase):
    def setUp(self):
        self.win = FakeWindows()
        self.actions = Actions(self.win.start, self.win.open_web, self.win.send_keys)

    def run_action(self, raw):
        return self.actions.run(check_action(raw))

    def test_launch_and_website(self):
        self.run_action({"type": "launch", "target": "calc.exe", "args": "-x"})
        self.run_action({"type": "website", "url": "https://example.com"})
        self.assertEqual(self.win.calls, [("start", "calc.exe", "-x"),
                                          ("web", "https://example.com")])

    def test_hotkey_and_media(self):
        self.run_action({"type": "hotkey", "keys": "ctrl+shift+m"})
        self.run_action({"type": "media", "key": "play_pause"})
        self.assertEqual(self.win.calls, [("keys", [0x11, 0x10, 0x4D]), ("keys", [0xB3])])

    def test_volume_step_is_presses_of_two_percent(self):
        text = self.run_action({"type": "volume", "change": "down", "step": 6})
        self.assertEqual(self.win.calls, [("keys", [0xAE])] * 3)
        self.assertEqual(text, "volume down 6%")

    def test_errors_pass_through(self):
        def broken(target, args):
            raise ActionError("Windows could not open it")
        actions = Actions(broken, self.win.open_web, self.win.send_keys)
        with self.assertRaises(ActionError):
            actions.run(check_action({"type": "launch", "target": "nope.exe"}))


class LayoutTests(unittest.TestCase):
    def test_input_struct_matches_windows(self):
        # SendInput rejects the call if cbSize is wrong: 40 bytes on 64-bit, 28 on 32-bit.
        expected = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
        self.assertEqual(ctypes.sizeof(INPUT), expected)


if __name__ == "__main__":
    unittest.main()