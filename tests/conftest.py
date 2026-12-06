import os
from collections.abc import Iterator

# Draw windows offscreen so the Qt tests don't flash windows up or need a display. Set before Qt is imported.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import keyring  # noqa: E402
import keyring.backend  # noqa: E402
import keyring.errors  # noqa: E402
import pytest  # noqa: E402
from PySide6.QtCore import QSettings, QStandardPaths  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

# Per-user data (such as the store of MVSEP results) goes to a test folder, never the real one.
QStandardPaths.setTestModeEnabled(True)


@pytest.fixture(scope="session")
def qapp() -> Iterator[QApplication]:
    app = QApplication.instance() or QApplication([])
    yield app
    # Copied nodes left on the offscreen platform's clipboard are freed after Python has shut down, which crashes the
    # process, so pytest exits with an error though every test passed.
    app.clipboard().clear()


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path):
    """Give every test its own settings file, so tests never see or change the real recent files."""
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path / "settings"))


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    """Give every test its own per-user data folder, so results and alignments one test keeps never reach
    another."""
    from mvsep.api import catalog
    from ui.window import window
    folder = str(tmp_path / "data")
    monkeypatch.setattr(catalog, "data_folder", lambda: folder)
    monkeypatch.setattr(window, "data_folder", lambda: folder)
    monkeypatch.setattr(window, "move_to_trash", lambda path, size: False)  # never the real Recycle Bin


class MemoryKeyring(keyring.backend.KeyringBackend):
    """A password store that lives only as long as a test."""

    priority = 1

    def __init__(self) -> None:
        super().__init__()
        self.passwords: dict[tuple[str, str], str] = {}

    def get_password(self, service, username):
        return self.passwords.get((service, username))

    def set_password(self, service, username, password):
        self.passwords[(service, username)] = password

    def delete_password(self, service, username):
        if self.passwords.pop((service, username), None) is None:
            raise keyring.errors.PasswordDeleteError("none saved")


@pytest.fixture(autouse=True)
def memory_keyring():
    """Keep API keys in memory, never in the real password store."""
    previous = keyring.get_keyring()
    store = MemoryKeyring()
    keyring.set_keyring(store)
    yield store
    keyring.set_keyring(previous)


@pytest.fixture(autouse=True)
def fresh_catalog():
    """Every test starts with MVSEP's models unknown, as before the first fetch; none is fetched."""
    from mvsep.api import catalog
    catalog._catalog = None
    yield
    catalog._catalog = None


@pytest.fixture
def models(qapp):
    """MVSEP's models, from a saved copy of its list (tests/fixtures/mvsep_algorithms.json)."""
    import json
    from pathlib import Path

    from mvsep.api import catalog
    data = json.loads((Path(__file__).parent / "fixtures" / "mvsep_algorithms.json").read_text(encoding="utf-8"))
    catalog.catalog().set_data(data)
    return catalog.catalog()
