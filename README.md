<p align="center">
  <img src="docs/images/clam-icon.png" alt="The Clamshell icon: an open orange clam that is also a 3DS" width="220">
</p>

# Clamshell

A handheld remote for your Windows PC, running on a homebrewed Nintendo 3DS: a touchscreen stream
deck, live PC status and media controls, and a voice assistant (Claude) that can press the buttons for you.

![The config app: a preview of both 3DS screens on the left, a button's settings on the right](docs/images/config-app.png)

- **Deck:** pages of buttons that open apps and websites, press hotkeys, control media and volume,
  and switch sound outputs.
- **Claude:** hold A and talk, and Claude answers or presses the buttons for you.
- **Top screen:** PC status (processor, graphics, memory, network, disks), what's playing with its
  album art, the chat, or your wallpaper.
- **Config app:** set up the deck, icons, colours, themes and wallpaper in your browser. The 3DS
  updates when you press Save.

## Talk to Claude

Hold A and say what you want, like "open Spotify and turn it up", or press Y to type it. The chat shows
what the PC heard, each button Claude pressed and the answer.

<p align="center">
  <img src="docs/images/claude-chat.png" alt="A chat on the 3DS: Claude opens Spotify, turns the volume up and says to take a coat" width="480">
</p>

- Claude can press only the buttons you allow, and asks on the 3DS first for the ones you choose.
- It answers other questions too, with web search and the weather.

## Install it

You need a 3DS with custom firmware, such as Luma3DS, and a Windows PC on the same network. (It's built
and tested with an original 3DS and Windows 11.)

**On the PC**

1. Download `Clamshell-windows.zip` from [Releases](https://github.com/Visheon/Clamshell/releases/latest)
   and unzip it somewhere it can stay, like `Documents\Clamshell`.
2. Run `Clamshell.exe`. Windows may say it doesn't know the app, because it isn't signed: click
   **More info**, then **Run anyway**.
3. If the firewall asks, allow **private networks**. That's how the 3DS reaches it.
4. Your browser opens the setup page, with a pairing code. Clamshell itself lives by the clock,
   maybe behind the ^ arrow.

**On the 3DS**

1. Copy `clamshell.cia` from the same Releases page to the SD card, and install it with FBI
   (**SD**, pick the file, **Install and delete CIA**). Clamshell is then on the Home Menu.
   Or put `clamshell.3dsx` in the card's `3ds` folder and start it from the Homebrew Launcher.
2. Open Clamshell. It finds the PC by itself. Press A and type the code.

**Claude (optional).** Paste an [Anthropic API key](https://platform.claude.com/settings/keys) in the setup
page. Without one, everything except chat and voice works. Anthropic charges for what you use.

**If the 3DS can't find the PC:** check that both are on the same network (not a guest network), and that
Clamshell is allowed on private networks in Windows Security > Firewall > Allow an app.

## Controls

| Key | What it does |
| --- | --- |
| Touch | Press a deck button; tap the bar's icons to change page; the gear opens Settings |
| A (hold) | Talk to Claude; let go to send |
| B | Cancel, or go back |
| L / R | Change what the top screen shows |
| D-pad left / right | Previous or next deck page |
| X, Y, SELECT, D-pad up / down | Yours to choose in the config app (Y types a question at first) |
| Circle Pad | Scroll the chat |
| START | Exit |

## How it works

```mermaid
flowchart LR
  subgraph DS["Nintendo 3DS (C, libctru, citro2d)"]
    app["Clamshell app"]
  end
  subgraph PC["Windows PC (Python, asyncio)"]
    relay["Relay"]
    web["Config app<br>localhost only"]
    win["Apps, keys, media,<br>sound, sensors"]
    whisper["Speech to text<br>on the PC"]
  end
  claude["Claude API"]
  app <-->|"Wi-Fi: JSON lines over TCP,<br>raw bytes for voice and pictures"| relay
  web <--> relay
  relay --> win
  relay --> whisper
  relay <-->|HTTPS| claude
```

The 3DS is too old for today's HTTPS, so it only ever talks to the relay on your PC. The relay holds
the API key, runs the actions and turns your voice into text without uploading it.

**Safety**

- A 3DS has to be paired with a 6-digit code. Five wrong codes lock pairing for a while.
- The 3DS and Claude can only name a button. What a button does is looked up in the PC's own
  `config.json`, so neither can run anything that isn't there.
- If an answer used the web, every button press waits for A on the 3DS, so a web page can't talk
  Claude into pressing something.
- The config app listens on this PC only. The API key is kept in Windows Credential Manager.
- The link to the 3DS isn't encrypted, so use Clamshell on a network you trust.

## Build it yourself

| Folder | What's in it |
| --- | --- |
| `3ds/` | The 3DS app, in C |
| `relay/` | The Windows relay and config app, in Python: [relay/README.md](relay/README.md) has every setting |
| `relay/tests/` | 222 automated tests: [relay/tests/README.md](relay/tests/README.md) says what each one checks |
| `docs/` | Pictures and the icon's source |

**The 3DS app** needs [devkitPro](https://devkitpro.org/wiki/Getting_Started) with `3ds-dev` and
`3ds-jansson`. In VS Code `Ctrl+Shift+B` builds, and the task "3ds: send to 3DS (3dslink)" sends it to the
Homebrew Launcher (press Y there first). From the devkitPro shell:

```
cd 3ds
make          # clamshell.3dsx
make cia      # clamshell.cia
```

`make cia` also needs `makerom.exe` from [Project_CTR](https://github.com/3DSGuy/Project_CTR/releases) in
`3ds/tools`.

**The relay** needs Python 3.12 or newer:

```
cd relay
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements-build.txt
python -m clamshell_relay                     # run it from the source
python -m unittest discover tests             # run the tests
pyinstaller --noconfirm clamshell.spec        # dist\Clamshell\Clamshell.exe
```

## Licence and credits

[MIT](LICENSE). The icons on the buttons are from [Lucide](https://lucide.dev) (ISC licence,
`3ds/gfx/icons/LICENSE-lucide.txt`). Built with [devkitPro](https://devkitpro.org),
[faster-whisper](https://github.com/SYSTRAN/faster-whisper), [psutil](https://github.com/giampaolo/psutil),
[pycaw](https://github.com/AndreMiras/pycaw), [pywinrt](https://github.com/pywinrt/pywinrt),
[pystray](https://github.com/moses-palmer/pystray) and [PyInstaller](https://pyinstaller.org). Weather from
[Open-Meteo](https://open-meteo.com).

Not affiliated with Nintendo or Anthropic.
