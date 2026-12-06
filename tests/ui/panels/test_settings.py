import os
import shutil
import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

import preferences
from mvsep.api import credentials, mvsep, web
from mvsep.store import store
from store_helpers import KEY_A, KEY_B, download
from strings import canvas_text, settings_text
from ui import dialogs
from ui.panels.settings import SettingsPanel
from ui_helpers import focused, press


def wait_until(condition, timeout: float = 5.0) -> None:
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "timed out"
        QApplication.processEvents()
        time.sleep(0.01)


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
    win.activateWindow()
    action = next(a for a in win.menuBar().actions()[0].menu().actions() if a.text() == canvas_text.MENU_SETTINGS)
    action.trigger()
    QApplication.processEvents()
    return win.panel


def test_preferences_come_before_project_settings_in_the_file_menu(win):
    items = [(a.text(), a.shortcut().toString()) for a in win.menuBar().actions()[0].menu().actions()]
    at = items.index((canvas_text.MENU_SETTINGS, "Ctrl+,"))
    assert items[at + 1] == (canvas_text.MENU_PROJECT_SETTINGS, "Ctrl+Alt+,")


def test_settings_panel_without_a_key(key_panel):
    assert isinstance(key_panel, SettingsPanel)
    assert focused() is key_panel.fields["rate"]
    assert key_panel.key_field.echoMode() == key_panel.key_field.EchoMode.Password
    assert key_panel.key_field.placeholderText() == settings_text.API_KEY_PLACEHOLDER
    assert not key_panel.save_button.isEnabled() and not key_panel.remove_button.isEnabled()


def test_settings_panel_tab_order(key_panel):
    order = []
    for _ in range(5):
        press(Qt.Key_Tab)
        order.append(focused())
    # (Clear… is off: there's nothing to clear.)
    assert order == [key_panel.fields["resampling"], key_panel.key_field, key_panel.help, key_panel.limit_field,
                     key_panel.open_folder_button]


def test_settings_choose_what_new_projects_start_with(key_panel, win):
    rate, resampling = key_panel.fields["rate"], key_panel.fields["resampling"]
    assert rate.currentData() == "" and resampling.currentData() == ""
    rate.setCurrentIndex(rate.findData("48000"))
    resampling.setCurrentIndex(resampling.findData("exact"))
    assert win.view.scene().graph.setting("rate") == ""  # the open project is left as it is
    assert not win.isWindowModified()
    key_panel.close_button.click()
    win.new()
    graph = win.view.scene().graph
    assert graph.setting("rate") == "48000" and graph.setting("resampling") == "exact"
    assert not win.isWindowModified()  # a new project is unmodified, whatever it starts with
    win.show_settings()
    assert win.panel.fields["rate"].currentData() == "48000"  # remembered
    win.panel.fields["rate"].setCurrentIndex(win.panel.fields["rate"].findData(""))
    assert preferences.new_project_setting("rate") == ""


@pytest.fixture
def results(win, monkeypatch):
    """Two saved MVSEP results, A used longer ago than B, in a store whose Recycle Bin is a list; size limits of
    1 byte, the default and none to choose from."""
    moved = []

    def trash(path, size):
        moved.append(os.path.basename(path))
        shutil.rmtree(path)
        return True

    win.store.trash = trash
    for when, key in enumerate((KEY_A, KEY_B)):
        download(win.store, key, {"vocals": "Vocals"})
        win.store.set_credits(key, 10)
        os.utime(os.path.join(win.store.folder, key), (1000 + when, 1000 + when))
    win.store.protected.clear()
    limits = (1, store.DEFAULT_LIMIT, 0)
    monkeypatch.setattr("ui.panels.cache_settings.LIMITS", limits)
    monkeypatch.setattr(preferences, "LIMITS", limits)
    return moved


@pytest.fixture
def answers(monkeypatch):
    """Answers to give, in turn, when asked before moving results to the Recycle Bin; the questions asked."""
    from PySide6.QtWidgets import QDialogButtonBox


    given = {"answers": [], "asked": []}

    def message(parent, text, buttons, default, labels=None):
        given["asked"].append(text)
        return QDialogButtonBox.Yes if given["answers"].pop(0) else QDialogButtonBox.Cancel

    monkeypatch.setattr(dialogs, "message", message)
    return given


def counted(panel):
    wait_until(lambda: panel.counted is not None)
    return panel.counted


def test_clear_is_on_once_the_cached_results_are_counted(results, key_panel):
    usage = counted(key_panel)
    assert usage.count == 2 and usage.credits == 20 and key_panel.clear_button.isEnabled()


