import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication

from strings import app_text
from ui.panels import about, panels
from ui.panels.about import AboutPanel
from ui_helpers import focused, press


def test_about_panel(win):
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


def test_about_scrolls_its_credits_to_fit_a_short_window(win):
    win.activateWindow()
    win.resize(1000, 380)
    QApplication.processEvents()
    win.show_about()
    QApplication.processEvents()
    panel = win.panel
    bar = panel.scroll.verticalScrollBar()
    assert panel.height() <= win.centralWidget().height() - 2 * panels.PANEL_MARGIN
    assert bar.isVisible() and bar.maximum() > 0 and bar.value() == 0
    press(Qt.Key_Backtab)  # from OK back to the last credit, which scrolls into view
    assert focused() is panel.links[-1] and bar.value() == bar.maximum()
    short = panel.height()
    win.resize(1000, 700)
    QApplication.processEvents()
    assert short < panel.height() == about.ABOUT_MAX_HEIGHT  # grows with the window, but no taller than this
    assert bar.maximum() > 0
    offset = panel.geometry().center() - win.centralWidget().geometry().center()
    assert offset.manhattanLength() <= 2


def test_about_replaces_start_panel(start, win):
    win.show_about()
    assert isinstance(win.panel, AboutPanel)
    assert not start.isVisible()


def test_credits_link_to_license_and_github():
    assert about.LICENSE_URL in about.credits_html()
    assert app_text.LICENSE_NAME in about.credits_html()
    assert f'"{about.GITHUB_URL}"' in about.credits_html()


def test_every_third_party_field_has_a_url():
    for text in app_text.THIRD_PARTY:
        about.third_party_html(text)  # raises KeyError for a field without a URL


def test_enter_on_credits_links_opens_them(start, monkeypatch):
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    press(Qt.Key_Backtab)  # backwards: the last link first
    assert focused() is start.credits
    press(Qt.Key_Return)
    press(Qt.Key_Backtab)
    press(Qt.Key_Return)
    assert opened == [about.GITHUB_URL, about.LICENSE_URL]


def test_tab_visits_each_link_in_about(win, monkeypatch):
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    win.activateWindow()
    win.show_about()
    for _ in range(2 + len(about.THIRD_PARTY_URLS)):
        press(Qt.Key_Tab)
        press(Qt.Key_Return)
    assert opened == [about.LICENSE_URL, about.GITHUB_URL, *about.THIRD_PARTY_URLS.values()]
    press(Qt.Key_Tab)
    assert focused() is win.panel.ok


def test_software_credits_are_alphabetical():
    names = [re.sub(r"\{\w+\}", "", text).casefold() for text in app_text.THIRD_PARTY_SOFTWARE]
    assert names == sorted(names)
