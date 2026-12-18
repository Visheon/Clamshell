"""Unit tests for voice.py. They use a pretend model, so no download is needed."""

import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from clamshell_relay import voice
from clamshell_relay.voice import Transcriber, VoiceError


def tone(seconds, rate, volume=0.1):
    """A 440 Hz beep as 16-bit bytes, like the 3DS would send."""
    t = np.arange(int(seconds * rate)) / rate
    samples = (np.sin(2 * np.pi * 440 * t) * volume * 32767).astype("<i2")
    return samples.tobytes()


class FakeModel:
    """Stands in for WhisperModel: remembers what it got and returns fixed text."""

    def __init__(self, words):
        self.words = words
        self.calls = []

    def transcribe(self, audio, **options):
        self.calls.append((audio, options))
        return (SimpleNamespace(text=" " + w) for w in self.words), None


class ConvertTests(unittest.TestCase):
    def test_pcm16_to_float(self):
        data = np.array([0, 16384, -32768], dtype="<i2").tobytes() + b"\x01"  # stray byte
        self.assertEqual(voice.pcm16_to_float(data).tolist(), [0.0, 0.5, -1.0])

    def test_resample_changes_the_length(self):
        audio = voice.pcm16_to_float(tone(1.0, 16360))
        self.assertEqual(len(voice.resample(audio, 16360)), 16000)

    def test_resample_same_rate_is_unchanged(self):
        audio = np.zeros(100, dtype=np.float32)
        self.assertIs(voice.resample(audio, 16000), audio)

    def test_tidy_centres_and_turns_up(self):
        audio = np.array([0.11, 0.09, 0.11, 0.09], dtype=np.float32)   # tiny wave, offset by 0.1
        out = voice.tidy(audio)
        self.assertAlmostEqual(float(np.mean(out)), 0.0, places=5)
        self.assertAlmostEqual(float(np.max(np.abs(out))), 0.9, places=5)

    def test_tidy_leaves_silence_alone(self):
        self.assertEqual(voice.tidy(np.zeros(10, dtype=np.float32)).tolist(), [0.0] * 10)

    def test_hint_lists_the_labels(self):
        self.assertEqual(voice.hint_from_labels(["Spotify", "", "Discord"]),
                         "Clamshell deck buttons: Spotify, Discord.")
        self.assertEqual(voice.hint_from_labels([]), "")


class TranscriberTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.transcriber = Transcriber("base.en", Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_transcribe_joins_the_segments(self):
        model = FakeModel(["Open Spotify", " and pause. "])
        self.transcriber.model = model
        text = self.transcriber.transcribe(tone(1.0, 16360), 16360, "hint")
        self.assertEqual(text, "Open Spotify and pause.")
        audio, options = model.calls[0]
        self.assertEqual(len(audio), 16000)            # resampled to Whisper's rate
        self.assertEqual(audio.dtype, np.float32)
        self.assertEqual(options["language"], "en")
        self.assertEqual(options["initial_prompt"], "hint")

    def test_no_hint_means_no_prompt(self):
        model = FakeModel([])
        self.transcriber.model = model
        self.assertEqual(self.transcriber.transcribe(tone(0.5, 16000), 16000), "")
        self.assertIsNone(model.calls[0][1]["initial_prompt"])

    def test_idle_model_is_unloaded(self):
        self.transcriber.model = FakeModel([])
        self.transcriber.last_used = time.monotonic() - 400
        self.assertTrue(self.transcriber.unload_if_idle(300))
        self.assertIsNone(self.transcriber.model)

    def test_recently_used_model_stays(self):
        self.transcriber.model = FakeModel(["hi"])
        self.transcriber.transcribe(tone(0.5, 16000), 16000)   # counts as use
        self.assertFalse(self.transcriber.unload_if_idle(300))
        self.assertIsNotNone(self.transcriber.model)

    def test_busy_model_is_not_unloaded(self):
        self.transcriber.model = FakeModel([])
        self.transcriber.last_used = 0
        with self.transcriber.lock:   # as if a transcription were running
            self.assertFalse(self.transcriber.unload_if_idle(300))
        self.assertIsNotNone(self.transcriber.model)

    def test_load_failure_is_a_voice_error(self):
        # A model name that doesn't exist, with downloads turned off, fails to load
        # (or faster-whisper isn't installed at all): both become a VoiceError.
        self.transcriber.model_name = str(Path(self.tmp.name) / "no-such-model")
        with self.assertRaises(VoiceError):
            self.transcriber.load()


if __name__ == "__main__":
    unittest.main()
