from pathlib import Path

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from ui.panels.start import RecentDelegate, StartPanel
from ui_helpers import focused, press, saved_project


def test_start_panel_lists_recent_projects(win, tmp_path):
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


def test_start_panel_is_centered_and_follows_resizes(start, win):
    def offset() -> QPoint:
        return start.geometry().center() - win.centralWidget().geometry().center()

    assert offset().manhattanLength() <= 2
    win.resize(1000, 700)
    QApplication.processEvents()
    assert offset().manhattanLength() <= 2


def test_escape_closes_and_leaves_untitled_project(start, win):
    assert focused() is start
    press(Qt.Key_Escape)
    assert win.panel is None
    assert win.path is None


def test_click_outside_closes_but_click_inside_does_not(start, win):
    QTest.mouseClick(start, Qt.LeftButton, pos=QPoint(5, 5))
    assert win.panel is start
    QTest.mouseClick(win.view.viewport(), Qt.LeftButton, pos=QPoint(5, 5))
    assert win.panel is None


def test_new_button_closes(start, win):
    start.new_button.click()
    assert win.panel is None


def test_cancelled_open_keeps_panel(start, win, file_dialogs):
    file_dialogs(open="")
    start.open_button.click()
    assert win.panel is start


def test_open_button_opens_project(start, win, file_dialogs, tmp_path):
    path = saved_project(tmp_path)
    file_dialogs(open=path)
    start.open_button.click()
    assert win.path == path
    assert win.panel is None


def test_clicking_recent_project_opens_it(win, tmp_path):
    path = saved_project(tmp_path)
    win._add_recent(path)
    win.show_start()
    panel = win.panel
    rect = panel.recent.visualItemRect(panel.recent.item(0))
    QTest.mouseClick(panel.recent.viewport(), Qt.LeftButton, pos=rect.center())
    assert Path(win.path) == Path(path)
    assert win.panel is None


def test_missing_recent_project_is_removed_and_panel_stays(win, errors, tmp_path):
    path = saved_project(tmp_path)
    win._add_recent(path)
    win._add_recent(str(tmp_path / "gone.sgp"))
    win.show_start()
    panel = win.panel
    panel.recent.opened.emit(panel.recent.item(0).data(RecentDelegate.PATH_ROLE))
    assert len(errors) == 1
    assert win.panel is panel
    assert [panel.recent.item(i).text() for i in range(panel.recent.count())] == ["song"]


def test_arrow_keys_and_enter_open_recent_project(win, tmp_path):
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


def test_tab_cycles_within_start_panel(win, tmp_path):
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


def test_enter_on_focused_button_clicks_it(start, win):
    press(Qt.Key_Tab)
    press(Qt.Key_Return)
    assert win.panel is None


def test_ctrl_n_closes_start_panel(start, win):
    press(Qt.Key_N, Qt.ControlModifier)
    assert win.panel is None
