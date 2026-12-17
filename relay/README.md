# Relay (Python, Windows)

The PC side of Clamshell. Needs Python 3.12 or newer.

- Install the libraries once: `py -m pip install -r requirements.txt`
- Save your Anthropic API key (optional, needed for chat): `py -m clamshell_relay --set-key`
- Run: `py -m clamshell_relay` (from this folder), or the VS Code task "relay: run".
  The window shows a 6-digit pairing code; type it on the 3DS the first time it connects.
- Test without a 3DS: `py tools/fake_3ds.py --code 123456`, then `py tools/fake_3ds.py --ask "Hi"`.
- Unit tests: `py -m unittest discover -v tests`, or the task "relay: test".
- Other options: `--model`, `--forget-key`, `--unpair-all` (see `py -m clamshell_relay --help`).

Ports: TCP 47800 (the 3DS connects here), UDP 47801 (discovery).
Paired 3DS consoles are saved in `%APPDATA%\Clamshell\paired.json` (token hashes only).