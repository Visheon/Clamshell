"""Tests for theme.py, and for themes and the wallpaper reaching the 3DS and the config app."""

import asyncio
import json
import socket
import tempfile
import unittest
from pathlib import Path

from clamshell_relay import theme as themes
from clamshell_relay.config import ICONS, ConfigFile, parse_deck
from clamshell_relay.pairing import Pairing
from clamshell_relay.protocol import decode, encode
from clamshell_relay.server import RelayServer
from clamshell_relay.theme import ThemeFile, check_theme, colors_from_palette, contrast, on_color
from clamshell_relay.webapp import WebApp

from test_media import picture
from test_relay import FakeActions, free_port


class ColourTests(unittest.TestCase):
    def test_text_on_the_accent_is_readable(self):
        self.assertEqual(on_color("#FF8A3D"), "#14161B")   # dark text on orange
        self.assertEqual(on_color("#C9531A"), "#FFFFFF")   # white text on Paper's rust
        self.assertGreater(contrast("#FFFFFF", "#000000"), 20)

    def test_wallpaper_theme_is_dark_with_a_bright_accent(self):
        colors = colors_from_palette(["#203060", "#FFB07A", "#151B30"])
        self.assertLess(themes.luminance(colors["bg"]), 0.02)
        self.assertGreater(contrast(colors["text"], colors["bg"]), 10)
        self.assertGreater(themes.luminance(colors["accent"]), 0.25)

    def test_grey_wallpaper_keeps_the_orange_accent(self):
        self.assertEqual(colors_from_palette(["#808080", "#7A7A7A"])["accent"], "#FF8A3D")


class CheckTests(unittest.TestCase):
    def test_empty_file_is_the_defaults(self):
        self.assertEqual(check_theme({}), (themes.DEFAULTS, []))

    def test_bad_values_fall_back_and_are_listed(self):
        theme, found = check_theme({"theme": "neon", "tiles": "round", "status": 3, "glass": 50,
                                    "darken": 99, "wallpaper_bottom": "yes",
                                    "custom": dict(themes.DEFAULTS["custom"], bg="red")})
        self.assertEqual(len(found), 7)
        self.assertEqual((theme["theme"], theme["tiles"], theme["glass"]), ("dark", "badge", 65))

    def test_saved_themes_are_checked(self):
        colors = dict(themes.DEFAULTS["custom"])
        theme, found = check_theme({"theme": "my-sunset", "saved": [
            {"id": "my-sunset", "name": " Sunset ", "colors": colors},
            {"id": "my-sunset", "name": "Twice", "colors": colors},
            {"id": "nope", "name": "Bad id", "colors": colors}]})
        self.assertEqual(len(found), 2)
        self.assertEqual([s["name"] for s in theme["saved"]], ["Sunset"])
        self.assertEqual(theme["theme"], "my-sunset")


class ThemeFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.theme = ThemeFile(Path(self.tmp.name) / "theme.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_no_file_means_clamshell_dark(self):
        msg = self.theme.for_3ds()
        self.assertEqual((msg["t"], msg["name"], msg["tiles"]), ("theme", "Clamshell Dark", "badge"))
        self.assertEqual(msg["colors"]["accent"], "#FF8A3D")
        self.assertEqual(msg["colors"]["on_accent"], "#14161B")
        self.assertEqual(msg["wallpaper"], "")

    def test_step_goes_round_and_saves(self):
        names = [self.theme.step("theme") for _ in range(6)]
        self.assertEqual(names, ["Midnight", "Moss", "Liquid Glass", "Paper", "Custom", "Clamshell Dark"])
        self.assertEqual(self.theme.step("tiles"), "Tinted")
        self.assertEqual(json.loads(self.theme.path.read_text())["tiles"], "tinted")
        self.assertEqual(self.theme.step("status"), "Rings")

    def test_liquid_glass_finish(self):
        self.assertEqual(self.theme.for_3ds()["finish"], "flat")
        self.theme.save({"theme": "glass"})
        msg = self.theme.for_3ds()
        self.assertEqual((msg["name"], msg["finish"], msg["colors"]["shine"]), ("Liquid Glass", "glass", "#FFFFFF"))
        self.theme.save({"theme": "moss", "finish": "glass"})   # any theme can have it
        self.assertEqual(self.theme.for_3ds()["finish"], "glass")
        self.assertEqual(len(check_theme({"finish": "shiny"})[1]), 1)

    def test_extra_colours_and_rings(self):
        msg = self.theme.for_3ds()
        self.assertEqual(msg["colors"]["bottom"], msg["colors"]["bg"])        # copies bg when not given
        self.assertEqual(msg["colors"]["bar_text"], msg["colors"]["muted"])
        self.assertEqual(msg["rings"], {"track": "#2A2F3B", "track_alpha": 100, "fill": "",
                                        "centre": "#1B1F29", "centre_alpha": 0, "glass": False})
        custom = dict(themes.DEFAULTS["custom"], bottom="#000000")
        self.theme.save({"theme": "custom", "custom": custom,
                         "rings": {"track": "#ffffff", "track_alpha": 30, "fill": "#7DD3FC", "centre_alpha": 50,
                                   "glass": True}})
        msg = self.theme.for_3ds()
        self.assertEqual(msg["colors"]["bottom"], "#000000")
        self.assertEqual((msg["rings"]["track"], msg["rings"]["track_alpha"], msg["rings"]["fill"]), ("#FFFFFF", 30, "#7DD3FC"))
        self.assertTrue(msg["rings"]["glass"])
        self.assertEqual(len(check_theme({"rings": {"track_alpha": 101, "fill": "blue", "glass": "yes"}})[1]), 3)

    def test_wallpaper_is_cut_to_the_top_screen(self):
        self.theme.set_wallpaper(picture((255, 0, 0), size=(1920, 1080), kind="JPEG"))
        self.assertEqual(len(self.theme.wall_pixels), 400 * 240 * 2)
        self.assertEqual(self.theme.wall_pixels[:2], b"\x00\xf8")   # red
        self.assertTrue(self.theme.wall_id)
        self.assertIn("wallpaper", [key for key, _ in self.theme.choices()])
        self.theme.remove_wallpaper()
        self.assertEqual((self.theme.wall_id, self.theme.wall_pixels), ("", b""))

    def test_not_a_picture(self):
        with self.assertRaises(themes.ThemeError):
            self.theme.set_wallpaper(b"hello")

    def test_match_wallpaper_uses_its_colours(self):
        self.theme.set_wallpaper(picture((40, 60, 160), size=(800, 480)))
        self.theme.save({**themes.DEFAULTS, "theme": "wallpaper"})
        name, colors = self.theme.colors()
        self.assertEqual(name, "Match wallpaper")
        self.assertNotEqual(colors["bg"], themes.PRESETS["dark"]["bg"])

    def test_change_on_disk_is_noticed(self):
        self.assertFalse(self.theme.reload_if_changed())
        self.theme.path.write_text(json.dumps({"theme": "moss"}))
        self.assertTrue(self.theme.reload_if_changed())
        self.assertEqual(self.theme.colors()[0], "Moss")


class DeckLookTests(unittest.TestCase):
    def deck(self, **page):
        raw = {"id": "main", "name": "Main", "grid": "3x2", "buttons": [
            {"slot": 0, "id": "a", "label": "A", "action": {"type": "volume", "change": "up"}}]}
        raw.update(page)
        return parse_deck({"pages": [raw]})

    def test_old_configs_get_icons_from_the_action(self):
        deck, warnings = self.deck()
        msg = deck.for_3ds()
        self.assertEqual(warnings, [])
        self.assertEqual((msg["pages"][0]["icon"], msg["pages"][0]["color"]), ("home", ""))
        self.assertEqual(msg["pages"][0]["buttons"][0]["icon"], "vol-up")
        self.assertEqual(msg["panels"], ["status", "media", "claude", "wallpaper"])

    def test_colours_go_to_the_3ds_as_hex(self):
        deck, _ = self.deck(icon="gamepad", color="blue")
        self.assertEqual(deck.for_3ds()["pages"][0]["color"], "#4C9AFF")

    def test_own_colours_go_as_they_are(self):
        deck, warnings = self.deck(color="#3366ff", buttons=[
            {"slot": 0, "id": "a", "label": "A", "color": "#12ab9C", "action": {"type": "media", "key": "next"}},
            {"slot": 1, "id": "b", "label": "B", "color": "#12ab9", "action": {"type": "media", "key": "next"}}])
        msg = deck.for_3ds()
        self.assertEqual(msg["pages"][0]["color"], "#3366FF")
        self.assertEqual(msg["pages"][0]["buttons"][0]["color"], "#12AB9C")
        self.assertEqual(len(warnings), 1)   # "#12ab9" is one digit short

    def test_media_page_colours(self):
        deck, warnings = parse_deck({"media_colors": {"next": "blue", "output": "#ff3388", "eject": "red",
                                                      "previous": "gold"},
                                     "pages": [{"id": "main", "name": "Main", "buttons": []}]})
        colors = deck.for_3ds()["media_colors"]
        self.assertEqual((colors["next"], colors["output"], colors["previous"]), ("#4C9AFF", "#FF3388", "#5BD17A"))
        self.assertEqual(len(warnings), 2)   # "eject" isn't a button, "gold" isn't a colour

    def test_bad_icon_or_colour_skips_the_button(self):
        deck, warnings = self.deck(buttons=[
            {"slot": 0, "id": "a", "label": "A", "icon": "spaceship", "action": {"type": "media", "key": "next"}},
            {"slot": 1, "id": "b", "label": "B", "color": "gold", "action": {"type": "media", "key": "next"}}])
        self.assertEqual(len(warnings), 2)
        self.assertEqual(deck.pages[0].buttons, {})

    def test_icons_match_the_3ds_pictures(self):
        # The 3DS finds an icon by its place in gfx/iconset.t3s, so the order must match.
        self.assertEqual(len(ICONS), len(set(ICONS)))
        t3s = Path(__file__).resolve().parents[2] / "3ds" / "gfx" / "iconset.t3s"
        if not t3s.exists():
            self.skipTest("no 3ds folder next to the relay")
        lines = [line for line in t3s.read_text().splitlines() if line.startswith("icons/")]
        self.assertEqual(lines, [f"icons/{name.replace('-', '_')}.png" for name in ICONS])
        for line in lines:
            self.assertTrue((t3s.parent / line).exists(), line)

    def test_panels_keep_claude(self):
        deck, warnings = parse_deck({"panels": ["media", "clock", "media"], "pages": [
            {"id": "main", "name": "Main", "buttons": []}]})
        self.assertEqual(deck.panels, ["media", "claude"])
        self.assertEqual(len(warnings), 1)


class RelayThemeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        folder = Path(self.tmp.name)
        self.pairing = Pairing(folder / "paired.json")
        self.theme = ThemeFile(folder / "theme.json")
        self.theme.set_wallpaper(picture((0, 0, 255), size=(400, 240)))
        self.relay = RelayServer("TEST-PC", self.pairing, None, ConfigFile(folder / "config.json"),
                                 FakeActions(), theme=self.theme)
        self.opened = []
        self.relay.open_url = self.opened.append
        self.relay.config_url = "http://localhost:47880"
        self.port = free_port(socket.SOCK_STREAM)
        self.server = await self.relay.start("127.0.0.1", self.port)
        self.web = WebApp(self.relay, free_port(socket.SOCK_STREAM))
        self.web_server = await self.web.start()
        self.writers = []

    async def asyncTearDown(self):
        for writer in self.writers:
            writer.close()
        for server in (self.server, self.web_server):
            server.close()
            await server.wait_closed()
        self.tmp.cleanup()

    async def recv(self, reader):
        return decode(await asyncio.wait_for(reader.readline(), 2))

    async def paired(self):
        """A pretend 3DS: pairs, then reads welcome, deck, the wallpaper and the theme."""
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        self.writers.append(writer)
        writer.write(encode({"t": "pair", "code": self.pairing.code}))
        for kind in ("paired", "welcome", "deck"):
            self.assertEqual((await self.recv(reader))["t"], kind)
        wall = await self.recv(reader)
        self.assertEqual((wall["t"], wall["w"], wall["h"]), ("wallpaper", 400, 240))
        pixels = await asyncio.wait_for(reader.readexactly(wall["bytes"]), 2)
        theme = await self.recv(reader)
        self.assertEqual((theme["t"], theme["wallpaper"]), ("theme", wall["id"]))
        return reader, writer, pixels

    async def test_theme_and_wallpaper_follow_the_deck(self):
        _, _, pixels = await self.paired()
        self.assertEqual(pixels[:2], b"\x1f\x00")   # blue

    async def test_settings_page_steps_the_theme_without_resending_the_picture(self):
        reader, writer, _ = await self.paired()
        writer.write(encode({"t": "setting_next", "name": "theme"}))
        theme = await self.recv(reader)              # straight to the theme: no wallpaper line
        self.assertEqual((theme["t"], theme["name"]), ("theme", "Midnight"))
        writer.write(encode({"t": "setting_next", "name": "colour"}))   # not a setting: ignored
        writer.write(encode({"t": "ping"}))
        self.assertEqual((await self.recv(reader))["t"], "pong")

    async def test_open_config_opens_the_browser(self):
        reader, writer, _ = await self.paired()
        writer.write(encode({"t": "open_config"}))
        result = await self.recv(reader)
        self.assertEqual((result["t"], result["ok"]), ("setting_result", True))
        self.assertEqual(self.opened, ["http://localhost:47880"])

    async def http(self, method, path, body=b"", content_type="application/json"):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.web.port)
        head = [f"{method} {path} HTTP/1.1", f"Host: localhost:{self.web.port}",
                f"Content-Length: {len(body)}", f"Content-Type: {content_type}"]
        if method != "GET":
            head.append("X-Clamshell: 1")
        writer.write(("\r\n".join(head) + "\r\n\r\n").encode() + body)
        answer = await asyncio.wait_for(reader.read(), 5)
        writer.close()
        status, _, content = answer.partition(b"\r\n\r\n")
        return int(status.split()[1]), content

    async def test_config_app_saves_a_theme_and_the_3ds_gets_it(self):
        reader, _, _ = await self.paired()
        status, content = await self.http("GET", "/api/theme")
        data = json.loads(content)
        self.assertEqual((status, data["name"]), (200, "Clamshell Dark"))
        self.assertEqual(len(data["palette"]) > 0, True)
        theme = dict(data["theme"], theme="paper", tiles="outline")
        status, content = await self.http("PUT", "/api/theme", json.dumps(
            {"theme": theme, "version": data["version"]}).encode())
        self.assertEqual(status, 200)
        msg = await self.recv(reader)
        self.assertEqual((msg["name"], msg["tiles"], msg["colors"]["on_accent"]),
                         ("Paper", "outline", "#FFFFFF"))
        # The old version is out of date now.
        status, _ = await self.http("PUT", "/api/theme", json.dumps(
            {"theme": theme, "version": data["version"]}).encode())
        self.assertEqual(status, 409)

    async def test_a_bad_theme_is_not_saved(self):
        _, content = await self.http("GET", "/api/theme")
        data = json.loads(content)
        status, content = await self.http("PUT", "/api/theme", json.dumps(
            {"theme": dict(data["theme"], glass=3), "version": data["version"]}).encode())
        self.assertEqual(status, 400)
        self.assertEqual(len(json.loads(content)["problems"]), 1)

    async def test_new_wallpaper_reaches_the_3ds(self):
        reader, _, _ = await self.paired()
        status, _ = await self.http("PUT", "/api/wallpaper", picture((0, 255, 0), size=(640, 480)), "image/png")
        self.assertEqual(status, 200)
        wall = await self.recv(reader)
        pixels = await asyncio.wait_for(reader.readexactly(wall["bytes"]), 2)
        self.assertEqual(pixels[:2], b"\xe0\x07")   # green
        self.assertEqual((await self.recv(reader))["wallpaper"], wall["id"])
        status, content = await self.http("GET", "/wallpaper.png")
        self.assertEqual((status, content[:4]), (200, b"\x89PNG"))

        status, _ = await self.http("DELETE", "/api/wallpaper")
        self.assertEqual(status, 200)
        self.assertEqual((await self.recv(reader))["wallpaper"], "")

    async def test_wallpaper_must_be_a_picture(self):
        status, _ = await self.http("PUT", "/api/wallpaper", b"not a picture", "image/png")
        self.assertEqual(status, 400)
        status, _ = await self.http("PUT", "/api/wallpaper", b"{}", "application/json")
        self.assertEqual(status, 415)
