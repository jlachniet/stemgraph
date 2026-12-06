"""Fixtures the Preferences panel tests share."""

import pytest
from PySide6.QtWidgets import QApplication

from mvsep.api import mvsep
from strings import canvas_text


@pytest.fixture
def account(monkeypatch):
    """What mvsep.account answers: an Account, or an exception to raise."""
    answer = {"value": mvsep.Account("julian", 120, True)}

    def fake(key, cancelled=None):
        if isinstance(answer["value"], Exception):
            raise answer["value"]
        return answer["value"]

    monkeypatch.setattr(mvsep, "account", fake)
    return answer


@pytest.fixture
def key_panel(win, account):
    """The Preferences panel, opened from the File menu."""
    win.activateWindow()
    action = next(a for a in win.menuBar().actions()[0].menu().actions() if a.text() == canvas_text.MENU_SETTINGS)
    action.trigger()
    QApplication.processEvents()
    return win.panel
