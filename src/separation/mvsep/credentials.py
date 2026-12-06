"""The MVSEP API key, kept in the system's own password store (Windows Credential Manager, the macOS Keychain or
the Secret Service on Linux) through keyring: never in a project file, the settings file or the build log. No Qt.
"""

import keyring
import keyring.errors

from strings import settings_text

SERVICE = "stemgraph"
USERNAME = "mvsep-api-key"


class KeyStoreError(Exception):
    """The password store couldn't be used. The message is shown to the user."""


def get_key() -> str | None:
    """The saved API key, or None."""
    try:
        return keyring.get_password(SERVICE, USERNAME) or None
    except Exception:  # keyring.errors.KeyringError, or whatever the platform's store raises
        raise KeyStoreError(settings_text.KEY_STORE_FAILED) from None


def set_key(key: str) -> None:
    try:
        keyring.set_password(SERVICE, USERNAME, key)
    except Exception:
        raise KeyStoreError(settings_text.KEY_STORE_FAILED) from None


def delete_key() -> None:
    try:
        keyring.delete_password(SERVICE, USERNAME)
    except keyring.errors.PasswordDeleteError:
        pass  # there was none
    except Exception:
        raise KeyStoreError(settings_text.KEY_STORE_FAILED) from None


def hint(key: str) -> str:
    """How a saved key is shown: only its last few characters."""
    return key[-4:] if len(key) >= 12 else ""
