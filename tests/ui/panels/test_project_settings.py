import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from canvas.node.fields import ChoiceField
from strings import canvas_text, node_text, settings_text
from ui.panels.project_settings import ProjectSettingsPanel
from ui_helpers import focused, press


@pytest.fixture
def settings_panel(win):
    win.activateWindow()
    actions = win.menuBar().actions()[0].menu().actions()
    action = next(a for a in actions if a.text() == canvas_text.MENU_PROJECT_SETTINGS)
    action.trigger()
    QApplication.processEvents()
    return win.panel


def test_project_settings_panel_opens_from_the_file_menu(settings_panel, win):
    assert isinstance(settings_panel, ProjectSettingsPanel)
    rate, resampling = settings_panel.fields["rate"], settings_panel.fields["resampling"]
    assert focused() is rate and rate.currentData() == ""
    assert rate.currentText() == node_text.DEFAULT_LIST_LABEL.format(choice=settings_text.RATE_44100)
    assert resampling.currentText() == node_text.DEFAULT_LIST_LABEL.format(choice=settings_text.RESAMPLING_HIGH)
    assert resampling.itemData(resampling.count() - 1) == "exact"  # listed below the default
    # The closed box shows the plain label.
    assert resampling.currentData(ChoiceField.SHORT_LABEL_ROLE) == settings_text.RESAMPLING_HIGH
    order = []
    for _ in range(3):
        press(Qt.Key_Tab)
        order.append(focused())
    assert order == [resampling, settings_panel.close_button, rate]
    press(Qt.Key_Escape)
    assert win.panel is None


def test_project_settings_change_the_project_and_follow_undo(settings_panel, win):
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


def test_project_settings_panel_shows_the_project_s_setting(win):
    win.view.scene().set_setting("resampling", "low")
    win.view.scene().set_setting("rate", "192000")
    win.show_project_settings()
    assert win.panel.fields["resampling"].currentText() == settings_text.RESAMPLING_LOW
    assert win.panel.fields["rate"].currentText() == settings_text.RATE_192000
