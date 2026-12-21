"""The PC's sound outputs: which one plays now, how loud, and switching to the next.

Windows has no official way for a program to change the default output, so this
uses IPolicyConfig, the hidden interface the Sound settings page itself uses,
through the pycaw package. It is part of COM, Windows' older object system,
which wants every thread to sign up before it makes a call. To keep that in one
place, every call in this file runs on one thread of its own.

switch_output() and pick_next() only need an object with outputs(), state() and
set_output(), so the tests hand them a fake and no sound device is touched.
"""

import importlib.util
import logging
import sys
import warnings
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from .actions import ActionError

log = logging.getLogger("audio")

CALL_TIMEOUT = 5.0   # seconds to wait for Windows before giving up on a call


class AudioError(ActionError):
    """Switching failed. Short enough for the 3DS."""


@dataclass(frozen=True)
class Output:
    id: str      # Windows' own id for the device, a long string of numbers
    name: str    # what the Sound settings show, e.g. "Headphones (Realtek(R) Audio)"


@dataclass
class AudioState:
    output: Output | None   # the default output, or None if there isn't one
    volume: int | None      # its volume in percent
    muted: bool


def short_name(name: str) -> str:
    """"Headphones (Realtek(R) Audio)" -> "Headphones": the part people call it by."""
    return name.split(" (")[0].strip() or name


def find_output(outputs: list, name: str) -> Output | None:
    """The output called name. An exact name wins, else the first one that contains it."""
    wanted = name.casefold()
    for output in outputs:
        if output.name.casefold() == wanted:
            return output
    for output in outputs:
        if wanted in output.name.casefold():
            return output
    return None


def pick_next(outputs: list, current_id: str | None, wanted: list) -> Output:
    """The output to switch to: the one after the current one in your list.

    outputs are the outputs plugged in now, wanted are the names from config.json.
    Unplugged ones are skipped, so with headphones out it still finds the speakers.
    """
    if len(wanted) < 2:
        raise AudioError("pick two outputs in the config app's Media tab first")
    found = [find_output(outputs, name) for name in wanted]   # None where it's unplugged
    now = next((i for i, o in enumerate(found) if o and o.id == current_id), -1)
    for step in range(1, len(found) + 1):
        # The next one along, going round to the start of the list after the last.
        output = found[(now + step) % len(found)]
        if output and output.id != current_id:
            return output
    missing = [name for name, output in zip(wanted, found) if output is None]
    raise AudioError(f"{missing[0]} isn't plugged in" if missing else "nothing else to switch to")


def switch_output(audio, wanted: list) -> str:
    """Make the next output in the list the default. Returns what happened, e.g. "now Headphones".

    Blocking: call it in a worker thread.
    """
    state = audio.state()
    target = pick_next(audio.outputs(), state.output.id if state.output else None, wanted)
    audio.set_output(target.id)
    log.info("default output is now %s", target.name)
    return f"now {short_name(target.name)}"


def _start_com():
    """Runs once, on the audio thread, before its first job."""
    # 0 is COINIT_MULTITHREADED: calls can be made without a message loop.
    # comtypes signs up the thread that imports it first, with this setting.
    sys.coinit_flags = 0
    import comtypes
    comtypes.CoInitializeEx(0)   # in case comtypes was imported somewhere else first


class WindowsAudio:
    """The real outputs, through pycaw. Every method blocks for a moment."""

    def __init__(self):
        self.thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="audio",
                                         initializer=_start_com)

    def _call(self, job):
        """Run job on the audio thread and wait for its answer."""
        try:
            return self.thread.submit(job).result(CALL_TIMEOUT)
        except AudioError:
            raise
        except Exception as e:
            log.warning("Windows audio call failed: %r", e)
            raise AudioError("Windows audio didn't answer")

    def outputs(self) -> list:
        """Every output that is plugged in and turned on."""
        def job():
            from pycaw.constants import DEVICE_STATE, EDataFlow
            from pycaw.pycaw import AudioUtilities
            with warnings.catch_warnings():
                # pycaw warns about device properties it can't read; we only need the name.
                warnings.simplefilter("ignore")
                devices = AudioUtilities.GetAllDevices(EDataFlow.eRender.value, DEVICE_STATE.ACTIVE.value)
            return [Output(d.id, d.FriendlyName or "Unnamed output") for d in devices if d]
        return self._call(job)

    def state(self) -> AudioState:
        """The default output (the one music plays through), its volume and mute."""
        def job():
            from pycaw.pycaw import AudioUtilities
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                device = AudioUtilities.GetSpeakers()
            if device is None:
                return AudioState(None, None, False)
            volume = device.EndpointVolume
            return AudioState(Output(device.id, device.FriendlyName or "Unnamed output"),
                              round(volume.GetMasterVolumeLevelScalar() * 100), bool(volume.GetMute()))
        return self._call(job)

    def set_output(self, output_id: str):
        """Make this output the default for everything: music, games and calls."""
        def job():
            from pycaw.constants import ERole
            from pycaw.pycaw import AudioUtilities
            AudioUtilities.SetDefaultDevice(output_id, [ERole.eConsole, ERole.eMultimedia,
                                                        ERole.eCommunications])
        self._call(job)


def make_audio():
    """A WindowsAudio, or None when pycaw isn't installed (or this isn't Windows)."""
    if sys.platform != "win32":
        return None
    # find_spec looks for the package without importing it: the import has to
    # happen on the audio thread, so COM signs that thread up and not this one.
    if importlib.util.find_spec("pycaw") is None:
        log.warning("Output switching is off: pycaw is missing. Run: py -m pip install -r requirements.txt")
        return None
    return WindowsAudio()
