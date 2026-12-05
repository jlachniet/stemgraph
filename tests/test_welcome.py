import re
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import editor
import strings
import welcome
from editor import ChoiceField
from test_window import errors, file_dialogs, prompts, saved_project, win  # noqa: F401 (fixtures)
from welcome import AboutPanel, ProjectSettingsPanel, StartPanel


@pytest.fixture
def start(win):  # noqa: F811
    win.activateWindow()
    win.show_start()
    QApplication.processEvents()
    return win.panel


def focused():
    return QApplication.focusWidget()


def press(key, modifier=Qt.NoModifier) -> None:
    QTest.keyClick(focused(), key, modifier)


def test_start_panel_lists_recent_projects(win, tmp_path):  # noqa: F811
    paths = [saved_project(tmp_path, "a.sgp"), saved_project(tmp_path, "b.sgp")]
    for path in paths:
        win._add_recent(path)
    win.show_start()
    panel = win.panel
    assert isinstance(panel, StartPanel)
    names = [panel.recent.item(i).text() for i in range(panel.recent.count())]
    assert names == ["b", "a"]
    assert not panel.no_recent.isVisibleTo(panel)


def test_start_panel_without_recent_projects(start):
    assert start.no_recent.isVisibleTo(start)
    assert not start.recent.isVisibleTo(start)


def test_start_panel_is_centered_and_follows_resizes(start, win):  # noqa: F811
    def offset() -> QPoint:
        return start.geometry().center() - win.centralWidget().geometry().center()

    assert offset().manhattanLength() <= 2
    win.resize(1000, 700)
    QApplication.processEvents()
    assert offset().manhattanLength() <= 2


def test_escape_closes_and_leaves_untitled_project(start, win):  # noqa: F811
    assert focused() is start
    press(Qt.Key_Escape)
    assert win.panel is None
    assert win.path is None


def test_click_outside_closes_but_click_inside_does_not(start, win):  # noqa: F811
    QTest.mouseClick(start, Qt.LeftButton, pos=QPoint(5, 5))
    assert win.panel is start
    QTest.mouseClick(win.view.viewport(), Qt.LeftButton, pos=QPoint(5, 5))
    assert win.panel is None


def test_new_button_closes(start, win):  # noqa: F811
    start.new_button.click()
    assert win.panel is None


def test_cancelled_open_keeps_panel(start, win, file_dialogs):  # noqa: F811
    file_dialogs(open="")
    start.open_button.click()
    assert win.panel is start


def test_open_button_opens_project(start, win, file_dialogs, tmp_path):  # noqa: F811
    path = saved_project(tmp_path)
    file_dialogs(open=path)
    start.open_button.click()
    assert win.path == path
    assert win.panel is None


def test_clicking_recent_project_opens_it(win, tmp_path):  # noqa: F811
    path = saved_project(tmp_path)
    win._add_recent(path)
    win.show_start()
    panel = win.panel
    rect = panel.recent.visualItemRect(panel.recent.item(0))
    QTest.mouseClick(panel.recent.viewport(), Qt.LeftButton, pos=rect.center())
    assert Path(win.path) == Path(path)
    assert win.panel is None


def test_missing_recent_project_is_removed_and_panel_stays(win, errors, tmp_path):  # noqa: F811
    path = saved_project(tmp_path)
    win._add_recent(path)
    win._add_recent(str(tmp_path / "gone.sgp"))
    win.show_start()
    panel = win.panel
    panel.recent.opened.emit(panel.recent.item(0).data(welcome.RecentDelegate.PATH_ROLE))
    assert len(errors) == 1
    assert win.panel is panel
    assert [panel.recent.item(i).text() for i in range(panel.recent.count())] == ["song"]


def test_arrow_keys_and_enter_open_recent_project(win, tmp_path):  # noqa: F811
    paths = [saved_project(tmp_path, "a.sgp"), saved_project(tmp_path, "b.sgp")]
    for path in paths:
        win._add_recent(path)
    win.activateWindow()
    win.show_start()
    panel = win.panel
    press(Qt.Key_Return)  # nothing chosen yet
    assert win.panel is panel
    press(Qt.Key_Down)
    assert focused() is panel.recent and panel.recent.currentRow() == 0
    press(Qt.Key_Down)
    assert panel.recent.currentRow() == 1
    press(Qt.Key_Return)
    assert Path(win.path) == Path(paths[0])
    assert win.panel is None


def test_tab_cycles_within_start_panel(win, tmp_path):  # noqa: F811
    win._add_recent(saved_project(tmp_path))
    win.activateWindow()
    win.show_start()
    panel = win.panel
    order = []
    for _ in range(6):
        press(Qt.Key_Tab)
        order.append(focused())
    credits = [panel.credits, panel.credits]  # its two links: the license, then GitHub
    assert order == [panel.new_button, panel.open_button, panel.recent, *credits, panel.new_button]
    press(Qt.Key_Backtab)
    assert focused() is panel.credits


