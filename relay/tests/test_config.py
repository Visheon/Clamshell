"""Unit tests for config.py: what a good deck looks like and how bad parts are skipped."""

import json
import os
import tempfile
import unittest
from pathlib import Path

from clamshell_relay.config import (STARTER_CONFIG, ConfigError, ConfigFile, Settings, parse_deck,
                                    parse_settings, problems)


def page(buttons, **extra):
    return {"id": "main", "name": "Main", "grid": "3x2", "buttons": buttons, **extra}


def button(slot, button_id, **extra):
    raw = {"slot": slot, "id": button_id, "label": button_id.title(),
           "action": {"type": "media", "key": "next"}}
    raw.update(extra)
    return raw


class SettingsTests(unittest.TestCase):
    def test_missing_settings_use_the_defaults(self):
        # A config.json from before milestone 8 has no settings at all.
        self.assertEqual(parse_settings({"pages": []}), (Settings("", "metric", True), []))

    def test_bad_settings_fall_back_with_warnings(self):
        settings, warnings = parse_settings({"location": 5, "units": "kelvin", "web": "yes"})
        self.assertEqual(settings, Settings())
        self.assertEqual(len(warnings), 3)

    def test_outputs_are_trimmed_and_capped(self):
        settings, warnings = parse_settings({"outputs": [" Speakers ", "", "A", "B", "C", "D"]})
        self.assertEqual(settings.outputs, ["Speakers", "A", "B", "C"])
        self.assertEqual(len(warnings), 1)

    def test_bad_outputs_are_ignored(self):
        settings, warnings = parse_settings({"outputs": "Speakers"})
        self.assertEqual((settings.outputs, len(warnings)), ([], 1))


class ParseTests(unittest.TestCase):
    def test_starter_config_is_valid(self):
        deck, warnings = parse_deck(STARTER_CONFIG)
        self.assertEqual(warnings, [])
        self.assertEqual([p.id for p in deck.pages], ["main", "media"])
        self.assertEqual(deck.find("main", 0).label, "Spotify")

    def test_message_for_3ds_has_no_actions(self):
        deck, _ = parse_deck(STARTER_CONFIG)
        msg = deck.for_3ds()
        self.assertEqual(msg["t"], "deck")
        self.assertEqual(msg["pages"][0]["buttons"][0],
                         {"slot": 0, "label": "Spotify", "kind": "launch",
                          "icon": "music", "color": "#5BD17A"})
        self.assertNotIn("spotify:", json.dumps(msg))  # the target stays on the PC

    def test_find_by_id(self):
        deck, _ = parse_deck(STARTER_CONFIG)
        self.assertEqual(deck.find_by_id("next").label, "Next")
        self.assertIsNone(deck.find_by_id("nope"))

    def test_claude_buttons_skip_disallowed_and_page_buttons(self):
        deck, _ = parse_deck({"pages": [page([
            button(0, "yes", claude_allowed=True),
            button(1, "no"),
            button(2, "go", claude_allowed=True, action={"type": "page", "page": "main"}),
        ])]})
        self.assertEqual([b.id for b in deck.claude_buttons()], ["yes"])

    def test_ask_first_defaults(self):
        deck, _ = parse_deck({"pages": [page([
            button(0, "a", action={"type": "launch", "target": "x.exe"}),
            button(1, "b"),
            button(2, "c", action={"type": "hotkey", "keys": "f1"}, ask_first=False)])]})
        main = deck.pages[0].buttons
        self.assertTrue(main[0].ask_first)     # launch asks first unless told not to
        self.assertFalse(main[1].ask_first)    # media doesn't
        self.assertFalse(main[2].ask_first)
        self.assertFalse(main[0].claude_allowed)  # Claude is off unless switched on

    def test_bad_buttons_are_skipped_with_a_warning(self):
        deck, warnings = parse_deck({"pages": [page([
            button(0, "ok"),
            button(0, "same-slot"),
            button(9, "off-grid"),
            button(1, "ok"),                        # id used twice
            button(2, "Bad Id"),
            button(3, "evil", action={"type": "shell", "cmd": "format c:"}),
            button(4, "lost", action={"type": "page", "page": "nowhere"}),
            "not a button"])]})
        self.assertEqual(list(deck.pages[0].buttons), [0])
        self.assertEqual(len(warnings), 7)

    def test_bad_pages(self):
        with self.assertRaises(ConfigError):
            parse_deck({"pages": []})
        with self.assertRaises(ConfigError):
            parse_deck([1, 2])
        deck, warnings = parse_deck({"pages": [page([]), page([]), page([], id="x", grid="9x9")]})
        self.assertEqual(len(deck.pages), 1)
        self.assertEqual(len(warnings), 2)


