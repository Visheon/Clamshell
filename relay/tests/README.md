# Disclaimer!

The tests for this software have been created by Claude Opus 5.5, running a feedback loop on its own tests to thoroughly ensure the code is robust. This is why the unit tests are incredibly detailed, beyond what a human would usually require.

# What the tests check

222 tests cover the relay: the Windows half of Clamshell. They need no 3DS, no API key, no internet
and no Windows features, and the whole lot takes a few seconds. They never touch your real deck,
paired consoles, API key or sound outputs: every file they write goes in a temporary folder.

## Run them

From the `relay` folder, with the venv on (`.venv\Scripts\activate`):

```
python -m unittest discover tests                             all of them
python -m unittest discover -v tests                          with every test's name
python -m unittest discover -v -k pairing tests               only names with "pairing" in them
python -m unittest discover -v -p test_theme.py tests         only one file
```

In VS Code: **Run Task > relay: test**. `OK` at the end means they all passed. Lines like
"5 wrong codes: pairing locked" or "no internet" in between are normal: the tests cause those
problems on purpose to see that the relay copes.

## How they work

- **Unit tests** call one function and check its answer: does `ctrl+shift+m` turn into the right key codes?
- **End-to-end tests** (`test_relay.py`, `test_webapp.py`, part of `test_theme.py`) start a real relay
  on a spare port and talk to it over a real network connection, the way a 3DS or a browser would.
- **Fakes** stand in for whatever a test can't use: `FakeChat` for Claude, `FakeActions` for launching
  apps, `FakeAudio` for the sound outputs, `FakeRegistry` for the Windows registry, and so on. A fake
  writes down what it was asked to do, and the test checks that list. So "tapping a button launches
  Spotify" is tested without Spotify opening.

## What each file checks

### `test_relay.py` (62 tests): the link between the 3DS and the PC

A pretend 3DS connects to a real relay.

- **Link:** ping gets a pong, rubbish on the line is ignored, and a search on the network is answered
  with the PC's name and port. When the relay stops, it hangs up on every 3DS.
- **Pairing:** the right code pairs, and the saved token works after reconnecting. A wrong code or a
  made-up token is refused. Before pairing, chat, button presses, voice, PC stats and media keys are
  all ignored. Unpairing a 3DS disconnects it.
- **Chat:** an answer comes back, earlier messages are remembered, "new chat" forgets them, and an
  error reaches the 3DS as text.
- **Deck:** it arrives straight after the welcome, a tap runs the action in `config.json`, page buttons
  switch pages, 3DS keys press their button, a failed action is reported, and saving `config.json`
  sends the new deck at once. A press on an empty slot runs nothing.
- **Claude pressing buttons:** it is offered only the buttons you allowed. "Ask first" buttons wait for
  A, B cancels them, no answer cancels them, and an answer to an old card doesn't count. The relay
  checks every button id again, so a made-up one never runs. Every press goes in the log.
- **Voice:** a recording becomes text and goes to Claude. Too short, silent, cancelled and endless
  recordings are handled. The speech model loads when A is held and is checked for unloading later.
- **PC status:** readings come only while the panel is on screen.
- **Web search and weather:** after a web answer every press needs A, whatever the button says.
  The weather uses your home town and units, or the place you name.
- **Media:** the song comes with its album art once per song, the Media page's buttons run, and
  Output switches between your sound outputs.

### `test_webapp.py` (21 tests): the config app's web server

- **Safety:** only the page's own files are served, other host names are refused, and a change needs
  the page's own header and address, so another website can't edit your deck. Broken requests get an
  error instead of crashing it.
- **Saving:** a good config is saved and reaches the 3DS at once, a config with mistakes is not saved
  and lists them, and saving over a newer file is refused.
- **Pairing tab:** it shows the code, makes a new one, and unpairs.
- **Sound outputs:** the list says which one plays now, and says why when there is no list.
- **First run:** a good API key turns chat on and is never sent back to the page, a bad one is not
  saved, removing it turns chat off, the setup steps show until a 3DS is paired, "Start with Windows"
  works only in the built app, and a second copy of Clamshell notices the first.

### `test_theme.py` (28 tests): themes, colours, icons and the wallpaper