def test_tab_skips_empty_recent_list(start):
    order = []
    for _ in range(3):
        press(Qt.Key_Tab)
        order.append(focused())
    assert order == [start.new_button, start.open_button, start.credits]


def test_enter_on_focused_button_clicks_it(start, win):  # noqa: F811
    press(Qt.Key_Tab)
    press(Qt.Key_Return)
    assert win.panel is None


def test_ctrl_n_closes_start_panel(start, win):  # noqa: F811
    press(Qt.Key_N, Qt.ControlModifier)
    assert win.panel is None


def test_about_panel(win):  # noqa: F811
    win.activateWindow()
    win.show_about()
    panel = win.panel
    assert isinstance(panel, AboutPanel)
    assert focused() is panel.ok
    press(Qt.Key_Tab)
    assert focused() is panel.links[0]
    press(Qt.Key_Backtab)
    press(Qt.Key_Return)
    assert win.panel is None


def test_about_scrolls_its_credits_to_fit_a_short_window(win):  # noqa: F811
    win.activateWindow()
    win.resize(1000, 380)
    QApplication.processEvents()
    win.show_about()
    QApplication.processEvents()
    panel = win.panel
    bar = panel.scroll.verticalScrollBar()
    assert panel.height() <= win.centralWidget().height() - 2 * welcome.PANEL_MARGIN
    assert bar.isVisible() and bar.maximum() > 0 and bar.value() == 0
    press(Qt.Key_Backtab)  # from OK back to the last credit, which scrolls into view
    assert focused() is panel.links[-1] and bar.value() == bar.maximum()
    short = panel.height()
    win.resize(1000, 700)
    QApplication.processEvents()
    assert short < panel.height() == welcome.ABOUT_MAX_HEIGHT  # grows with the window, but no taller than this
    assert bar.maximum() > 0
    offset = panel.geometry().center() - win.centralWidget().geometry().center()
    assert offset.manhattanLength() <= 2


def test_about_replaces_start_panel(start, win):  # noqa: F811
    win.show_about()
    assert isinstance(win.panel, AboutPanel)
    assert not start.isVisible()


@pytest.fixture
def settings_panel(win):  # noqa: F811
    win.activateWindow()
    action = next(a for a in win.menuBar().actions()[0].menu().actions() if a.text() == strings.MENU_PROJECT_SETTINGS)
    action.trigger()
    QApplication.processEvents()
    return win.panel


def test_project_settings_panel_opens_from_the_file_menu(settings_panel, win):  # noqa: F811
    assert isinstance(settings_panel, ProjectSettingsPanel)
    rate, resampling = settings_panel.fields["rate"], settings_panel.fields["resampling"]
    assert focused() is rate and rate.currentData() == ""
    assert rate.currentText() == strings.DEFAULT_LIST_LABEL.format(choice=strings.RATE_44100)
    assert resampling.currentText() == strings.DEFAULT_LIST_LABEL.format(choice=strings.RESAMPLING_HIGH)
    assert resampling.itemData(resampling.count() - 1) == "exact"  # listed below the default
    # The closed box shows the plain label.
    assert resampling.currentData(ChoiceField.SHORT_LABEL_ROLE) == strings.RESAMPLING_HIGH
    order = []
    for _ in range(3):
        press(Qt.Key_Tab)
        order.append(focused())
    assert order == [resampling, settings_panel.close_button, rate]
    press(Qt.Key_Escape)
    assert win.panel is None


def test_project_settings_change_the_project_and_follow_undo(settings_panel, win):  # noqa: F811
    field = settings_panel.fields["resampling"]
    field.setCurrentIndex(field.findData("exact"))
    assert win.view.scene().graph.setting("resampling") == "exact"
    assert win.isWindowModified()
    win.edit("undo")
    assert field.currentData() == "" and not win.isWindowModified()
    win.edit("redo")
    assert field.currentData() == "exact"
    settings_panel.close_button.click()
    assert win.panel is None


def test_project_settings_panel_shows_the_project_s_setting(win):  # noqa: F811
    win.view.scene().set_setting("resampling", "low")
    win.view.scene().set_setting("rate", "192000")
    win.show_project_settings()
    assert win.panel.fields["resampling"].currentText() == strings.RESAMPLING_LOW
    assert win.panel.fields["rate"].currentText() == strings.RATE_192000


def test_credits_link_to_license_and_github():
    assert welcome.LICENSE_URL in welcome.credits_html()
    assert strings.LICENSE_NAME in welcome.credits_html()
    assert f'"{welcome.GITHUB_URL}"' in welcome.credits_html()


