"""Pairing: the relay shows a 6-digit code, the 3DS types it once and gets a secret token.

The token is what the 3DS sends in every hello from then on. The relay only keeps a
SHA-256 hash of each token, so the file on the PC can't be used to pretend to be a 3DS.
"""

import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from pathlib import Path

log = logging.getLogger("pairing")

CODE_DIGITS = 6
MAX_WRONG = 5          # wrong codes in a row before pairing locks
LOCK_SECONDS = 30      # how long it stays locked


class PairingError(Exception):
    """Pairing failed. The message is short enough to show on the 3DS."""


def default_path() -> Path:
    """Where paired devices are saved: %APPDATA%\\Clamshell\\paired.json on Windows."""
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "Clamshell" / "paired.json"


def device_id(token: str) -> str:
    """The SHA-256 hash of a token. This, not the token, is what we store."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class Pairing:
    def __init__(self, path: Path):
        self.path = path
        self.devices = self._load()  # list of {"id": hash, "name": ..., "paired_at": ...}
        self.code = ""
        self.wrong = 0
        self.locked_until = 0.0
        self.new_code()

    def _load(self) -> list:
        try:
            return json.loads(self.path.read_text("utf-8")).get("devices", [])
        except FileNotFoundError:
            return []
        except (OSError, ValueError, AttributeError) as e:
            log.warning("could not read %s (%s), starting with no paired devices", self.path, e)
            return []

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"devices": self.devices}, indent=2), "utf-8")

    def new_code(self):
        """Pick a fresh random code. secrets (not random) makes it unguessable."""
        self.code = f"{secrets.randbelow(10 ** CODE_DIGITS):0{CODE_DIGITS}d}"
        self.wrong = 0

    def check_token(self, token) -> str | None:
        """Returns the device id if this token belongs to a paired 3DS, else None."""
        if not isinstance(token, str) or not token:
            return None
        wanted = device_id(token)
        for device in self.devices:
            if hmac.compare_digest(device["id"], wanted):
                return wanted
        return None

    def try_pair(self, code, name: str) -> str:
        """Swap a correct code for a new token. Raises PairingError if it can't."""
        if time.monotonic() < self.locked_until:
            raise PairingError("Too many wrong codes. Wait 30 seconds and try again.")
        typed = code.strip().encode("utf-8") if isinstance(code, str) else b""
        if not hmac.compare_digest(typed, self.code.encode("ascii")):
            self.wrong += 1
            if self.wrong >= MAX_WRONG:
                self.locked_until = time.monotonic() + LOCK_SECONDS
                self.new_code()
                log.warning("%d wrong codes: pairing locked for %d s. New code: %s",
                            MAX_WRONG, LOCK_SECONDS, self.code)
            raise PairingError("Wrong code. Check the code in the relay window.")

        token = secrets.token_hex(16)
        self.devices.append({"id": device_id(token), "name": name, "paired_at": int(time.time())})
        self._save()
        log.info("paired %s", name)
        self.new_code()  # every code works only once
        return token

    def forget(self, device: str) -> bool:
        """Unpair one 3DS by its device id. Returns False if there was no such device."""
        kept = [d for d in self.devices if d["id"] != device]
        if len(kept) == len(self.devices):
            return False
        self.devices = kept
        self._save()
        log.info("unpaired %s", device[:8])
        return True

    def forget_all(self):
        """Unpair every 3DS. They will need a new code."""
        self.devices = []
        self._save()