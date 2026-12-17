"""The action log: one line of JSON per event, so you can see what was pressed and why.

Every tap, every button Claude asks for, and every confirm or cancel ends up in
%APPDATA%\\Clamshell\\actions.log. The desktop app (milestone 8) will show it;
for now open it in any text editor.
"""

import json
import logging
import os
import time
from pathlib import Path

log = logging.getLogger("actionlog")

MAX_BYTES = 1_000_000   # about 5000 lines; then the old log becomes actions.log.1


def default_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "Clamshell" / "actions.log"


class ActionLog:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, event: str, **fields):
        """Add one line, e.g. write("ran", by="claude", button="spotify", ok=True)."""
        entry = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "event": event, **fields}
        try:
            if self.path.exists() and self.path.stat().st_size > MAX_BYTES:
                self.path.replace(self.path.with_name(self.path.name + ".1"))
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError as e:
            # A full disk or a locked file must never stop a button from working.
            log.warning("can't write the action log: %s", e)

    def read(self) -> list[dict]:
        """Every entry in the current log, oldest first (used by the tests)."""
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text("utf-8").splitlines() if line]
