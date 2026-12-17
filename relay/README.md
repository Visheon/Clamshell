# Relay (Python, Windows)

The PC side of Clamshell. Needs Python 3.12 or newer.

- Install the libraries once: `py -m pip install -r requirements.txt`
- Save your Anthropic API key (optional, needed for chat): `py -m clamshell_relay --set-key`
- Run: `py -m clamshell_relay` (from this folder), or the VS Code task "relay: run".
  The window shows a 6-digit pairing code; type it on the 3DS the first time it connects.
- Test without a 3DS: `py tools/fake_3ds.py --code 123456`, then `py tools/fake_3ds.py --ask "Hi"`
  or `py tools/fake_3ds.py --press main:0` to tap the first deck button.
- Unit tests: `py -m unittest discover -v tests`, or the task "relay: test".
- Other options: `--model`, `--forget-key`, `--unpair-all` (see `py -m clamshell_relay --help`).

Ports: TCP 47800 (the 3DS connects here), UDP 47801 (discovery).
Paired 3DS consoles are saved in `%APPDATA%\Clamshell\paired.json` (token hashes only).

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