"""What's playing on the PC: the song, the app playing it, how far in it is, and the album art.

It comes from the Windows media controls (the box that pops up next to the volume
slider). Spotify, web browsers, Media Player and most other players fill those in,
so this works for any player and needs no account or API key.

The functions at the top don't touch Windows, so the tests can check them anywhere.
WindowsMedia does the real reading, through the winrt packages.
"""

import importlib.util
import io
import logging
import sys
from dataclasses import dataclass
from datetime import datetime, timezone

log = logging.getLogger("media")

ART_SIZE = 128              # album art is sent as 128 x 128 pixels
MAX_ART_BYTES = 2_000_000   # biggest picture file we read from a player
MAX_CATCH_UP = 3600.0       # seconds; an older "last updated" time is a player bug, not a long song

# Players whose Windows app id doesn't say their name nicely.
APP_NAMES = {
    "spotify": "Spotify", "msedge": "Edge", "chrome": "Chrome", "firefox": "Firefox",
    "308046b0af4a39cb": "Firefox", "zunemusic": "Media Player", "vlc": "VLC",
    "applemusic": "Apple Music", "itunes": "iTunes", "brave": "Brave", "opera": "Opera",
}


@dataclass
class Track:
    app: str          # "Spotify"
    title: str
    artist: str
    album: str
    playing: bool     # False when paused or stopped
    position: float   # seconds into the song, right now
    duration: float   # seconds, or 0 when the player doesn't say (live streams)

    def key(self) -> str:
        """Changes when the song does, so we know when to fetch new album art."""
        return "\n".join((self.app, self.title, self.artist, self.album))


def app_name(app_id: str) -> str:
    """A short name from Windows' id for the player.

    "Spotify.exe" -> "Spotify", "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify" -> "Spotify",
    "Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic" -> "Media Player".
    """
    name = app_id.split("!")[-1]          # Store apps: the part after "!" names the app
    if name.lower().endswith(".exe"):
        name = name[:-4]
    name = name.split(".")[-1].split("\\")[-1]
    return APP_NAMES.get(name.lower(), name)[:24] or "A player"


def position_now(position: float, updated: datetime, playing: bool, duration: float,
                 now: datetime) -> float:
    """Where the song is now. Players only report the position now and then, with
    the time they did, so while it plays we add the time that has passed since."""
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=timezone.utc)
    passed = (now - updated).total_seconds()
    if playing and 0 < passed < MAX_CATCH_UP:
        position += passed
    if duration > 0:
        position = min(position, duration)
    return max(position, 0.0)


def art_rgb565(data: bytes, size: int = ART_SIZE) -> bytes:
    """Turn a picture file (JPEG, PNG, ...) into size x size pixels for the 3DS.

    Each pixel is 2 bytes, "RGB565": 5 bits of red, 6 of green, 5 of blue, the
    format the 3DS's GPU draws straight from. Rows go top to bottom. Raises
    OSError (or ValueError) if the picture can't be read.
    """
    import numpy as np
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(data)) as picture:
        # fit() crops the middle to a square first, so nothing is squashed.
        square = ImageOps.fit(picture.convert("RGB"), (size, size))
    pixels = np.asarray(square, dtype=np.uint16)   # size x size x 3, each 0 to 255
    red, green, blue = pixels[..., 0], pixels[..., 1], pixels[..., 2]
    packed = ((red >> 3) << 11) | ((green >> 2) << 5) | (blue >> 3)
    return packed.astype("<u2").tobytes()          # "<u2": 2 bytes each, low byte first


class WindowsMedia:
    """Reads the Windows media controls. Use from the relay's event loop (it awaits WinRT)."""

    def __init__(self):
        self.manager = None     # the media session manager, asked for once
        self.thumbnail = None   # the album art of the last track read, a WinRT stream

    async def track(self) -> Track | None:
        """The song the current player shows, or None when nothing is playing."""
        from winrt.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionManager as Manager,
            GlobalSystemMediaTransportControlsSessionPlaybackStatus as Status)

        if self.manager is None:
            self.manager = await Manager.request_async()
        session = self.manager.get_current_session()   # the player Windows shows first
        self.thumbnail = None
        if session is None:
            return None
        info = await session.try_get_media_properties_async()
        if info is None:
            return None
        timeline = session.get_timeline_properties()
        playing = session.get_playback_info().playback_status == Status.PLAYING
        duration = (timeline.end_time - timeline.start_time).total_seconds()
        position = (timeline.position - timeline.start_time).total_seconds()
        self.thumbnail = info.thumbnail
        return Track(
            app=app_name(session.source_app_user_model_id or ""),
            title=info.title or "", artist=info.artist or "", album=info.album_title or "",
            playing=playing, duration=max(duration, 0.0),
            position=position_now(position, timeline.last_updated_time, playing,
                                  max(duration, 0.0), datetime.now(timezone.utc)))

    async def art(self) -> bytes | None:
        """The album art of the last track() as a picture file, or None if it has none."""
        if self.thumbnail is None:
            return None
        from winrt.windows.storage.streams import Buffer, InputStreamOptions

        stream = await self.thumbnail.open_read_async()
        size = min(int(stream.size), MAX_ART_BYTES)
        if size == 0:
            return None
        buffer = Buffer(size)
        result = await stream.read_async(buffer, size, InputStreamOptions.READ_AHEAD)
        return bytes(result)


def make_media():
    """A WindowsMedia, or None when the winrt packages aren't installed (or this isn't Windows)."""
    if sys.platform != "win32":
        return None
    try:
        # find_spec looks for the package without loading it. For a package inside
        # another one it raises ImportError when the outer one is missing too.
        found = importlib.util.find_spec("winrt.windows.media.control") is not None
    except ImportError:
        found = False
    if not found:
        log.warning("The Media panel is off: winrt is missing. Run: py -m pip install -r requirements.txt")
        return None
    return WindowsMedia()
