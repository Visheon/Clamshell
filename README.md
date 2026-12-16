# Clamshell

A handheld remote for your Windows PC, running on a homebrewed 3DS: a touchscreen
stream deck, switchable status panels, and a voice-driven Claude assistant.

- `3ds/`: the 3DS app (C, libctru + citro2d, devkitPro)
- `relay/`: the Windows relay (Python), from milestone 2
- `docs/`: design notes and setup guides

## Build the 3DS app

Needs devkitPro with the 3DS packages. In VS Code: `Ctrl+Shift+B` builds,
and the task "3ds: send to 3DS (3dslink)" sends it to the Homebrew Launcher
(press Y there first). From the devkitPro MSYS2 shell: `cd 3ds && make`.