def test_every_third_party_field_has_a_url():
    for text in strings.THIRD_PARTY:
        welcome.third_party_html(text)  # raises KeyError for a field without a URL


def test_enter_on_credits_links_opens_them(start, monkeypatch):
    opened = []
    monkeypatch.setattr(welcome.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    press(Qt.Key_Backtab)  # backwards: the last link first
    assert focused() is start.credits
    press(Qt.Key_Return)
    press(Qt.Key_Backtab)
    press(Qt.Key_Return)
    assert opened == [welcome.GITHUB_URL, welcome.LICENSE_URL]


def test_tab_visits_each_link_in_about(win, monkeypatch):  # noqa: F811
    opened = []
    monkeypatch.setattr(welcome.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    win.activateWindow()
    win.show_about()
    for _ in range(2 + len(welcome.THIRD_PARTY_URLS)):
        press(Qt.Key_Tab)
        press(Qt.Key_Return)
    assert opened == [welcome.LICENSE_URL, welcome.GITHUB_URL, *welcome.THIRD_PARTY_URLS.values()]
    press(Qt.Key_Tab)
    assert focused() is win.panel.ok


def test_software_credits_are_alphabetical():
    names = [re.sub(r"\{\w+\}", "", text).casefold() for text in strings.THIRD_PARTY_SOFTWARE]
    assert names == sorted(names)


# --- Settings (the MVSEP API key) ---


def wait_until(condition, timeout: float = 5.0) -> None:
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "timed out"
        QApplication.processEvents()
        time.sleep(0.01)


@pytest.fixture
def account(monkeypatch):
    """What mvsep.account answers: an Account, or an exception to raise."""
    answer = {"value": welcome.mvsep.Account("julian", 120, True)}

    def fake(key, cancelled=None):
        if isinstance(answer["value"], Exception):
            raise answer["value"]
        return answer["value"]

    monkeypatch.setattr(welcome.mvsep, "account", fake)
    return answer


@pytest.fixture
def key_panel(win, account):  # noqa: F811
    win.activateWindow()
    action = next(a for a in win.menuBar().actions()[0].menu().actions() if a.text() == strings.MENU_SETTINGS)
    action.trigger()
    QApplication.processEvents()
    return win.panel


def test_settings_panel_without_a_key(key_panel):
    assert isinstance(key_panel, welcome.SettingsPanel)
    assert focused() is key_panel.fields["rate"]
    assert key_panel.key_field.echoMode() == key_panel.key_field.EchoMode.Password
    assert key_panel.key_field.placeholderText() == strings.API_KEY_PLACEHOLDER
    assert not key_panel.save_button.isEnabled() and not key_panel.remove_button.isEnabled()


def test_settings_panel_tab_order(key_panel):
    order = []
    for _ in range(5):
        press(Qt.Key_Tab)
        order.append(focused())
    # (Clear… is off: there's nothing to clear.)
    assert order == [key_panel.fields["resampling"], key_panel.limit_field, key_panel.open_folder_button,
                     key_panel.key_field, key_panel.help]


def test_settings_choose_what_new_projects_start_with(key_panel, win):  # noqa: F811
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
    assert welcome.new_project_setting("rate") == ""


@pytest.fixture
def results(win, monkeypatch):  # noqa: F811
    """Two saved MVSEP results, A used longer ago than B, in a store whose Recycle Bin is a list; size limits of
    1 byte, the default and none to choose from."""
    import os
    import shutil

    from test_separation_store import KEY_A, KEY_B, download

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
    limits = (1, welcome.DEFAULT_LIMIT, 0)
    monkeypatch.setattr(welcome, "LIMITS", limits)
    monkeypatch.setattr(editor, "LIMITS", limits)
    return moved


@pytest.fixture
def answers(monkeypatch):
    """Answers to give, in turn, when asked before moving results to the Recycle Bin; the questions asked."""
    from PySide6.QtWidgets import QDialogButtonBox

    import window

    given = {"answers": [], "asked": []}

    def message(parent, text, buttons, default, labels=None):
        given["asked"].append(text)
        return QDialogButtonBox.Yes if given["answers"].pop(0) else QDialogButtonBox.Cancel

    monkeypatch.setattr(window, "message", message)
    return given


def counted(panel) -> str:
    wait_until(lambda: panel.counted is not None)
    return panel.usage.text()


def test_settings_show_what_the_saved_mvsep_results_take(results, key_panel):
    assert counted(key_panel) == (strings.CACHE_USAGE.format(count=2, size="0.0")
                                  + strings.CACHE_USAGE_CREDITS.format(credits=20))
    assert key_panel.clear_button.isEnabled()


def test_lowering_the_size_limit_asks_before_moving_results_to_the_recycle_bin(results, key_panel, answers):
    field = key_panel.limit_field
    assert field.currentData() == "" and key_panel.store.limit == welcome.DEFAULT_LIMIT
    answers["answers"] = [False]
    field.setCurrentIndex(field.findData("1"))
    assert answers["asked"] == [strings.CACHE_LIMIT_CONFIRM.format(count=2, size="0.0")]
    assert field.currentData() == "" and results == [] and editor.cache_limit() == welcome.DEFAULT_LIMIT
    answers["answers"] = [True]
    field.setCurrentIndex(field.findData("1"))
    assert sorted(results) == ["a" * 64, "b" * 64] and editor.cache_limit() == 1 and key_panel.store.limit == 1
    answers["answers"] = []
    field.setCurrentIndex(field.findData("0"))  # raising it moves nothing, so doesn't ask
    assert editor.cache_limit() == 0 and key_panel.store.limit == 0


def test_clearing_asks_before_moving_every_result_to_the_recycle_bin(results, key_panel, answers):
    counted(key_panel)
    answers["answers"] = [False, True]
    key_panel.clear_button.click()
    assert results == []
    key_panel.clear_button.click()
    assert answers["asked"][1] == (strings.CACHE_CLEAR_CONFIRM.format(count=2, size="0.0")
                                   + strings.CACHE_CLEAR_CONFIRM_CREDITS.format(credits=20))
    assert sorted(results) == ["a" * 64, "b" * 64]
    wait_until(lambda: key_panel.usage.text() == strings.CACHE_USAGE_NONE)


def test_results_the_recycle_bin_wont_take_are_reported(results, key_panel, answers, errors):  # noqa: F811
    key_panel.store.trash = lambda path, size: False
    answers["answers"] = [True]
    key_panel.limit_field.setCurrentIndex(key_panel.limit_field.findData("1"))
    assert errors == [strings.CACHE_EVICT_FAILED.format(count=2)]
    assert key_panel.store.usage().count == 2


def test_a_new_project_setting_that_isnt_a_choice_counts_as_the_default():
    welcome.set_new_project_setting("rate", "48000")
    editor.app_settings().setValue(editor.NEW_PROJECT_KEY.format(name="resampling"), "nonsense")
    graph = editor.new_graph()
    assert graph.setting("rate") == "48000" and graph.setting("resampling") == ""


def test_saving_a_key_checks_it_and_shows_the_account(key_panel):
    key_panel.key_field.setText("  0123456789abcdef  ")
    key_panel.save_button.click()
    wait_until(lambda: key_panel.task is None)
    assert welcome.credentials.get_key() == "0123456789abcdef"
    assert key_panel.key_field.text() == ""  # never shown again
    assert key_panel.key_field.placeholderText() == strings.API_KEY_SAVED_PLACEHOLDER.format(hint="cdef")
    assert key_panel.status.text() == strings.API_KEY_ACCOUNT.format(name="julian", credits=120,
                                                                     premium=strings.PREMIUM_ON)
    assert key_panel.remove_button.isEnabled()


def test_a_key_mvsep_turns_down_is_not_saved(key_panel, account):
    account["value"] = welcome.mvsep.AuthError("bad key")
    key_panel.key_field.setText("wrong")
    key_panel.save_button.click()
    wait_until(lambda: key_panel.task is None)
    assert welcome.credentials.get_key() is None
    assert key_panel.status.text() == "bad key"


def test_a_key_that_cant_be_checked_is_saved_anyway(key_panel, account):
    account["value"] = welcome.mvsep.NetworkError("offline")
    key_panel.key_field.setText("0123456789abcdef")
    key_panel.save_button.click()
    wait_until(lambda: key_panel.task is None)
    assert welcome.credentials.get_key() == "0123456789abcdef"
    assert key_panel.status.text() == strings.API_KEY_SAVED_UNCHECKED.format(reason="offline")


def test_a_saved_key_shows_its_account_and_can_be_removed(win, account):  # noqa: F811
    welcome.credentials.set_key("0123456789abcdef")
    account["value"] = welcome.mvsep.Account("", 3, False)
    win.show_settings()
    panel = win.panel
    wait_until(lambda: panel.task is None)
    assert panel.status.text() == strings.API_KEY_ACCOUNT_NO_NAME.format(credits=3, premium=strings.PREMIUM_OFF)
    panel.remove_button.click()
    assert welcome.credentials.get_key() is None
    assert panel.key_field.placeholderText() == strings.API_KEY_PLACEHOLDER
    assert panel.status.text() == strings.API_KEY_REMOVED