- Text on the accent colour is readable, and "Match wallpaper" makes a dark theme with a bright accent.
- Wrong values in `theme.json` fall back to the defaults and are listed.
- Stepping through themes goes round and saves. Liquid Glass, the extra colours and the rings are kept.
- A wallpaper is cut to 400 x 240, and a file that isn't a picture is refused.
- Icons and colours reach the 3DS, buttons from older configs get an icon, and the icon list matches
  the pictures in `3ds/gfx` in the same order. (The 3DS finds icons by their place in that list.)
- End to end: the theme and wallpaper follow the deck, the 3DS's Settings page steps the theme without
  sending the picture again, and the config app's changes reach the 3DS.

### `test_config.py` (21 tests): reading `config.json`

- The starter deck is valid. What goes to the 3DS never includes what the buttons do.
- Bad buttons, pages, keys, outputs and settings are skipped with a warning instead of breaking the deck.
- Claude may press only the buttons that allow it, and never page buttons. "Ask first" has the right defaults.
- A missing file gets the starter deck, a change is picked up, a broken file keeps the old deck, and
  saving keeps a backup.

### `test_claude.py` (19 tests): talking to Claude

- Markdown and emoji are taken out for the 3DS's font, and long answers are cut and marked.
- The button tool lists only allowed ids, there is no tool without buttons, and the number of rounds is limited.
- Web search and weather are offered only when they're on, a paused search is carried on but not
  forever, sources are listed, and a press after a search is flagged. An unknown tool is never run.

### `test_voice.py` (12 tests): speech to text

- The 3DS's sound bytes turn into the numbers the model wants: the right rate, centred, and louder if
  quiet, with silence left alone.
- The pieces of text are joined, button names go along as a hint, and the model is freed after a quiet
  spell but never while it's working. A model that can't load gives a readable error.

### `test_media.py` (10 tests): what's playing

- Windows' ids turn into names ("Spotify"), the song's position moves on while it plays, never past
  the end, and album art becomes 128 x 128 pixels in the 3DS's format, cropped and not squashed.

### `test_actions.py` (9 tests): what a button does

- Hotkeys turn into key codes, and wrong ones are refused. Only http and https websites are allowed.
- Launch, website, hotkey, media and volume each make the right Windows call, and an error is passed on.
- The structure sent to Windows for key presses has exactly the size Windows expects.

### `test_audio.py` (8 tests): the Output button

- It goes round your list in order, skips what's unplugged, matches names in full or in part, and says
  what's wrong when it can't switch.

### `test_weather.py` (8 tests): the weather

- A report has now and three days, in Celsius or Fahrenheit. "Paris, Texas" is not Paris, France. Places
  are remembered, and an unknown place, an empty name or no internet gives a clear error.

### `test_stats.py` (7 tests): the Status panel's numbers

- Temperatures and the graphics card are found in LibreHardwareMonitor's data, old format and new.
- Every tile gets a value, network speed is bytes over time, and a missing LibreHardwareMonitor is
  tried again later and not every time.

### `test_pairing.py` (6 tests): codes and tokens

- Codes have six digits and work once. Tokens survive a restart but only a hash is stored. Five wrong
  codes lock pairing for a while. "Unpair all" works.

### `test_tray.py` (5 tests): running without a window

- The menu says how many consoles are connected, Quit really ends the relay, and Pairing code opens
  the right tab.
- The log goes to a file, and nothing crashes when there's no window to print to.

### `test_startup.py` (4 tests): start with Windows, and the version

- Turning it on and off writes and removes one registry value (a pretend registry here), and a copy of
  the app that has moved counts as off.
- The relay and the 3DS app have the same version number.

### `test_actionlog.py` (2 tests): the log of button presses

- One line per event, and a big log is moved aside.

## What they don't check

Some things only show on real hardware, so try these by hand before a release:

- The whole 3DS app: drawing, touch, the microphone, sleep and wake.
- The real Windows calls: key presses, sound outputs, what's playing, the tray icon.
- Real answers from Claude, and the real speech model.

`tools/fake_3ds.py` helps with the middle ground: it talks to the relay you really run.

## Adding one

Put a method that starts with `test_` in the right class, named for what should happen
(`test_wrong_code_is_refused`). If it fails, the name alone should say what broke.
