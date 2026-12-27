# Relay (Python, Windows)

The PC side of Clamshell. Needs Python 3.12 or newer.

- Install the libraries once: `py -m pip install -r requirements.txt`
- Save your Anthropic API key (optional, needed for chat) in the config app, under **Claude and web**,
  or with `py -m clamshell_relay --set-key`.
- Run: `py -m clamshell_relay` (from this folder), or the VS Code task "relay: run".
  The window shows a 6-digit pairing code; type it on the 3DS the first time it connects.
- Set it up in the browser: the config app is at http://localhost:47880 while the relay runs
  (`--open` opens it for you).
- Test without a 3DS: `py tools/fake_3ds.py --code 123456`, then `py tools/fake_3ds.py --ask "Hi"`,
  `py tools/fake_3ds.py --press main:0` to tap the first deck button, or
  `py tools/fake_3ds.py --say hello.wav` to send a recording (16-bit mono WAV) as voice, or
  `py tools/fake_3ds.py --stats 10` to print the Status panel's numbers for 10 seconds,
  `py tools/fake_3ds.py --key x` to press X, or `py tools/fake_3ds.py --watch 60` to print every
  deck the relay sends for a minute (save in the config app and watch it arrive),
  `py tools/fake_3ds.py --media 10` to print what's playing (and save its album art), or
  `py tools/fake_3ds.py --media-key output` to tap the Media page's Output button.
- Unit tests: `py -m unittest discover -v tests`, or the task "relay: test".
  [tests/README.md](tests/README.md) says what they check.
- Other options: `--model`, `--whisper-model`, `--no-voice`, `--sensors-url`, `--no-sensors`,
  `--web-port`, `--open`, `--tray`, `--background`, `--forget-key`, `--unpair-all`
  (see `py -m clamshell_relay --help`).

Ports: TCP 47800 (the 3DS connects here), UDP 47801 (discovery).
Paired 3DS consoles are saved in `%APPDATA%\Clamshell\paired.json` (token hashes only).

## Clamshell.exe

`pyinstaller --noconfirm clamshell.spec` (after `pip install -r requirements-build.txt`) makes
`dist\Clamshell`, a folder with `Clamshell.exe`, Python and every library inside. It's the same relay
with three differences:

- **No window.** An icon by the clock has the pairing code, Open config app, Start with Windows, Open
  the log, and Quit. `py -m clamshell_relay --tray` does the same from the source.
- **The log** goes to `%APPDATA%\Clamshell\relay.log`. At 1 MB it moves to `relay.log.1`.
- **Starting it** opens the config app, which shows the setup steps until a 3DS is paired. Starting it
  a second time only opens the page. With `--background`, which "Start with Windows" uses, nothing opens.

"Start with Windows" is one value, `Clamshell`, under
`HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run`. If you move the folder, turn it off
and on again.

## Config app

Open http://localhost:47880 in a browser while the relay runs (or tap the gear on the 3DS's
bottom bar, then **Open config app on PC**). It edits `config.json` and `theme.json` for you:

