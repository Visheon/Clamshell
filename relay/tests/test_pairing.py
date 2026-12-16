"""Unit tests for pairing.py: codes, tokens and the lock after wrong guesses."""

import tempfile
import unittest
from pathlib import Path

from clamshell_relay.pairing import MAX_WRONG, Pairing, PairingError


class PairingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "paired.json"
        self.pairing = Pairing(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_code_is_six_digits(self):
        self.assertRegex(self.pairing.code, r"^\d{6}$")

    def test_right_code_gives_a_working_token(self):
        token = self.pairing.try_pair(self.pairing.code, "3ds")
        self.assertIsNotNone(self.pairing.check_token(token))
        self.assertIsNone(self.pairing.check_token("something else"))

    def test_code_works_only_once(self):
        code = self.pairing.code
        self.pairing.try_pair(code, "3ds")
        with self.assertRaises(PairingError):
            self.pairing.try_pair(code, "another 3ds")

    def test_tokens_survive_a_restart_but_are_not_stored(self):
        token = self.pairing.try_pair(self.pairing.code, "3ds")
        self.assertNotIn(token, self.path.read_text())  # only the hash is saved
        reloaded = Pairing(self.path)
        self.assertIsNotNone(reloaded.check_token(token))

    def test_locks_after_too_many_wrong_codes(self):
        for _ in range(MAX_WRONG):
            with self.assertRaises(PairingError):
                self.pairing.try_pair("wrong", "3ds")
        # Even the right code is refused while locked.
        with self.assertRaises(PairingError):
            self.pairing.try_pair(self.pairing.code, "3ds")

    def test_forget_all(self):
        token = self.pairing.try_pair(self.pairing.code, "3ds")
        self.pairing.forget_all()
        self.assertIsNone(Pairing(self.path).check_token(token))


if __name__ == "__main__":
    unittest.main()