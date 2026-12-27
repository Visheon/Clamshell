# PyInstaller recipe for the Windows app. From the relay folder, with the venv on:
#
#     pyinstaller --noconfirm clamshell.spec
#
# It makes dist/Clamshell, a folder with Clamshell.exe and everything it needs
# (Python too), so the PC it runs on needs nothing installed.
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

# Files that aren't Python code have to be listed, or they get left out:
# the config app's page, and the small model faster-whisper uses to skip silence.
datas = [("clamshell_relay/web", "clamshell_relay/web")]
datas += collect_data_files("faster_whisper")

# PyInstaller follows the imports it can see. These are loaded in ways it can't.
hiddenimports = []
if sys.platform == "win32":
    hiddenimports += collect_submodules("winrt") + collect_submodules("pycaw")
    hiddenimports += ["comtypes.stream", "pystray._win32"]

a = Analysis(
    ["clamshell.py"],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "matplotlib", "torch"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    exclude_binaries=True,   # one folder, not one file: it starts much faster
    name="Clamshell",
    icon="clamshell_relay/web/icon.ico",
    console=False,           # no black window; the tray icon is how you see it's on
    upx=False,               # squeezed files make virus scanners suspicious
)
coll = COLLECT(exe, a.binaries, a.datas, name="Clamshell", upx=False)
