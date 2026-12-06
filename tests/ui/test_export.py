"""The Build dialog: choosing the Outputs to build, the folder and the format."""

import os

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from document.graph import Graph
from dsp import formats
from strings import build_text
from ui.export import BuildDialog, choose


def graph_with_outputs(*names: str, skipped: tuple[str, ...] = ()) -> Graph:
    g = Graph()
    for y, name in enumerate(reversed(names)):  # added bottom first, to show they're listed top to bottom
        node = g.add_node("output", 0, (len(names) - 1 - y) * 100)
        g.set_value(node.id, "name", name)
        if name in skipped:
            g.set_value(node.id, "build", "off")
    return g


@pytest.fixture
def dialog(qapp, tmp_path):
    def make(graph=None, export=None, folder=None, browse=lambda parent, start: ""):
        return BuildDialog(None, graph or graph_with_outputs("Vocals", "Drums"), "Song", folder or str(tmp_path),
                           export or formats.Export(), browse)
    return make


def rows(d: BuildDialog) -> list[tuple[str, bool]]:
    return [(item.text(), item.isSelected()) for item in d.outputs.items()]


def chosen(d: BuildDialog) -> list[bool]:
    return [item.isSelected() for item in d.outputs.items()]


def row_point(d: BuildDialog, row: int) -> QPoint:
    return d.outputs.visualItemRect(d.outputs.item(row)).center()


def click_row(d: BuildDialog, row: int, modifier=Qt.NoModifier) -> None:
    QTest.mouseClick(d.outputs.viewport(), Qt.LeftButton, modifier, row_point(d, row))


def move_to_row(d: BuildDialog, row: int) -> None:
    """Sent rather than QTest.mouseMove, which moves the real cursor (and later tests read where it is)."""
    viewport = d.outputs.viewport()
    point = QPointF(row_point(d, row))
    event = QMouseEvent(QEvent.MouseMove, point, viewport.mapToGlobal(point), Qt.NoButton, Qt.LeftButton,
                        Qt.NoModifier)
    QApplication.sendEvent(viewport, event)


def shown(dialog: BuildDialog) -> list[str]:
    return [name for name, (caption, _) in dialog.option_rows.items() if caption.isVisibleTo(dialog)]


def test_outputs_are_listed_in_build_order_as_last_chosen(dialog):
    d = dialog(graph_with_outputs("Vocals", "Drums", "Bass", skipped=("Drums",)))
    assert rows(d) == [("Vocals", True), ("Drums", False), ("Bass", True)]
    assert d.windowTitle() == build_text.BUILD_TITLE.format(name="Song")


def test_build_needs_an_output_and_a_folder_that_exists(dialog, tmp_path):
    d = dialog()
    assert d.build_button.isEnabled()
    d.outputs.clearSelection()
    assert not d.build_button.isEnabled()
    click_row(d, 0)
    assert d.build_button.isEnabled()
    d.folder.setText(str(tmp_path / "gone"))
    assert not d.build_button.isEnabled()


def test_clicking_an_output_chooses_it_alone_and_ctrl_click_adds_or_removes_one(dialog):
    d = dialog(graph_with_outputs("A", "B", "C"))
    click_row(d, 1)
    assert chosen(d) == [False, True, False]
    click_row(d, 2, Qt.ControlModifier)
    assert chosen(d) == [False, True, True]
    click_row(d, 1, Qt.ControlModifier)
    assert chosen(d) == [False, False, True]


def test_shift_click_and_dragging_choose_a_run_of_outputs(dialog):
    d = dialog(graph_with_outputs("A", "B", "C", "D", "E"))
    click_row(d, 1)
    click_row(d, 3, Qt.ShiftModifier)
    assert chosen(d) == [False, True, True, True, False]
    d.show()  # a hidden list doesn't drag-select
    viewport = d.outputs.viewport()
    QTest.mousePress(viewport, Qt.LeftButton, Qt.NoModifier, row_point(d, 4))
    for row in (3, 2):
        move_to_row(d, row)
    QTest.mouseRelease(viewport, Qt.LeftButton, Qt.NoModifier, row_point(d, 2))
    assert chosen(d) == [False, False, True, True, True]
    d.close()


def test_ctrl_a_chooses_every_output(dialog):
    d = dialog(graph_with_outputs("A", "B", "C", skipped=("A", "C")))
    d.outputs.setFocus()
    QTest.keyClick(d.outputs, Qt.Key_A, Qt.ControlModifier)
    assert chosen(d) == [True, True, True]


def test_the_folder_comes_first(dialog):
    d = dialog()
    d.show()
    assert d.folder.y() < d.outputs.y() < d.format_field.y()
    d.close()


def test_each_format_shows_its_own_options(dialog):
    d = dialog()
    assert shown(d) == ["flac_depth", "flac_level"]
    d.format_field.setCurrentIndex(d.format_field.findData(formats.WAV))
    assert shown(d) == ["wav_depth"]
    d.format_field.setCurrentIndex(d.format_field.findData(formats.MP3))
    assert shown(d) == ["mp3_mode", "mp3_quality"]
    mode = d.option_rows["mp3_mode"][1]
    mode.setCurrentIndex(mode.findData(formats.CONSTANT))
    assert shown(d) == ["mp3_mode", "mp3_bitrate"]


def test_options_are_indented_under_the_format(dialog):
    d = dialog()
    assert all(caption.contentsMargins().left() == 24 for caption, _ in d.option_rows.values())


def test_a_format_that_cant_hold_the_project_rate_says_it_will_be_resampled(dialog):
    g = graph_with_outputs("Vocals")
    g.set_setting("rate", "96000")
    d = dialog(g, formats.Export(formats.MP3))
    assert d.note.isVisibleTo(d) and d.note.text() == build_text.BUILD_RESAMPLED.format(
        format="MP3", rate="96 kHz", target="48 kHz")
    d.format_field.setCurrentIndex(d.format_field.findData(formats.FLAC))
    assert not d.note.isVisibleTo(d)


def test_the_dialog_starts_with_the_format_given_and_returns_the_choices(dialog, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    export = formats.Export(formats.MP3, {"mp3_mode": formats.CONSTANT, "mp3_bitrate": "192"})
    d = dialog(export=export, browse=lambda parent, start: str(other))
    assert d.format_field.currentData() == formats.MP3 and d.option_rows["mp3_bitrate"][1].currentData() == "192"
    d.browse_button.click()
    click_row(d, 0)
    bitrate = d.option_rows["mp3_bitrate"][1]
    bitrate.setCurrentIndex(bitrate.findData("256"))
    choice = d.choice()
    assert choice.folder == os.path.normpath(str(other))
    assert list(choice.outputs.values()) == [True, False]
    assert choice.export.format == formats.MP3 and choice.export.option("mp3_bitrate") == "256"
    assert export.option("mp3_bitrate") == "192"  # the one given is left as it was


def test_cancelling_chooses_nothing(qapp, tmp_path):
    QTimer.singleShot(0, lambda: qapp.activeModalWidget().reject())
    assert choose(None, graph_with_outputs("Vocals"), "Song", str(tmp_path), formats.Export(),
                  lambda parent, start: "") is None
