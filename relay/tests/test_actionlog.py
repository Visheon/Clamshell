"""Unit tests for actionlog.py."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from clamshell_relay import actionlog
from clamshell_relay.actionlog import ActionLog


class ActionLogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "logs" / "actions.log"

    def tearDown(self):
        self.tmp.cleanup()

    def test_one_line_per_event(self):
        log = ActionLog(self.path)
        log.write("ran", by="tap", button="next", ok=True)
        log.write("confirm", answer="no")
        entries = log.read()
        self.assertEqual([e["event"] for e in entries], ["ran", "confirm"])
        self.assertEqual(entries[0]["button"], "next")
        self.assertIn("time", entries[0])

    def test_big_log_is_moved_aside(self):
        log = ActionLog(self.path)
        with mock.patch.object(actionlog, "MAX_BYTES", 10):
            log.write("ran", button="a")
            log.write("ran", button="b")
        self.assertEqual([e["button"] for e in log.read()], ["b"])
        self.assertTrue(self.path.with_name("actions.log.1").exists())


if __name__ == "__main__":
    unittest.main()
