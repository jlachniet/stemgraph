import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from mvsep.api import credentials, mvsep, web
from strings import settings_text
from ui_helpers import focused, press, wait_until

SAVED = settings_text.API_KEY_SAVED_PLACEHOLDER.format(hint="cdef")


def logged_in(panel) -> bool:
    return (panel.key_field.isReadOnly() and panel.key_field.placeholderText() == SAVED
            and panel.account_button.text() == settings_text.MVSEP_LOG_OUT and not panel.help.isVisible())


def logged_out(panel) -> bool:
    return (not panel.key_field.isReadOnly() and panel.key_field.placeholderText() == settings_text.API_KEY_PLACEHOLDER
            and panel.account_button.text() == settings_text.MVSEP_LOG_IN and panel.help.isVisible())


def test_logging_in_checks_the_key_saves_it_and_shows_the_account(key_panel):
    key_panel.key_field.setText("  0123456789abcdef  ")
    key_panel.account_button.click()
    wait_until(lambda: key_panel.task is None)
    assert credentials.get_key() == "0123456789abcdef"
    assert key_panel.key_field.text() == ""  # never shown again
    assert logged_in(key_panel)
    assert key_panel.status.text() == settings_text.ACCOUNT_DETAILS.format(name="julian", credits="120",
                                                                           premium=settings_text.PREMIUM_ON)


def test_enter_in_the_key_box_logs_in(key_panel):
    key_panel.key_field.setText("0123456789abcdef")
    key_panel.key_field.setFocus()
    press(Qt.Key_Return)
    wait_until(lambda: key_panel.task is None)
    assert credentials.get_key() == "0123456789abcdef"
    assert focused() is key_panel.account_button  # the locked box takes no focus


def test_a_key_mvsep_turns_down_is_not_saved(key_panel, account):
    account["value"] = web.AuthError("bad key")
    key_panel.key_field.setText("wrong")
    key_panel.account_button.click()
    wait_until(lambda: key_panel.task is None)
    assert credentials.get_key() is None
    assert logged_out(key_panel)
    assert key_panel.status.text() == "bad key"


def test_a_key_that_cant_be_checked_is_saved_anyway(key_panel, account):
    account["value"] = web.NetworkError("offline")
    key_panel.key_field.setText("0123456789abcdef")
    key_panel.account_button.click()
    wait_until(lambda: key_panel.task is None)
    assert credentials.get_key() == "0123456789abcdef"
    assert logged_in(key_panel)
    assert key_panel.status.text() == settings_text.ACCOUNT_UNCHECKED.format(reason="offline")


def test_a_saved_key_shows_its_account_and_can_be_logged_out_of(win, account):
    credentials.set_key("0123456789abcdef")
    account["value"] = mvsep.Account("", 4013, False)
    win.show_settings()
    panel = win.panel
    assert logged_in(panel)
    wait_until(lambda: panel.task is None)
    assert panel.status.text() == settings_text.ACCOUNT_DETAILS_NO_NAME.format(credits="4,013",
                                                                               premium=settings_text.PREMIUM_OFF)
    panel.account_button.click()
    assert credentials.get_key() is None
    assert logged_out(panel)
    assert panel.status.text() == settings_text.MVSEP_LOGGED_OUT


def test_logging_out_while_the_key_is_checked_ignores_the_check(win, account):
    credentials.set_key("0123456789abcdef")
    win.show_settings()
    panel = win.panel
    panel.account_button.click()
    QApplication.processEvents()
    time.sleep(0.05)
    QApplication.processEvents()
    assert logged_out(panel)
    assert panel.status.text() == settings_text.MVSEP_LOGGED_OUT
