import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QHelpEvent, QPalette, QValidator
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QToolTip

import theme
from canvas.node.fields import ChoiceField
from canvas.node.item import CATEGORY_STRIP
from canvas.node.sliders import LevelField, PanField
from canvas_helpers import add_node, node_fields
from document.graph import Graph
from document.node_types import NODE_TYPES
from document.project import ViewState
from theme import CATEGORY_COLORS, NODE_CATEGORIES, PLACEHOLDER_TEXT


def test_every_node_type_has_a_category_with_a_colour():
    assert set(NODE_CATEGORIES) == set(NODE_TYPES)
    assert set(NODE_CATEGORIES.values()) == set(CATEGORY_COLORS)


def test_node_is_drawn_with_its_category_strip(view, qapp):
    add_node(view, "mvsep")
    item = next(iter(view.scene().node_items.values()))
    view.centerOn(item)
    qapp.processEvents()
    image = view.viewport().grab().toImage()
    top = view.mapFromScene(item.mapToScene(QPointF(item.width / 2, CATEGORY_STRIP / 2)))
    below = view.mapFromScene(item.mapToScene(QPointF(item.width / 2, CATEGORY_STRIP + 4)))
    ratio = image.devicePixelRatio()
    assert image.pixelColor(int(top.x() * ratio), int(top.y() * ratio)) == CATEGORY_COLORS["separate"]
    assert image.pixelColor(int(below.x() * ratio), int(below.y() * ratio)) == theme.NODE_TITLE


def test_node_fields_have_transparent_backgrounds(view):
    # Otherwise the square behind each box's rounded corners shows as dark specks on the node.
    add_node(view, "input")
    fields = node_fields(view)
    assert len(fields) == 2
    assert all(field.testAttribute(Qt.WA_TranslucentBackground) for field in fields)


def test_blank_output_names_show_their_default_greyed_out(view):
    graph = Graph()
    song = graph.add_node("input", 0, 0)
    graph.set_value(song.id, "name", "Song")
    out = graph.add_node("output", 480, 0)
    view.set_graph(graph, ViewState())
    scene = view.scene()
    field = scene.node_items[out.id].name_field
    assert field.text() == "" and field.placeholderText() == "Output"
    assert field.palette().color(QPalette.PlaceholderText) == PLACEHOLDER_TEXT

    scene.connect_ports(scene.node_items[song.id].outputs[0], scene.node_items[out.id].inputs[0])
    assert field.placeholderText() == "Song"  # follows the wiring
    scene.node_items[song.id].name_field.setText("Lead")
    assert field.placeholderText() == "Lead"  # and the source's name
    field.setText("Vocals")
    assert graph.nodes[out.id].values["name"] == "Vocals"


def test_blank_input_names_show_their_file_name_greyed_out(view, tmp_path):
    graph = Graph()
    song = graph.add_node("input", 0, 0)
    view.set_graph(graph, ViewState())
    scene = view.scene()
    field = scene.node_items[song.id].name_field
    assert field.text() == "" and field.placeholderText() == "Input"
    scene.set_value(song.id, "file", str(tmp_path / "Want You Gone.mp3"))  # what choosing a file does
    assert field.placeholderText() == "Want You Gone"


def test_split_algorithm_is_a_dropdown_defaulting_to_auto(view):
    graph = Graph()
    split = graph.add_node("split_mid_side", 0, 0)
    view.set_graph(graph, ViewState())
    scene = view.scene()
    edits = []
    scene.edited.connect(lambda: edits.append(True))
    (proxy,) = scene.node_items[split.id].fields
    field = proxy.widget()
    assert isinstance(field, ChoiceField)
    # The opened list says what Auto currently stands for; the closed box just says "Auto".
    assert [field.itemText(i) for i in range(field.count())] == ["Auto (Paulus–Torcoli)", "Paulus–Torcoli", "Mid/side"]
    assert field.currentIndex() == 0 and field.currentData(ChoiceField.SHORT_LABEL_ROLE) == "Auto" and not edits
    field.setCurrentIndex(2)
    assert graph.nodes[split.id].values["algorithm"] == "mid_side" and edits
    field.setCurrentIndex(0)
    assert graph.nodes[split.id].values["algorithm"] == ""


def test_invert_channels_is_a_dropdown_defaulting_to_both(view):
    graph = Graph()
    invert = graph.add_node("invert", 0, 0)
    view.set_graph(graph, ViewState())
    (proxy,) = view.scene().node_items[invert.id].fields
    field = proxy.widget()
    assert [field.itemText(i) for i in range(field.count())] == ["Both", "Left", "Right"]
    assert field.currentIndex() == 0
    field.setCurrentIndex(2)
    assert graph.nodes[invert.id].values["channels"] == "right"


def test_map_channels_has_two_dropdowns_defaulting_to_left_and_right(view):
    graph = Graph()
    channels = graph.add_node("map_channels", 0, 0)
    view.set_graph(graph, ViewState())
    left, right = (proxy.widget() for proxy in view.scene().node_items[channels.id].fields)
    assert [left.itemText(i) for i in range(left.count())] == ["Left", "Right", "Mono"]
    assert [right.itemText(i) for i in range(right.count())] == ["Left", "Right (default)", "Mono"]
    assert (left.currentIndex(), right.currentIndex()) == (0, 1)
    left.setCurrentIndex(2)
    right.setCurrentIndex(2)
    assert graph.nodes[channels.id].values == {"left": "mono", "right": "mono"}


