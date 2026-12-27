"""Speech to text: turns the 3DS's recording into words with faster-whisper.

The 3DS records 16-bit mono samples at 16360 Hz and streams them to the relay.
Whisper wants 32-bit floats at exactly 16000 Hz, so we convert, tidy up the
volume, and hand the result to the model. Everything runs on this PC: no audio
ever leaves the house, and Claude only ever sees the text.
"""

import gc
import logging
import os
import threading
import time
from pathlib import Path

import numpy as np

log = logging.getLogger("voice")

DEFAULT_MODEL = "base.en"   # about 150 MB, fast on a CPU; "small.en" is slower but hears better
WHISPER_RATE = 16000        # the only sample rate Whisper accepts
MIN_SECONDS = 0.3           # anything shorter is an accidental tap of A
MAX_SECONDS = 20            # the relay ignores audio past this point
IDLE_UNLOAD = 300           # free the model's memory after 5 minutes without talking


class VoiceError(Exception):
    """Something went wrong. The message is short enough to show on the 3DS."""


def default_model_dir() -> Path:
    """Where downloaded models are kept: %APPDATA%\\Clamshell\\whisper."""
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "Clamshell" / "whisper"


def pcm16_to_float(data: bytes) -> np.ndarray:
    """Raw 16-bit little-endian samples -> floats from -1.0 to 1.0."""
    data = data[:len(data) // 2 * 2]   # drop a stray half sample, if any
    return np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0


def resample(audio: np.ndarray, from_rate: int, to_rate: int = WHISPER_RATE) -> np.ndarray:
    """Change the sample rate by straight-line interpolation between samples.

    16360 -> 16000 Hz is a tiny change, so this simple method is plenty for speech.
    """
    if from_rate == to_rate or len(audio) == 0:
        return audio
    count = int(round(len(audio) * to_rate / from_rate))
    old_times = np.arange(len(audio)) / from_rate   # when each old sample was taken
    new_times = np.arange(count) / to_rate          # when each new sample should be
    return np.interp(new_times, old_times, audio).astype(np.float32)


def tidy(audio: np.ndarray) -> np.ndarray:
    """Remove the mic's DC offset and turn quiet recordings up.

    The 3DS mic is quiet and its samples sit slightly off zero. Subtracting the
    average centres the wave; scaling so the loudest sample hits 0.9 gives
    Whisper a recording at a sensible volume.
    """
    if len(audio) == 0:
        return audio
    audio = audio - np.mean(audio)
    peak = float(np.max(np.abs(audio)))
    if peak < 1e-4:
        return audio   # pure silence: leave it, scaling would only amplify noise
    return (audio * (0.9 / peak)).astype(np.float32)


def prepare(data: bytes, rate: int) -> np.ndarray:
    """Everything above in order: bytes from the 3DS -> what Whisper wants."""
    return tidy(resample(pcm16_to_float(data), rate))


def hint_from_labels(labels) -> str:
    """A short "prompt" that makes Whisper expect the words on your buttons.

    Whisper reads this text as if it came just before the recording, so names
    like "Spotify" or "Discord" come out spelled the way your deck spells them.
    """
    words = [label for label in labels if label][:30]
    return ("Clamshell deck buttons: " + ", ".join(words) + ".") if words else ""


class Transcriber:
    """Owns the Whisper model: loaded when you start talking, freed when you stop for a while.

    Loading takes a second or two and holds a few hundred MB of memory, so the
    relay only keeps the model while voice is being used.
    """

    def __init__(self, model_name: str = DEFAULT_MODEL, model_dir: Path | None = None):
        self.model_name = model_name
        self.model_dir = model_dir or default_model_dir()
        self.model = None
        self.last_used = 0.0           # time.monotonic() of the last load or transcription
        self.lock = threading.Lock()   # one thread at a time may load, use or free the model

    def _load_locked(self):
        """Load the model if it isn't loaded. The caller must hold self.lock."""
        self.last_used = time.monotonic()
        if self.model is not None:
            return
        # Imported here so the relay (and its tests) still start without faster-whisper.
        try:
            from faster_whisper import WhisperModel
        except ImportError:
            raise VoiceError("Voice is off: faster-whisper isn't installed on the PC.") from None
        log.info("loading speech model %s (the first time downloads it to %s)",
                 self.model_name, self.model_dir)
        try:
            # int8 on the CPU: small, quick, and works on any PC without a graphics card.
            self.model = WhisperModel(self.model_name, device="cpu", compute_type="int8",
                                      download_root=str(self.model_dir))
        except Exception as e:
            log.error("could not load the speech model: %s", e)
            raise VoiceError("The PC couldn't load its speech model. See the log on the PC.") from None
        log.info("speech model ready")

    def load(self):
        """Load the model, downloading it the first time. Safe to call more than once."""
        with self.lock:
            self._load_locked()

    def unload_if_idle(self, idle_seconds: float = IDLE_UNLOAD) -> bool:
        """Free the model if nobody has talked for idle_seconds. True if it was freed.

        acquire(blocking=False) means "only if nobody else has the lock right now":
        if a transcription is running we simply try again next time, instead of
        making the caller wait.
        """
        if not self.lock.acquire(blocking=False):
            return False
        try:
            if self.model is None or time.monotonic() - self.last_used < idle_seconds:
                return False
            self.model = None
            gc.collect()   # hand the memory back now, not whenever Python next tidies up
            log.info("speech model unloaded after %d idle minutes", idle_seconds // 60)
            return True
        finally:
            self.lock.release()

    def transcribe(self, data: bytes, rate: int, hint: str = "") -> str:
        """Bytes recorded on the 3DS -> text. Blocks for a second or two, so call it in a thread."""
        audio = prepare(data, rate)
        with self.lock:
            self._load_locked()   # normally done already, when A was pressed
            segments, _ = self.model.transcribe(
                audio,
                language="en",
                beam_size=1,             # fastest search; fine for short commands
                vad_filter=True,         # skip silence, so a quiet start or end isn't "heard" as words
                condition_on_previous_text=False,
                initial_prompt=hint or None,
            )
            # segments is a generator: the actual work happens while we loop over it.
            text = " ".join(segment.text.strip() for segment in segments)
            self.last_used = time.monotonic()
        return text.strip()
