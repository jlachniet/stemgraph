import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialogButtonBox, QLabel

from ui import dialogs
from ui.dialogs import message
from ui_helpers import CANCEL, DISCARD, SAVE


def answer_next_dialog(qapp, action) -> None:
    """Once the next modal dialog is open, do `action` to it."""
    QTimer.singleShot(0, lambda: action(qapp.activeModalWidget()))


@pytest.mark.parametrize("click, result", [(SAVE, SAVE), (DISCARD, DISCARD), (CANCEL, CANCEL)])
def test_save_prompt_buttons(qapp, click, result):
    answer_next_dialog(qapp, lambda d: d.findChild(QDialogButtonBox).button(click).click())
    assert dialogs.ask_to_save(None, "song") == result


@pytest.mark.parametrize("key, result", [(Qt.Key_Escape, CANCEL), (Qt.Key_Return, SAVE)])
def test_save_prompt_keys(qapp, key, result):
    answer_next_dialog(qapp, lambda d: QTest.keyClick(d, key))
    assert dialogs.ask_to_save(None, "song") == result


def test_save_prompt_text_and_labels(qapp):
    seen = {}

    def inspect(dialog):
        seen["text"] = dialog.findChild(QLabel).text()
        seen["buttons"] = [b.text() for b in dialog.findChild(QDialogButtonBox).buttons()]
        dialog.reject()

    answer_next_dialog(qapp, inspect)
    dialogs.ask_to_save(None, "song")
    assert seen["text"] == "Save changes to song?"
    assert sorted(seen["buttons"]) == ["Cancel", "Don't Save", "Save"]


def test_error_dialog_has_only_ok(qapp):
    seen = {}

    def inspect(dialog):
        seen["buttons"] = [b.text() for b in dialog.findChild(QDialogButtonBox).buttons()]
        dialog.reject()

    answer_next_dialog(qapp, inspect)
    dialogs.show_error(None, "Couldn't open song.sgp.")
    assert seen["buttons"] == ["OK"]


def test_dialog_text_is_never_treated_as_html(qapp):
    seen = {}

    def inspect(dialog):
        label = dialog.findChild(QLabel)
        seen["format"] = label.textFormat()
        dialog.reject()

    answer_next_dialog(qapp, inspect)
    message(None, "Couldn't open <b>mix</b>.sgp.", QDialogButtonBox.Ok, QDialogButtonBox.Ok)
    assert seen["format"] == Qt.PlainText