def test_gain_is_a_slider_and_a_number_box_kept_in_step(view):
    graph = Graph()
    gain = graph.add_node("gain", 0, 0)
    view.set_graph(graph, ViewState())
    scene = view.scene()
    (proxy,) = scene.node_items[gain.id].fields
    field = proxy.widget()
    assert isinstance(field, LevelField)
    assert field.slider.value() == 0 and field.box.value() == 0 and field.box.text() == "0.0 dB"

    # Dragging the slider is one undo step, ended when it's let go.
    field.slider.setSliderDown(True)
    field.slider.setValue(-35)
    field.slider.setValue(-60)
    assert gain.values["gain"] == "-6" and field.box.value() == -6
    assert not scene.can_redo() and scene._committed != graph.state()
    field.slider.setSliderDown(False)
    field.slider.sliderReleased.emit()
    assert scene._committed == graph.state()
    view.scene().undo()
    assert graph.nodes[gain.id].values.get("gain", "") == ""

    # A typed level beyond the slider's range leaves the slider at its end.
    field = scene.node_items[gain.id].fields[0].widget()
    field.box.setValue(-40.3)
    assert graph.nodes[gain.id].values["gain"] == "-40.3"
    assert field.slider.value() == field.slider.minimum()
    field.box.setValue(0)
    assert graph.nodes[gain.id].values["gain"] == ""  # 0 dB is the default, stored as ""


def test_a_saved_gain_shows_in_its_slider_and_box(view):
    graph = Graph()
    gain = graph.add_node("gain", 0, 0)
    graph.set_value(gain.id, "gain", "2.5")
    view.set_graph(graph, ViewState())
    field = view.scene().node_items[gain.id].fields[0].widget()
    assert field.slider.value() == 25 and field.box.value() == 2.5


def test_pan_is_a_slider_and_a_box_showing_the_side(view):
    graph = Graph()
    pan = graph.add_node("pan", 0, 0)
    view.set_graph(graph, ViewState())
    scene = view.scene()
    (proxy,) = scene.node_items[pan.id].fields
    field = proxy.widget()
    assert isinstance(field, PanField)
    assert field.slider.value() == 0 and field.box.text() == "C"

    # Dragging the slider is one undo step, ended when it's let go.
    field.slider.setSliderDown(True)
    field.slider.setValue(-10)
    field.slider.setValue(-30)
    assert pan.values["pan"] == "-30" and field.box.text() == "30L"
    assert scene._committed != graph.state()
    field.slider.setSliderDown(False)
    field.slider.sliderReleased.emit()
    assert scene._committed == graph.state()
    view.scene().undo()
    assert graph.nodes[pan.id].values.get("pan", "") == ""


@pytest.mark.parametrize("typed, stored", [("25R", "25"), ("r 25", "25"), ("L40", "-40"), ("-40", "-40"), ("c", "")])
def test_pan_box_takes_a_side_letter_or_a_signed_number(view, typed, stored):
    graph = Graph()
    pan = graph.add_node("pan", 0, 0)
    graph.set_value(pan.id, "pan", "10")
    view.set_graph(graph, ViewState())
    field = view.scene().node_items[pan.id].fields[0].widget()
    field.box.lineEdit().setText(typed)
    field.box.interpretText()
    assert graph.nodes[pan.id].values["pan"] == stored
    assert field.slider.value() == int(stored or 0)


@pytest.mark.parametrize("typed", ["120", "x", "L"])
def test_pan_box_refuses_what_is_not_a_position(view, typed):
    field = PanField("pan", "10")
    assert field.box.validate(typed, 0)[0] != QValidator.Acceptable


def test_saved_algorithm_shows_in_its_dropdown(view):
    graph = Graph()
    split = graph.add_node("split_mid_side", 0, 0)
    graph.set_value(split.id, "algorithm", "paulus_torcoli")
    view.set_graph(graph, ViewState())
    assert view.scene().node_items[split.id].fields[0].widget().currentText() == "Paulus–Torcoli"


def test_name_box_shows_its_whole_text_on_hover_only_when_cut_off(view):
    graph = Graph()
    song = graph.add_node("input", 0, 0)
    view.set_graph(graph, ViewState())
    name = view.scene().node_items[song.id].fields[0].widget()

    def hover() -> str:
        QToolTip.hideText()
        QApplication.sendEvent(name, QHelpEvent(QEvent.ToolTip, QPoint(4, 4), name.mapToGlobal(QPoint(4, 4))))
        return QToolTip.text()

    name.setText("Vocals")
    assert hover() == ""
    name.setText("A very long stem name that cannot possibly fit in the box")
    assert hover() == name.text()
    name.setText("")
    name.setPlaceholderText("Another very long name, greyed out because the box is empty")
    assert hover() == name.placeholderText()


def test_tab_moves_between_fields_in_reading_order(view):
    graph = Graph()
    below = graph.add_node("output", 480, 0)    # added first, but below and right of the others
    song = graph.add_node("input", 0, 0)
    above = graph.add_node("output", 480, -240)
    view.set_graph(graph, ViewState())
    scene = view.scene()
    name, file = scene.node_items[song.id].fields
    order = [scene.node_items[above.id].fields[0], name, file, scene.node_items[below.id].fields[0]]
    assert scene.fields_in_order() == order

    QTest.keyClick(view, Qt.Key_Tab)  # from the canvas: the first field
    seen = [scene.focusItem()]
    for _ in range(4):
        QTest.keyClick(view, Qt.Key_Tab)
        seen.append(scene.focusItem())
    assert seen == order + order[:1]  # wraps around
    QTest.keyClick(view, Qt.Key_Backtab, Qt.ShiftModifier)
    assert scene.focusItem() is order[-1]