class KeyTests(unittest.TestCase):
    def test_no_keys_means_y_types(self):
        # A config.json from before milestone 9 has no "keys".
        deck, warnings = parse_deck({"pages": [page([button(0, "next")])]})
        self.assertEqual(deck.keys, {"y": "type"})
        self.assertEqual(deck.for_3ds()["keys"], [{"key": "y", "do": "type"}])
        self.assertEqual(warnings, [])

    def test_keys_press_buttons_or_do_built_in_jobs(self):
        deck, warnings = parse_deck({"keys": {"x": "next", "select": "new_chat", "y": ""},
                                     "pages": [page([button(0, "next")])]})
        self.assertEqual(warnings, [])
        self.assertEqual(deck.find_key("x").id, "next")
        self.assertIsNone(deck.find_key("select"))   # built in: the 3DS does it
        self.assertIsNone(deck.find_key("y"))        # no job at all
        self.assertEqual(deck.for_3ds()["keys"], [{"key": "x", "do": "press", "label": "Next"},
                                                  {"key": "select", "do": "new_chat"}])

    def test_bad_keys_are_skipped_with_a_warning(self):
        deck, warnings = parse_deck({"keys": {"a": "next", "x": "gone", "y": 5, "up": ["next"]},
                                     "pages": [page([button(0, "next")])]})
        self.assertEqual(deck.keys, {})
        self.assertEqual(len(warnings), 4)
        deck, warnings = parse_deck({"keys": ["x"], "pages": [page([])]})
        self.assertEqual((deck.keys, len(warnings)), ({}, 1))


class ProblemsTests(unittest.TestCase):
    def test_a_good_config_has_none(self):
        self.assertEqual(problems(STARTER_CONFIG), [])

    def test_every_problem_is_listed(self):
        found = problems({"units": "kelvin", "keys": {"x": "gone"},
                          "pages": [page([button(0, "a", action={"type": "launch", "target": ""})])]})
        self.assertEqual(len(found), 3)
        self.assertEqual(problems({"pages": []}), ["config.json has no usable pages"])


class FileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "Clamshell" / "config.json"

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, data, text=None):
        self.path.write_text(text if text is not None else json.dumps(data), "utf-8")
        # Make sure the change is visible even on file systems with coarse timestamps.
        later = self.path.stat().st_mtime_ns + 2_000_000_000
        os.utime(self.path, ns=(later, later))

    def test_missing_file_gets_the_starter_deck(self):
        config = ConfigFile(self.path)
        self.assertTrue(self.path.exists())
        self.assertEqual(len(config.deck.pages), 2)

    def test_reload_picks_up_changes_and_keeps_old_deck_on_errors(self):
        config = ConfigFile(self.path)
        self.assertFalse(config.reload_if_changed())   # nothing changed yet
        self.write({"pages": [page([button(0, "only")])]})
        self.assertTrue(config.reload_if_changed())
        self.assertEqual(config.deck.find("main", 0).id, "only")
        self.write(None, text="{ broken json")
        self.assertFalse(config.reload_if_changed())
        self.assertEqual(config.deck.find("main", 0).id, "only")  # old deck still there

    def test_settings_are_read_on_reload(self):
        config = ConfigFile(self.path)
        self.assertEqual(config.settings, Settings())   # the starter file has the defaults
        self.write({"location": " Leeds ", "units": "imperial", "web": False,
                    "pages": [page([button(0, "only")])]})
        config.reload_if_changed()
        self.assertEqual(config.settings, Settings("Leeds", "imperial", False))

    def test_save_writes_loads_and_keeps_a_backup(self):
        config = ConfigFile(self.path)
        data, version = config.read()
        self.assertEqual(version, config.version())
        data["pages"][0]["name"] = "Desk"
        new_version = config.save(data)
        self.assertNotEqual(new_version, version)
        self.assertEqual(new_version, config.version())
        self.assertEqual(config.deck.pages[0].name, "Desk")       # loaded straight away
        self.assertFalse(config.reload_if_changed())                # and not loaded twice
        backup = json.loads(self.path.with_suffix(".json.bak").read_text("utf-8"))
        self.assertEqual(backup["pages"][0]["name"], "Main")      # the old file
        self.assertFalse(self.path.with_suffix(".json.tmp").exists())

    def test_broken_file_at_start_is_an_error(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("nope", "utf-8")
        with self.assertRaises(ConfigError):
            ConfigFile(self.path)


if __name__ == "__main__":
    unittest.main()
