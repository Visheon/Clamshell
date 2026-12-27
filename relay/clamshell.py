"""What PyInstaller turns into Clamshell.exe. The same as `py -m clamshell_relay --tray`."""

from clamshell_relay.__main__ import run

if __name__ == "__main__":
    run()
