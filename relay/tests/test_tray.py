"""Tests for tray.py: everything except the icon itself, which needs a real desktop."""

import asyncio
import logging
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from clamshell_relay import tray


class MenuTests(unittest.IsolatedAsyncioTestCase):
    def test_status_line_counts_the_consoles(self):
        for devices, text in ((set(), "No 3DS connected"), ({"a"}, "3DS connected"),
                              ({"a", "b"}, "2 3DS consoles connected")):
            relay = SimpleNamespace(online_devices=lambda: devices)
            self.assertEqual(tray.status_line(relay), text)

    async def test_quit_from_the_menus_thread_ends_the_wait(self):
        stop = asyncio.Event()
        icon = tray.Tray(None, "http://localhost:1", asyncio.get_running_loop(), stop)
        threading.Thread(target=icon.quit).start()   # pystray calls it on a thread like this
        await asyncio.wait_for(stop.wait(), 2)

    def test_pairing_opens_the_right_tab(self):
        icon = tray.Tray(None, "http://localhost:47880", None, None)
        with mock.patch.object(tray.webbrowser, "open") as opened:
            icon.open_pairing()
        opened.assert_called_once_with("http://localhost:47880/#pairing")


class StartTests(unittest.TestCase):
    def test_nothing_running(self):
        self.assertFalse(tray.already_running("http://127.0.0.1:1"))   # nothing listens on port 1

    def test_log_goes_to_a_file_and_stdout_exists(self):
        root = logging.getLogger()
        old_handlers, old_level = root.handlers[:], root.level
        root.handlers.clear()
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(sys, "stdout", None), mock.patch.object(sys, "stderr", None):
            path = Path(tmp) / "Clamshell" / "relay.log"
            try:
                tray.log_to_file(path)
                logging.getLogger("test").info("hello log")
                print("no window to print to")   # must not crash
                self.assertIn("hello log", path.read_text("utf-8"))
            finally:
                for handler in root.handlers:
                    handler.close()
                root.handlers[:] = old_handlers
                root.setLevel(old_level)
                sys.stdout.close()
                sys.stderr.close()


if __name__ == "__main__":
    unittest.main()
