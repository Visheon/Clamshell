"""Unit tests for media.py: player names, the song's position and album art pixels."""

import io
import unittest
from datetime import datetime, timedelta, timezone

from PIL import Image

from clamshell_relay.media import Track, app_name, art_rgb565, position_now

NOW = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)


def picture(colour, size=(300, 200), kind="PNG"):
    """A picture file of one colour, like a player's album art."""
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, kind)
    return out.getvalue()


class AppNameTests(unittest.TestCase):
    def test_names(self):
        self.assertEqual(app_name("Spotify.exe"), "Spotify")
        self.assertEqual(app_name("SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify"), "Spotify")
        self.assertEqual(app_name("Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic"), "Media Player")
        self.assertEqual(app_name("MSEdge"), "Edge")
        self.assertEqual(app_name("foobar2000.exe"), "foobar2000")
        self.assertEqual(app_name(""), "A player")


class PositionTests(unittest.TestCase):
    def test_playing_moves_on_from_the_last_report(self):
        self.assertEqual(position_now(30.0, NOW - timedelta(seconds=4), True, 200.0, NOW), 34.0)

    def test_paused_stays_put(self):
        self.assertEqual(position_now(30.0, NOW - timedelta(seconds=4), False, 200.0, NOW), 30.0)

    def test_never_past_the_end(self):
        self.assertEqual(position_now(198.0, NOW - timedelta(seconds=10), True, 200.0, NOW), 200.0)

    def test_silly_report_times_are_ignored(self):
        # Some players never fill the time in: Windows then says 1601.
        old = datetime(1601, 1, 1, tzinfo=timezone.utc)
        self.assertEqual(position_now(30.0, old, True, 0.0, NOW), 30.0)
        # A time without a time zone counts as UTC.
        self.assertEqual(position_now(0.0, datetime(2026, 12, 20, 11, 59, 58), True, 0.0, NOW), 2.0)

    def test_track_key_changes_with_the_song(self):
        one = Track("Spotify", "A", "B", "C", True, 0, 100)
        two = Track("Spotify", "A", "B", "D", True, 50, 100)
        self.assertNotEqual(one.key(), two.key())
        self.assertEqual(one.key(), Track("Spotify", "A", "B", "C", False, 9, 100).key())


class ArtTests(unittest.TestCase):
    def test_size_and_colour(self):
        pixels = art_rgb565(picture((255, 0, 0), kind="JPEG"))
        self.assertEqual(len(pixels), 128 * 128 * 2)
        # Pure red is 11111 000000 00000 = 0xF800, sent low byte first.
        self.assertEqual(pixels[:2], b"\x00\xf8")

    def test_green_and_blue(self):
        self.assertEqual(art_rgb565(picture((0, 255, 0)), size=8)[:2], b"\xe0\x07")
        self.assertEqual(art_rgb565(picture((0, 0, 255)), size=8)[:2], b"\x1f\x00")

    def test_wide_pictures_are_cropped_not_squashed(self):
        # The left 80 pixels black, the rest white: the middle square is all white.
        image = Image.new("RGB", (300, 100), (255, 255, 255))
        image.paste((0, 0, 0), (0, 0, 80, 100))
        out = io.BytesIO()
        image.save(out, "PNG")
        self.assertEqual(art_rgb565(out.getvalue(), size=8)[:2], b"\xff\xff")

    def test_not_a_picture(self):
        with self.assertRaises(OSError):
            art_rgb565(b"not a picture")


if __name__ == "__main__":
    unittest.main()
