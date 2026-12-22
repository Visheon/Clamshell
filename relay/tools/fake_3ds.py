"""A pretend 3DS for testing the relay from the PC, no console needed.

Run from the relay folder while the relay runs:
  py tools/fake_3ds.py --code 123456       pair, using the code in the relay window
  py tools/fake_3ds.py --ask "Hi Claude"   ask a question (once paired)
  py tools/fake_3ds.py --ask "open spotify" Claude presses buttons; answer y/n to confirm
  py tools/fake_3ds.py --ask "weather in Paris"  Claude checks the weather (or searches the web)
  py tools/fake_3ds.py --press media:1     tap slot 1 on the "media" page
  py tools/fake_3ds.py --key x             press X, which runs the button the config app gave it
  py tools/fake_3ds.py --watch 60          print every deck the relay sends for 60 seconds
  py tools/fake_3ds.py --say hello.wav     send a recording as if you held A and talked
  py tools/fake_3ds.py --stats 10          show the Status panel's numbers for 10 seconds
  py tools/fake_3ds.py --media 10          show what's playing for 10 seconds (art: fake_3ds_art.png)
  py tools/fake_3ds.py --media-key output  tap a Media page button: previous, play_pause, next,
                                           volume_down, volume_up or output
  py tools/fake_3ds.py                      just say hello and ping
The token is kept in tools/fake_3ds_token.txt, like the real 3DS keeps it on its SD card.
"""


import argparse
import json
import select
import socket
import sys
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clamshell_relay.protocol import DISCOVERY_PORT, DISCOVERY_REQUEST, TCP_PORT  # noqa: E402

TOKEN_FILE = Path(__file__).resolve().parent / "fake_3ds_token.txt"
ART_FILE = Path(__file__).resolve().parent / "fake_3ds_art.png"
WALLPAPER_FILE = Path(__file__).resolve().parent / "fake_3ds_wallpaper.png"


def discover(timeout=2.0):
    """Send a discovery packet and return (ip, port, name) of the first relay that answers.

    Windows often doesn't deliver a broadcast back to the same PC, so we also send
    one straight to 127.0.0.1. The real 3DS only needs the broadcast.
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.settimeout(timeout)
    s.sendto(DISCOVERY_REQUEST, ("255.255.255.255", DISCOVERY_PORT))
    s.sendto(DISCOVERY_REQUEST, ("127.0.0.1", DISCOVERY_PORT))
    try:
        data, (ip, _) = s.recvfrom(1024)
    except TimeoutError:
        sys.exit("No relay answered. Is it running? (Run Task > relay: run)")
    reply = json.loads(data)
    return ip, reply["port"], reply["name"]


class Link:
    """A tiny line-based JSON connection, the same format the 3DS uses."""

    def __init__(self, ip, port):
        self.sock = socket.create_connection((ip, port), timeout=60)
        self.file = self.sock.makefile("rwb")

    def send(self, msg):
        self.file.write((json.dumps(msg) + "\n").encode("utf-8"))
        self.file.flush()

    def recv(self):
        line = self.file.readline()
        if not line:
            sys.exit("The relay closed the connection.")
        msg = json.loads(line)
        print("<-", msg)
        if msg["t"] in ("media_art", "wallpaper"):
            # The pixels come straight after the line, like voice_data the other way.
            where = ART_FILE if msg["t"] == "media_art" else WALLPAPER_FILE
            save_art(self.file.read(msg["bytes"]), msg["w"], msg["h"], where)
        return msg


def save_art(pixels, width, height, where):
    """Turn RGB565 pixels (album art or the wallpaper) back into a PNG, to see what the 3DS would draw."""
    try:
        import numpy as np
        from PIL import Image
    except ImportError:
        print(f"   got {len(pixels)} bytes of pixels (install Pillow to save them)")
        return
    packed = np.frombuffer(pixels, dtype="<u2").reshape(height, width).astype(np.uint32)
    red = (packed >> 11 & 0x1F) * 255 // 31
    green = (packed >> 5 & 0x3F) * 255 // 63
    blue = (packed & 0x1F) * 255 // 31
    Image.fromarray(np.dstack([red, green, blue]).astype(np.uint8)).save(where)
    print(f"   pixels saved in {where.name}")

    
def answer_confirm(link, msg):
    """The relay wants a yes or no before Claude's ask-first buttons run, like A / B on the 3DS."""
    link.send({"t": "typing"})   # we stop pinging while input() waits, so ask for more time
    after_web = " (after a web search)" if msg.get("web") else ""
    answer = input(f"Claude wants to press{after_web}: {', '.join(msg['items'])}. Run them? [y/N] ")
    link.send({"t": "confirm", "id": msg["id"], "ok": answer.strip().lower() == "y"})


