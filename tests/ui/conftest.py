"""Fixtures for the window and panel tests: the main window, with its dialogs replaced by scripted answers."""


import pytest
from PySide6.QtWidgets import QApplication, QFileDialog

from ui import dialogs
from ui.window import build
from ui.window.window import MainWindow
from ui_helpers import Prompts, choosing


@pytest.fixture
def prompts(monkeypatch) -> Prompts:
    prompts = Prompts()
    monkeypatch.setattr(dialogs, "ask_to_save", prompts)
    return prompts


@pytest.fixture
def errors(monkeypatch) -> list[str]:
    shown: list[str] = []
    monkeypatch.setattr(dialogs, "show_error", lambda parent, text: shown.append(text))
    return shown


@pytest.fixture
def file_dialogs(monkeypatch):
    """Call with open=/save= paths to choose in the next Open/Save As dialog ("" cancels)."""

    def choose(open: str | None = None, save: str | None = None) -> None:
        if open is not None:
            monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (open, ""))
        if save is not None:
            monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (save, ""))

    return choose


@pytest.fixture
def win(qapp, prompts, errors):
    w = MainWindow()
    w.resize(800, 600)
    w.show()
    qapp.processEvents()
    yield w
    w.hide()  # not close(): that would ask about unsaved changes
    w.deleteLater()


@pytest.fixture
def start(win):
    win.activateWindow()
    win.show_start()
    QApplication.processEvents()
    return win.panel


@pytest.fixture
def builds(monkeypatch) -> list:
    """Replaces the progress window: records (plan, folder, title) instead of building."""
    started = []

    class FakeDialog:
        def __init__(self, parent, plan, folder, title, token=None) -> None:
            started.append((plan, folder, title))
            self.token = token
            assert not parent.build_action.isEnabled() and not parent.view.build_button.isEnabled()

        def exec(self) -> int:
            return 0

    monkeypatch.setattr(build, "ProgressDialog", FakeDialog)
    return started


@pytest.fixture
def folders(monkeypatch):
    """Call with the folder to choose in the next Build dialog ("" cancels); records where its folder started."""
    starts: list[str] = []

    def choose(folder: str, **choices) -> None:
        monkeypatch.setattr(dialogs, "choose_build", choosing(folder, starts=starts, **choices))

    choose.starts = starts
    return choose