def test_lowering_the_size_limit_asks_before_moving_results_to_the_recycle_bin(results, key_panel, answers):
    field = key_panel.limit_field
    assert field.currentData() == "" and key_panel.store.limit == store.DEFAULT_LIMIT
    answers["answers"] = [False]
    field.setCurrentIndex(field.findData("1"))
    assert answers["asked"] == [settings_text.CACHE_LIMIT_CONFIRM.format(count=2, size="0.0")]
    assert field.currentData() == "" and results == [] and preferences.cache_limit() == store.DEFAULT_LIMIT
    answers["answers"] = [True]
    field.setCurrentIndex(field.findData("1"))
    assert sorted(results) == ["a" * 64, "b" * 64] and preferences.cache_limit() == 1 and key_panel.store.limit == 1
    answers["answers"] = []
    field.setCurrentIndex(field.findData("0"))  # raising it moves nothing, so doesn't ask
    assert preferences.cache_limit() == 0 and key_panel.store.limit == 0


def test_clearing_asks_before_moving_every_result_to_the_recycle_bin(results, key_panel, answers):
    counted(key_panel)
    answers["answers"] = [False, True]
    key_panel.clear_button.click()
    assert results == []
    key_panel.clear_button.click()
    assert answers["asked"][1] == (settings_text.CACHE_CLEAR_CONFIRM.format(count=2, size="0.0")
                                   + settings_text.CACHE_CLEAR_CONFIRM_CREDITS.format(credits=20))
    assert sorted(results) == ["a" * 64, "b" * 64]
    wait_until(lambda: key_panel.counted.count == 0 and not key_panel.clear_button.isEnabled())


def test_results_the_recycle_bin_wont_take_are_reported(results, key_panel, answers, errors):
    key_panel.store.trash = lambda path, size: False
    answers["answers"] = [True]
    key_panel.limit_field.setCurrentIndex(key_panel.limit_field.findData("1"))
    assert errors == [settings_text.CACHE_EVICT_FAILED.format(count=2)]
    assert key_panel.store.usage().count == 2


def test_a_new_project_setting_that_isnt_a_choice_counts_as_the_default():
    preferences.set_new_project_setting("rate", "48000")
    preferences.app_settings().setValue(preferences.NEW_PROJECT_KEY.format(name="resampling"), "nonsense")
    graph = preferences.new_graph()
    assert graph.setting("rate") == "48000" and graph.setting("resampling") == ""


def test_saving_a_key_checks_it_and_shows_the_account(key_panel):
    key_panel.key_field.setText("  0123456789abcdef  ")
    key_panel.save_button.click()
    wait_until(lambda: key_panel.task is None)
    assert credentials.get_key() == "0123456789abcdef"
    assert key_panel.key_field.text() == ""  # never shown again
    assert key_panel.key_field.placeholderText() == settings_text.API_KEY_SAVED_PLACEHOLDER.format(hint="cdef")
    assert key_panel.status.text() == settings_text.API_KEY_ACCOUNT.format(name="julian", credits=120,
                                                                     premium=settings_text.PREMIUM_ON)
    assert key_panel.remove_button.isEnabled()


def test_a_key_mvsep_turns_down_is_not_saved(key_panel, account):
    account["value"] = web.AuthError("bad key")
    key_panel.key_field.setText("wrong")
    key_panel.save_button.click()
    wait_until(lambda: key_panel.task is None)
    assert credentials.get_key() is None
    assert key_panel.status.text() == "bad key"


def test_a_key_that_cant_be_checked_is_saved_anyway(key_panel, account):
    account["value"] = web.NetworkError("offline")
    key_panel.key_field.setText("0123456789abcdef")
    key_panel.save_button.click()
    wait_until(lambda: key_panel.task is None)
    assert credentials.get_key() == "0123456789abcdef"
    assert key_panel.status.text() == settings_text.API_KEY_SAVED_UNCHECKED.format(reason="offline")


def test_a_saved_key_shows_its_account_and_can_be_removed(win, account):
    credentials.set_key("0123456789abcdef")
    account["value"] = mvsep.Account("", 3, False)
    win.show_settings()
    panel = win.panel
    wait_until(lambda: panel.task is None)
    no_name = settings_text.API_KEY_ACCOUNT_NO_NAME.format(credits=3, premium=settings_text.PREMIUM_OFF)
    assert panel.status.text() == no_name
    panel.remove_button.click()
    assert credentials.get_key() is None
    assert panel.key_field.placeholderText() == settings_text.API_KEY_PLACEHOLDER
    assert panel.status.text() == settings_text.API_KEY_REMOVED