def say(link, path):
    """Stream a WAV file the way the 3DS streams the mic: voice_start, chunks, voice_end.

    The file must be 16-bit mono (the README shows how to make one with
    PowerShell). Its own sample rate is sent along, so any rate works.
    """
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 1:
            sys.exit("The WAV file must be 16-bit mono.")
        rate, data = w.getframerate(), w.readframes(w.getnframes())
    link.send({"t": "voice_start", "rate": rate})
    chunk = rate // 10 * 2   # a tenth of a second per message, like the 3DS
    for start in range(0, len(data), chunk):
        piece = data[start:start + chunk]
        link.file.write((json.dumps({"t": "voice_data", "bytes": len(piece)}) + "\n").encode())
        link.file.write(piece)   # the raw bytes, straight after the line
    link.file.flush()
    link.send({"t": "voice_end"})
    print(f"sent {len(data) / 2 / rate:.1f} s of audio")


def watch_stats(link, seconds):
    """Ask for PC stats like the Status panel does, print them, then say we're done."""
    link.send({"t": "stats_watch", "on": True})
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        msg = link.recv()   # recv() prints the whole message
        if msg["t"] == "stats":
            link.send({"t": "ping"})   # the real 3DS pings every 5 s; this keeps the link alive
    link.send({"t": "stats_watch", "on": False})


def watch_media(link, seconds):
    """Ask for what's playing like the Media panel does, and print it for a while."""
    link.send({"t": "media_watch", "on": True})
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if link.recv()["t"] == "media":
            link.send({"t": "ping"})   # keeps the link alive, like the 3DS's own pings
    link.send({"t": "media_watch", "on": False})


def watch_deck(link, seconds):
    """Print each deck the relay sends for a while: save in the config app and see it arrive."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        ready, _, _ = select.select([link.sock], [], [], 4)
        if ready:
            link.recv()   # prints the message
        else:
            link.send({"t": "ping"})   # quiet for 4 s: ping, like the 3DS, so the relay keeps us


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", help="skip discovery and connect here")
    parser.add_argument("--code", help="pairing code shown in the relay window")
    parser.add_argument("--ask", help="question to send to Claude")
    parser.add_argument("--press", metavar="PAGE:SLOT", help="tap a deck button, e.g. main:0")
    parser.add_argument("--say", metavar="WAV", help="send a 16-bit mono WAV file as voice")
    parser.add_argument("--stats", type=float, metavar="SECONDS", help="watch PC stats for a while")
    parser.add_argument("--key", help="press a 3DS key that has a job: x, y, select, up or down")
    parser.add_argument("--watch", type=float, metavar="SECONDS", help="print decks the relay sends")
    parser.add_argument("--media", type=float, metavar="SECONDS", help="watch what's playing for a while")
    parser.add_argument("--media-key", metavar="KEY", help="tap a Media page button, e.g. play_pause")
    parser.add_argument("--setting", choices=["theme", "tiles", "status"],
                        help="the 3DS Settings page: go to the next theme, tile style or Status style")
    parser.add_argument("--open-config", action="store_true", help="open the config app on the PC")
    args = parser.parse_args()

    if args.host:
        ip, port = args.host, TCP_PORT
    else:
        ip, port, name = discover()
        print(f"found relay {name!r} at {ip}:{port}")

    link = Link(ip, port)
    hello = {"t": "hello", "app": "fake-3ds"}
    if TOKEN_FILE.exists():
        hello["token"] = TOKEN_FILE.read_text().strip()
    link.send(hello)
    reply = link.recv()

    if reply["t"] == "pair_needed":
        if not args.code:
            sys.exit("Not paired yet. Run again with --code and the code from the relay window.")
        link.send({"t": "pair", "code": args.code})
        reply = link.recv()
        if reply["t"] != "paired":
            sys.exit("Pairing failed.")
        TOKEN_FILE.write_text(reply["token"])
        print(f"paired, token saved in {TOKEN_FILE.name}")
        link.recv()  # the welcome that follows
    link.recv()  # the deck, which always comes straight after the welcome

    if args.press:
        page, _, slot = args.press.partition(":")
        link.send({"t": "press", "page": page, "slot": int(slot)})
        while link.recv()["t"] != "action_result":
            pass
    elif args.key:
        link.send({"t": "key", "key": args.key.lower()})
        while link.recv()["t"] != "action_result":
            pass
    elif args.watch:
        watch_deck(link, args.watch)
    elif args.stats:
        watch_stats(link, args.stats)
    elif args.media:
        watch_media(link, args.media)
    elif args.media_key:
        link.send({"t": "media_key", "key": args.media_key})
        while link.recv()["t"] != "media_result":
            pass
    elif args.setting:
        link.send({"t": "setting_next", "name": args.setting})
        while link.recv()["t"] != "theme":
            pass
    elif args.open_config:
        link.send({"t": "open_config"})
        while link.recv()["t"] != "setting_result":
            pass
    elif args.ask or args.say:
        if args.say:
            say(link, args.say)
        else:
            link.send({"t": "chat", "text": args.ask})
        while True:
            msg = link.recv()   # chat_status "thinking" comes first, then maybe chat_action lines
            if msg["t"] == "confirm_request":
                answer_confirm(link, msg)
            elif msg["t"] in ("chat_reply", "chat_error", "voice_error"):
                break
    else:
        link.send({"t": "ping"})
        link.recv()

if __name__ == "__main__":
    main()
