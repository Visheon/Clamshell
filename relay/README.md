# Relay (Python, Windows)

The PC side of Clamshell. Needs Python 3.12 or newer; milestone 2 uses only the standard library.

- Run: `py -m clamshell_relay` (from this folder), or the VS Code task "relay: run".
- Test without a 3DS: `py tools/fake_3ds.py` while the relay runs.
- Unit tests: `py -m unittest discover -v tests`, or the task "relay: test".

Ports: TCP 47800 (the 3DS connects here), UDP 47801 (discovery).
