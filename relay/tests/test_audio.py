"""Unit tests for audio.py: picking the next output, with pretend devices."""

import unittest

from clamshell_relay.audio import AudioError, AudioState, Output, pick_next, short_name, switch_output

SPEAKERS = Output("id-1", "Speakers (Realtek(R) Audio)")
HEADPHONES = Output("id-2", "Headphones (Arctis 7 Game)")
MONITOR = Output("id-3", "LG ULTRAGEAR (NVIDIA High Definition Audio)")
ALL = [SPEAKERS, HEADPHONES, MONITOR]


class FakeAudio:
    """Stands in for WindowsAudio: a list of outputs and which one is the default."""

    def __init__(self, outputs, current):
        self.list = outputs
        self.current = current

    def outputs(self):
        return self.list

    def state(self):
        return AudioState(self.current, 50, False)

    def set_output(self, output_id):
        self.current = next(o for o in self.list if o.id == output_id)


class PickTests(unittest.TestCase):
    def test_short_name(self):
        self.assertEqual(short_name("Headphones (Arctis 7 Game)"), "Headphones")
        self.assertEqual(short_name("Speakers"), "Speakers")

    def test_toggles_between_two(self):
        wanted = ["Speakers", "Headphones"]
        self.assertEqual(pick_next(ALL, "id-1", wanted), HEADPHONES)
        self.assertEqual(pick_next(ALL, "id-2", wanted), SPEAKERS)

    def test_names_match_whole_or_in_part_ignoring_case(self):
        self.assertEqual(pick_next(ALL, "id-1", ["speakers", "lg ultragear"]), MONITOR)
        exact = Output("id-4", "Speakers")
        self.assertEqual(pick_next([SPEAKERS, exact], "id-1", ["headphones", "Speakers"]), exact)

    def test_cycles_through_more_than_two(self):
        wanted = ["Speakers", "Headphones", "LG"]
        self.assertEqual(pick_next(ALL, "id-2", wanted), MONITOR)
        self.assertEqual(pick_next(ALL, "id-3", wanted), SPEAKERS)

    def test_starts_at_the_first_when_the_current_one_isnt_listed(self):
        self.assertEqual(pick_next(ALL, "id-3", ["Speakers", "Headphones"]), SPEAKERS)
        self.assertEqual(pick_next(ALL, None, ["Headphones", "Speakers"]), HEADPHONES)

    def test_unplugged_ones_are_skipped(self):
        self.assertEqual(pick_next([SPEAKERS, MONITOR], "id-1", ["Speakers", "Headphones", "LG"]), MONITOR)

    def test_errors(self):
        with self.assertRaisesRegex(AudioError, "pick two"):
            pick_next(ALL, "id-1", ["Speakers"])
        with self.assertRaisesRegex(AudioError, "Headphones isn't plugged in"):
            pick_next([SPEAKERS], "id-1", ["Speakers", "Headphones"])
        with self.assertRaisesRegex(AudioError, "nothing else"):
            pick_next([SPEAKERS], "id-1", ["Speakers", "Realtek"])   # both names are the same output

    def test_switch_output_changes_the_default(self):
        audio = FakeAudio(ALL, SPEAKERS)
        self.assertEqual(switch_output(audio, ["Speakers", "Headphones"]), "now Headphones")
        self.assertEqual(audio.current, HEADPHONES)
        self.assertEqual(switch_output(audio, ["Speakers", "Headphones"]), "now Speakers")


if __name__ == "__main__":
    unittest.main()
