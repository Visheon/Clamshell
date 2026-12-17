"""Keeps the Anthropic API key in Windows Credential Manager (through keyring),
so it never sits in a file in the repo or on the 3DS."""

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

SERVICE = "Clamshell"
ACCOUNT = "anthropic_api_key"


def load_key() -> str | None:
    """The saved key, or None if there isn't one."""
    try:
        return keyring.get_password(SERVICE, ACCOUNT)
    except KeyringError:
        return None


def save_key(key: str):
    keyring.set_password(SERVICE, ACCOUNT, key)


def forget_key():
    try:
        keyring.delete_password(SERVICE, ACCOUNT)
    except PasswordDeleteError:
        pass  # nothing was saved