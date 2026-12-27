"""Entry point: `python -m clamshell_relay` starts the relay."""

import argparse
import asyncio
import getpass
import logging
import os
import socket
import sys
import webbrowser

import anthropic

from pathlib import Path

from . import VERSION
from . import actionlog, audio, config, media, stats, theme, tray, voice, weather
from .actions import Actions
from .apikey import forget_key, load_key, save_key
from .claude import DEFAULT_MODEL, ClaudeChat
from .discovery import start_discovery
from .pairing import Pairing, default_path
from .protocol import TCP_PORT
from .server import RelayServer
from .webapp import WEB_PORT, WebApp


def make_chat(key: str, model: str) -> ClaudeChat:
    return ClaudeChat(anthropic.AsyncAnthropic(api_key=key), model)


async def main(pc_name: str, port: int, model: str, config_path: Path, whisper_model: str | None,
               sensors_url: str | None, web_port: int, open_app: bool, with_tray: bool):
    pairing = Pairing(default_path())
    deck = config.ConfigFile(config_path)
    log_file = actionlog.ActionLog(actionlog.default_path())
    transcriber = voice.Transcriber(whisper_model) if whisper_model else None
    key = load_key() or os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        logging.warning("No Anthropic API key, so chat is off. Add one in the config app, "
                        "under Claude and web.")
    chat = make_chat(key, model) if key else None   # the deck still works without one
    relay = RelayServer(pc_name, pairing, chat, deck, Actions(), log_file, transcriber,
                        stats.Stats(sensors_url), weather.Weather(),
                        media=media.make_media(), audio=audio.make_audio(),
                        theme=theme.ThemeFile(theme.default_path()))
    relay.make_chat = lambda new_key: make_chat(new_key, model)   # for a key typed in the config app
    server = await relay.start(port=port)
    discovery = await start_discovery(pc_name, tcp_port=port)
    webapp = WebApp(relay, web_port)
    web_server = await webapp.start()
    relay.config_url = webapp.url   # the 3DS's Settings page can open it
    watcher = asyncio.create_task(relay.watch_config())
    # The speech model loads when you hold A; this frees it again after 5 quiet minutes.
    voice_watcher = asyncio.create_task(relay.watch_voice()) if transcriber else None
    # Sends CPU, memory and so on to every 3DS that shows the Status panel.
    stats_watcher = asyncio.create_task(relay.watch_stats())
    # Sends what's playing to every 3DS that shows the Media panel.
    media_watcher = asyncio.create_task(relay.watch_media())
    logging.info("Clamshell relay %s running as %r. Press Ctrl+C to stop.", VERSION, pc_name)
    logging.info("Deck buttons come from %s (save it and the 3DS updates)", config_path)
    logging.info("Every press is logged in %s", log_file.path)
    if deck.settings.location:
        logging.info("Home town for weather: %s", deck.settings.location)
    else:
        logging.info("No home town yet: add \"location\": \"Your town\" to config.json for weather")
    logging.info("Web search is %s (\"web\" in config.json)", "on" if deck.settings.web else "off")
    if deck.settings.outputs:
        logging.info("The Output button switches between: %s", ", ".join(deck.settings.outputs))
    else:
        logging.info("No outputs to switch between yet: pick them in the config app's Settings (the gear)")
    logging.info("Theme: %s (change it in the config app's Themes tab)", relay.theme.colors()[0])
    logging.info("Pairing code: %s (type it on the 3DS when it asks)", pairing.code)
    logging.info("Config app: %s (Ctrl+click to open)", webapp.url)
    # Both servers already run by themselves. This event is what we wait for: the
    # tray's Quit sets it. (Ctrl+C in a terminal stops the wait too.)
    stop = asyncio.Event()
    icon = tray.Tray(relay, webapp.url, asyncio.get_running_loop(), stop) if with_tray else None
    try:
        async with server, web_server:
            try:
                if icon:
                    icon.start()
                if open_app:
                    webbrowser.open(webapp.url)
                await stop.wait()
            finally:
                # No new connections, then hang up on the 3DS. Leaving "async with"
                # waits for every connection to end, so without this it would hang.
                server.close()
                relay.drop_all()
    finally:
        if icon:
            icon.close()
        watcher.cancel()
        if voice_watcher:
            voice_watcher.cancel()
        stats_watcher.cancel()
        media_watcher.cancel()
        discovery.close()


def run():
    """Read the options and start. Clamshell.exe calls this too."""
    built = getattr(sys, "frozen", False)   # PyInstaller sets this inside Clamshell.exe
    parser = argparse.ArgumentParser(description="Clamshell relay")
    parser.add_argument("--name", default=socket.gethostname(), help="name shown on the 3DS")
    parser.add_argument("--port", type=int, default=TCP_PORT, help="TCP port")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Claude model for chat")
    parser.add_argument("--config", type=Path, default=config.default_path(),
                        help="deck file (made with starter buttons if missing)")
    parser.add_argument("--whisper-model", default=voice.DEFAULT_MODEL,
                        help="speech model for voice, e.g. base.en or small.en")
    parser.add_argument("--no-voice", action="store_true", help="turn voice input off")
    parser.add_argument("--sensors-url", default=stats.DEFAULT_SENSORS_URL,
                        help="LibreHardwareMonitor's data.json, for temperatures and the GPU")
    parser.add_argument("--no-sensors", action="store_true",
                        help="don't look for LibreHardwareMonitor")
    parser.add_argument("--web-port", type=int, default=WEB_PORT,
                        help="port of the config app at http://localhost:<port>")
    parser.add_argument("--open", action="store_true", help="open the config app in the browser")
    parser.add_argument("--tray", action="store_true", default=built,
                        help="show an icon by the clock and log to a file (always on in Clamshell.exe)")
    parser.add_argument("--background", action="store_true",
                        help="with the tray: don't open the config app (used when Windows starts it)")
    parser.add_argument("--set-key", action="store_true", help="save your Anthropic API key and exit")
    parser.add_argument("--forget-key", action="store_true", help="delete the saved API key and exit")
    parser.add_argument("--unpair-all", action="store_true", help="unpair every 3DS and exit")
    args = parser.parse_args()

    if args.tray:
        tray.log_to_file(tray.log_path())
    else:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s",
                            datefmt="%H:%M:%S")
    if args.set_key:
        key = getpass.getpass("Paste your Anthropic API key (it won't show) and press Enter: ").strip()
        if key:
            save_key(key)
            print("Saved in Windows Credential Manager.")
    elif args.forget_key:
        forget_key()
        print("API key deleted.")
    elif args.unpair_all:
        Pairing(default_path()).forget_all()
        print("Every 3DS is unpaired. Each one needs a new pairing code.")
    else:
        # Started by hand, the app shows itself; started by Windows, it stays quiet.
        open_app = args.open or (args.tray and not args.background)
        url = f"http://localhost:{args.web_port}"
        if args.tray and tray.already_running(url):
            if open_app:
                webbrowser.open(url)   # a second double-click: just show the one that's running
            return
        problem = tray.show_error if args.tray else logging.error
        try:
            asyncio.run(main(args.name, args.port, args.model, args.config,
                             None if args.no_voice else args.whisper_model,
                             None if args.no_sensors else args.sensors_url,
                             args.web_port, open_app, args.tray))
        except KeyboardInterrupt:
            pass
        except config.ConfigError as e:
            problem(str(e))
        except OSError as e:
            # Usually a port in use: another relay is already running.
            problem(f"{e}. Is the relay already running in another window?")


if __name__ == "__main__":
    run()