- **Deck:** a pill per page (its icon, colour and how full it is), a preview of both 3DS screens
  in your theme, and an inspector on the right. Click a tile to change its name, icon (176 to pick
  from, in groups, with a search box), colour (18 swatches, any colour from the rainbow swatch, or "Follow theme" for the theme's accent), what it does, "Claude may press
  this", "Ask on the 3DS first" and its description. Click + to add one. Click the page you're on
  to change the page's name, icon, colour and grid, move it or delete it. Drag a tile onto
  another slot to swap them, or onto a page pill to move it to that page.
- **Top screen:** which panels L and R go through (Status, Media, Claude, Wallpaper) and in what
  order, and the Status panel's style: Cards, Rings or Minimal.
- **Wallpaper:** a preview of both screens, the picture (any photo; it goes to the 3DS at once),
  the colours found in it and "Match wallpaper", how dark it is, how see-through the cards are over
  it, and whether it shows on the bottom screen too.
- **3DS keys:** give X, Y, SELECT, D-pad up or D-pad down a job (see below).
- **Claude and web:** the Anthropic API key (checked with Anthropic, then kept in Windows Credential
  Manager), home town, units, and whether Claude may search the web.
- **Pairing:** the pairing code, a button for a new one, and every paired 3DS (green when
  connected) with an Unpair button. An unpaired 3DS is disconnected at once.
- **Themes:** a preview of both screens, the theme (Clamshell Dark, Midnight, Moss, Liquid Glass, Paper, Match
  wallpaper, My colours, or one you saved), "Make your own" (start from the theme on now, change
  any of its 9 colours, "Save as my theme"), your saved themes (Edit, Export, Delete, or the x on
  a card), importing a
  theme file, the tile style (Badge, Tinted, Solid, Outline), and the finish: Flat, or Liquid glass
  (see-through cards and tiles with a light edge over a glowing background or your wallpaper; the
  3DS can't blur, so it's see-through rather than frosted). The Liquid Glass theme always has it.
  Rings: the colour and opacity of the empty part, the filling part (each reading's own colour,
  or one for all), and the inside (a colour and opacity; 0 is clear).
- **Top screen** also sets the colours of the Media page's six buttons.
- On the Deck, Themes and Wallpaper tabs the 3DS preview stays on screen while the options scroll.
- **Settings** (the gear, top right): the sound outputs the Output button switches between (see the end of this file).

**Save** (or Ctrl+S) sends the changed files to the relay, which checks them with the same rules it uses
at start-up. If anything is wrong, nothing is saved and the page lists the problems. Otherwise the
old file is kept as `config.json.bak`, the new one is written, and every connected 3DS gets the new
deck straight away. If `config.json` was changed some other way since the page loaded it (in
Notepad, or another tab), the save is refused rather than overwriting that change.

Only this PC can open it: it listens on 127.0.0.1, answers only to the names `localhost` and
`127.0.0.1`, and only takes changes that carry the page's own `X-Clamshell` header, so another
website open in your browser can't change your deck.

## 3DS keys

`"keys"` in `config.json` gives some 3DS keys a job: pressing a deck button (by its `id`), or
`"type"` (type a question) or `"new_chat"`, which the 3DS does itself.

```json
"keys": {"x": "play-pause", "y": "type", "select": "task-manager"}
```

- Keys you can change: `x`, `y`, `select`, `up`, `down` (the D-pad). A, B, L, R, START and the
  D-pad's left and right keep their jobs.
- Without `"keys"`, Y types a question, as before.
- While D-pad up and down have no job they scroll the Claude chat; the Circle Pad always does.
- The 3DS lists the jobs on its Settings page (`X Play / Pause   Y ask   < > pages`).
- A key press works like a tap: the 3DS sends `{"t": "key", "key": "x"}` and the relay looks the
  button up in its own config, runs it, and answers with `action_result`.

## Deck buttons

The buttons live in `%APPDATA%\Clamshell\config.json`. The relay writes a starter deck there the
first time it runs. Edit and save it while the relay runs and the 3DS updates within a few seconds.
The 3DS only sends "page and slot", so the relay can only ever run what this file lists.

| `type` | Fields | Example |
| --- | --- | --- |
| `launch` | `target` (exe, shortcut or app link), optional `args` | `{"type": "launch", "target": "spotify:"}` |
| `website` | `url` (http or https only) | `{"type": "website", "url": "https://github.com"}` |
| `hotkey` | `keys`, 1 to 4 keys joined with `+` | `{"type": "hotkey", "keys": "ctrl+shift+m"}` |
| `media` | `key`: `play_pause`, `next`, `previous`, `stop` | `{"type": "media", "key": "next"}` |
| `volume` | `change`: `up`, `down`, `mute`; optional `step` (2 to 20, percent) | `{"type": "volume", "change": "up", "step": 6}` |
| `page` | `page`: another page's `id` | `{"type": "page", "page": "media"}` |

Each page has an `id`, a `name` and a `grid` (`3x2`, `3x3` or `4x3`). Each button has a `slot`
(counted from 0, left to right, then top to bottom), a unique `id`, a `label` and an `action`.

## Claude presses buttons

Ask Claude for something a button does ("open Spotify and pause the music") and it presses it.

- `"claude_allowed": true` lets Claude press a button. Without it, only you can. Page buttons are never offered.
- `"description"` tells Claude what the button does, so write it the way you would ask for it.
- `"ask_first"` shows a confirm card on the 3DS first: A runs, B cancels, 20 seconds with no answer cancels.
  It is on by default for `launch` and `hotkey` buttons; set `"ask_first": false` to skip the card.
- The relay checks every button Claude names against this file again before running it.
- Every tap, every press Claude asks for and every confirm or cancel goes in
  `%APPDATA%\Clamshell\actions.log`, one JSON line each.

## Voice

Hold A on the 3DS and talk; let go to send. The 3DS streams the microphone to the relay,
which turns it into text with [faster-whisper](https://github.com/SYSTRAN/faster-whisper) on
this PC (nothing is uploaded), shows the text on the 3DS, then asks Claude as if you had typed it.

- The speech model (`base.en`, about 150 MB) downloads into `%APPDATA%\Clamshell\whisper` the
  first time you hold A, so that first answer takes a while.
- To save memory, the model only loads when you press A (it's ready by the time you let go) and is
  freed again after 5 minutes without talking.
- If it mishears you, try a bigger model: `py -m clamshell_relay --whisper-model small.en`.
- Your button labels are passed to the model as a hint, so names like "Spotify" come out right.
- B cancels a recording. Recordings stop by themselves after 15 seconds.
- `--no-voice` turns voice off (the relay then starts without loading the model).
- Test voice without a 3DS: make a WAV with Windows' own speech voice in PowerShell, then send it:

  ```
  Add-Type -AssemblyName System.Speech
  $s = New-Object System.Speech.Synthesis.SpeechSynthesizer
  $f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo 16000, Sixteen, Mono
  $s.SetOutputToWaveFile("$PWD\hello.wav", $f); $s.Speak("Open Spotify and pause the music"); $s.Dispose()
  py tools/fake_3ds.py --say hello.wav
  ```
- On the wire: `voice_start {rate}`, then `voice_data {bytes: N}` lines each followed by N raw
  bytes of 16-bit mono audio, then `voice_end` (or `voice_cancel`). The relay answers
  `voice_status`, then `voice_text` or `voice_error`, then the usual chat messages.

## Status panel

Press L or R on the 3DS to switch the top screen between PC status and Claude. While the status
panel shows, the relay sends a reading every 1.5 seconds; when nothing shows it, it reads nothing.

- CPU use comes from the same Windows counter as Task Manager (`% Processor Utility`), so the two match.
- Memory, network (all adapters added up, in bits per second like Task Manager), disks (the first three
  fixed drives) and PC uptime come from [psutil](https://github.com/giampaolo/psutil).
- Temperatures and the GPU come from [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor),
  because Windows has no simple way to read them:
  1. Download the latest release, unzip it anywhere and run `LibreHardwareMonitor.exe` as administrator
     (it needs admin rights to read the CPU's temperature sensor).
  2. Turn on **Options > Remote Web Server > Run** (port 8085). Check it works at
     http://localhost:8085/data.json in a browser.
  3. Optional: **Options > Start Minimized**, **Minimize To Tray** and **Run On Windows Startup**, so it's always there.

  Without it, the CPU tile has no temperature and the GPU tile says so; everything else works.
  The relay looks for it again every 15 seconds, so you can start it while the relay runs.
- A different port or PC: `--sensors-url http://localhost:8086/data.json`. `--no-sensors` stops looking.
- On the wire: the 3DS sends `stats_watch {on: true}` when the panel shows and `{on: false}` when it
  leaves. The relay answers with `stats` messages: `cpu {use, temp, name}`, `gpu {use, temp, name}`
  or null, `ram {used, total}` in GB, `net {up, down}` in bytes per second, `disks [{name, used, total}]`
  in GB, `uptime` in seconds and `sensors` (whether LibreHardwareMonitor answered).
## Web search and weather

Ask about anything current ("who won the match last night", "is the Co-op open on Sunday") and
Claude searches the web; ask "what's the weather" or "weather in Paris this weekend" and it checks
[Open-Meteo](https://open-meteo.com) (free, no key, no account). Three settings sit next to
`"pages"` at the top of `config.json`:

```json
{
  "location": "Leeds",
  "units": "metric",
  "web": true,
  "pages": [ ... ]
}
```

- `location`: your home town, used when you don't name a place, and to make search results local.
  It stays on the PC; the 3DS never sees it. Add a country or county if the name is common
  (`"Newport, Wales"`). Leave it empty and Claude asks which place you mean.
- `units`: `metric` (C, km/h) or `imperial` (F, mph).
- `web`: `false` turns web search and page reading off. Weather still works.
- While Claude searches, the 3DS shows what it is looking up ("Searching: leeds united score"),
  and the websites the answer came from are listed under it.
- Guardrails: at most 3 searches and 2 page reads per question; search results and pages are
  treated as information, never as instructions; and if an answer used the web, every button
  Claude wants to press shows the confirm card first (with "after a web search" on it), even
  buttons with `"ask_first": false`. The relay still checks every button id.
- Cost: web search is $10 per 1,000 searches plus the tokens the results use, billed to your
  Anthropic API key. Reading a page costs only the tokens. Weather is free.
- If your Anthropic organisation has web search switched off in the Claude Console, the 3DS says
  so; turn it on there, or set `"web": false`.
- On the wire: `chat_status` can now be `{state: "working", text: "Searching: ..."}`, `chat_reply`
  can carry `sources: ["bbc.co.uk"]`, and `confirm_request` carries `web: true` after a web search.

## Media panel and outputs

The Media panel (L / R on the 3DS) shows what's playing on the PC: the song, artist, album art,
how far in it is, the app playing it, and which output the sound goes to. While it shows, the
bottom screen is the Media page: Previous, Play / Pause, Next, Volume - / +, and Output.
D-pad left and right skip tracks there too.

- The song comes from the Windows media controls (the box that pops up next to the volume slider),
  through the [winrt](https://github.com/pywinrt/pywinrt) packages. Spotify, browsers, Media Player and
  most other players fill those in, so it needs no Spotify account or API key.
- Album art is shrunk to 128 x 128 pixels on the PC (with [Pillow](https://python-pillow.org)) and
  sent once per song, as 16-bit RGB565 pixels the 3DS's GPU draws as they are.
- **Output** moves the sound to the next output in your list. Pick the list in the config app's
  Settings, under **Media and sound** (2 to 4 outputs, in order), or write it in `config.json` next to `"pages"`:

  ```json
  "outputs": ["Speakers (Realtek(R) Audio)", "Headphones (USB Audio)"]
  ```

  A name matches an output with exactly that name, or else the first one that contains it, so
  `"Headphones"` is enough. Outputs that aren't plugged in are skipped. A deck button can do the
  same: pick **Switch audio output** as what it does (Claude can press it too, if you let it).
- Windows has no official way to change the default output, so this uses IPolicyConfig, the
  interface the Sound settings page itself uses, through [pycaw](https://github.com/AndreMiras/pycaw).
  It sets the output for music, games and calls at once.
- Without the Windows packages (`py -m pip install -r requirements.txt`) the relay still runs: the
  panel says nothing is playing, and Output says switching is off.
- On the wire: the 3DS sends `media_watch {on}` like `stats_watch`, and `media_key {key}` with one of
  `previous`, `play_pause`, `next`, `volume_down`, `volume_up`, `output`. The relay answers a key with
  `media_result {key, ok, text}`, and sends `media {app, title, artist, album, playing, position,
  duration, art, output, volume, muted}` every second while the panel shows (and 0.3 s after a key).
  New album art comes first as `media_art {id, w, h, bytes}`, followed straight away by that many
  bytes of pixels, top row first, 2 bytes each, low byte first.

## Look: icons, colours, themes and the wallpaper

Every page and button in `config.json` can have an `"icon"` and a `"color"`:

```json
{"id": "main", "name": "Main", "icon": "home", "color": "orange", "buttons": [
  {"slot": 0, "id": "spotify", "label": "Spotify", "icon": "music", "color": "green", ...}]}
```

- Icons: 176 names, listed in groups as `ICON_GROUPS` in `clamshell_relay/config.py` (music,
  play, mic-off, gamepad, monitor, rocket, ...). They are [Lucide](https://lucide.dev) icons, ISC
  licence (`3ds/gfx/icons/LICENSE-lucide.txt`). Without one a button gets one from what it does.
- Colours: orange, amber, yellow, lime, green, teal, cyan, sky, blue, indigo, purple, fuchsia, pink,
  rose, red, brown, slate, white, or any colour as "#RRGGBB". Without one it follows the theme's
  accent colour.
- `"panels": ["status", "media", "claude", "wallpaper"]` is the top screen's L / R order. Claude
  is always kept, because A brings it up.
- `"media_colors": {"previous": "green", "next": "#FF3388", ...}` colours the Media page's buttons
  (previous, play_pause, next, volume_down, volume_up, output). Missing ones keep their default.

The rest of the look is in `%APPDATA%\Clamshell\theme.json`, which the config app's Themes and Wallpaper tabs write:

```json
{"theme": "midnight", "tiles": "badge", "status": "cards", "glass": 65, "darken": 20,
 "wallpaper_bottom": false, "custom": {"bg": "#12151C", ...}, "saved": [{"id": "my-sunset", ...}]}
```

- `theme`: `dark`, `midnight`, `moss`, `paper`, `wallpaper` (colours taken from the picture),
  `custom` (the colours in `custom`) or the id of a saved theme. A theme has 9 colours: bg (top
  screen background), bottom (bottom screen background), surface, line, text, muted, accent, bar
  and bar_text (the bottom bar's icons and text). Older files without bottom or bar_text use bg
  and muted for them.
- `finish`: `flat` or `glass` (see-through cards with a light edge; the `glass` theme always has it).
- `rings`: `{"track": "", "track_alpha": 100, "fill": "", "centre": "", "centre_alpha": 0}`. A
  colour of `""` means the theme's (line for the track, each reading's colour for the fill,
  surface for the centre); the alphas are 0 to 100.
- `tiles`: `badge`, `tinted`, `solid` or `outline`. `status`: `cards`, `rings` or `minimal`.
- `glass`: how solid cards are over the wallpaper (40, 65, 85 or 100). `darken`: 0 to 60, the
  percent of black over the wallpaper.
- The wallpaper is `wallpaper.png` next to it, cut to the top screen's 400 x 240 by the relay when
  you choose a picture in the config app. The bottom screen shows its middle 320 pixels.
- The 3DS's own Settings page (the gear on its bottom bar) can open the config app on the PC and
  step through the themes, tile styles and Status styles. Those changes go into `theme.json` too,
  so every 3DS and the config app follow.
- On the wire: after the deck the relay sends `theme {name, colors, tiles, status, glass, darken,
  wallpaper, wallpaper_bottom}`, with every colour as `"#RRGGBB"`. A new wallpaper comes first as
  `wallpaper {id, w, h, bytes}` and 192,000 bytes of RGB565 pixels, like album art. The 3DS sends
  `open_config` and `setting_next {name}` (`theme`, `tiles` or `status`); the relay answers
  `open_config` with `setting_result {ok, text}` and a step with a new `theme` for every 3DS.
