import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtTest import QTest

from canvas.node.fields import CheckField, ChoiceField
from canvas_helpers import click, stems_and_mix
from document.graph import GRID, Graph
from document.node import Connection
from document.node_types import NODE_TYPES
from document.project import ViewState
from theme import PORT, TARGET_PORT


@pytest.mark.parametrize("key", NODE_TYPES)
def test_hovering_over_a_nodes_title_says_what_it_does(view, key):
    graph = Graph()
    node = graph.add_node(key, 0, 0)
    view.set_graph(graph, ViewState())
    item = view.scene().node_items[node.id]
    view.centerOn(item)

    def hover(x: float, y: float) -> str:
        """The tooltip of the topmost item at a point of the node that has one, as the scene shows it."""
        return next((i.toolTip() for i in view.scene().items(item.mapToScene(QPointF(x, y))) if i.toolTip()), "")

    assert NODE_TYPES[key].tip and hover(item.width / 2, GRID / 2) == NODE_TYPES[key].tip
    assert hover(item.width / 2, item.rect.height() - 2) == ""  # only over the title
    click(view, item.mapToScene(QPointF(item.width / 2, GRID / 2)))
    assert item.isSelected()  # the title still takes clicks


def test_unchecking_align_first_hides_the_alignment_settings_and_moves_the_ports_up(view):
    graph = Graph()
    song = graph.add_node("input", 0, 0)
    subtract = graph.add_node("subtract", 240, 0)
    graph.set_value(subtract.id, "alignment", "drift")
    graph.connect(song.id, 0, subtract.id, 0)
    view.set_graph(graph, ViewState())
    scene = view.scene()
    item = scene.node_items[subtract.id]
    check, algorithm, mode, whiten, match = item.fields
    assert isinstance(check.widget(), CheckField) and check.widget().isChecked()
    assert isinstance(whiten.widget(), CheckField) and whiten.widget().isChecked()
    assert isinstance(match.widget(), CheckField) and match.widget().isChecked()  # Match level, not hidden by Align
    assert algorithm.widget().currentText() == "Drift correction"
    assert mode.widget().currentText() == "Fast"
    height, port_y = item.rect.height(), item.inputs[0].y()
    wire = scene.wire_items[Connection(song.id, 0, subtract.id, 0)]

    click(view, check.mapToScene(check.widget().rect().center()))  # on the label, not just the box
    assert graph.nodes[subtract.id].values["align"] == "off" and not check.widget().isChecked()
    assert item.fields == [check, match]
    assert not algorithm.isVisible() and not mode.isVisible() and not whiten.isVisible()
    assert item.rect.height() == height - 3 * GRID and item.inputs[0].y() == port_y - 3 * GRID
    assert wire.path().pointAtPercent(1) == wire.mapFromScene(item.inputs[0].scenePos())
    assert scene.fields_in_order()[-2:] == [check, match]  # Tab skips the hidden fields

    scene.undo()  # rebuilds the node as it was
    item = scene.node_items[subtract.id]
    assert len(item.fields) == 5 and item.rect.height() == height and item.fields[0].widget().isChecked()


def test_unchecking_whiten_stores_it_and_hides_nothing(view):
    graph = Graph()
    align = graph.add_node("align", 0, 0)
    graph.set_value(align.id, "alignment", "correlation")
    view.set_graph(graph, ViewState())
    scene = view.scene()
    item = scene.node_items[align.id]
    algorithm, precision, whiten, polarity, match = item.fields
    assert whiten.widget().isChecked()
    height = item.rect.height()

    click(view, whiten.mapToScene(whiten.widget().rect().center()))
    assert graph.nodes[align.id].values["whiten"] == "off" and not whiten.widget().isChecked()
    assert item.fields == [algorithm, precision, whiten, polarity, match] and item.rect.height() == height


def test_checking_an_aligns_match_level_stores_it(view):
    graph = Graph()
    align = graph.add_node("align", 0, 0)
    view.set_graph(graph, ViewState())
    _, match = view.scene().node_items[align.id].fields
    assert not match.widget().isChecked()

    click(view, match.mapToScene(match.widget().rect().center()))
    assert graph.nodes[align.id].values["match_level"] == "on" and match.widget().isChecked()
    click(view, match.mapToScene(match.widget().rect().center()))
    assert graph.nodes[align.id].values["match_level"] == "" and not graph.nodes[align.id].is_on("match_level")


def test_correlation_shows_its_precision_and_drift_correction_its_mode_below_it(view):
    graph = Graph()
    align = graph.add_node("align", 0, 0)
    graph.set_value(align.id, "alignment", "correlation")
    view.set_graph(graph, ViewState())
    scene = view.scene()
    item = scene.node_items[align.id]
    algorithm, precision, whiten, polarity, match = item.fields
    # Better choices come later in a list, so the default, Sub-sample, isn't first and says it's the default.
    assert [precision.widget().itemText(i) for i in range(precision.widget().count())] == [
        "Whole sample", "Sub-sample (default)"]
    assert precision.widget().currentData(ChoiceField.SHORT_LABEL_ROLE) == "Sub-sample"
    height, algorithm_y, precision_y = item.rect.height(), algorithm.y(), precision.y()
    precision.widget().setCurrentIndex(precision.widget().findData("whole_sample"))
    assert graph.nodes[align.id].values["precision"] == "whole_sample" and len(item.fields) == 5

    field = algorithm.widget()
    field.setCurrentIndex(field.findData("drift"))
    assert graph.nodes[align.id].values["alignment"] == "drift"
    assert len(item.fields) == 5 and item.fields[0] is algorithm and algorithm.y() == algorithm_y  # the box stays put
    mode = item.fields[1]
    assert mode is not precision and mode.y() == precision_y and item.rect.height() == height  # in its place
    assert [mode.widget().itemText(i) for i in range(mode.widget().count())] == ["Fast", "Exhaustive"]
    mode.widget().setCurrentIndex(mode.widget().findData("exhaustive"))
    assert graph.nodes[align.id].values["drift"] == "exhaustive" and len(item.fields) == 5

    field.setCurrentIndex(field.findData("correlation"))
    assert item.fields[1] is precision and precision.widget().currentData() == "whole_sample"


def test_alignment_settings_show_once_an_algorithm_is_chosen_by_name(view):
    graph = Graph()
    align = graph.add_node("align", 0, 0)
    view.set_graph(graph, ViewState())
    scene = view.scene()
    item = scene.node_items[align.id]
    proxy, match = item.fields  # Auto stands for the default settings too, but not for Match level
    field = proxy.widget()
    # The opened list says Auto is the default settings, and a separator sets it apart from the others.
    assert [field.itemText(i) for i in range(field.count())] == [
        "Auto (Drift correction, defaults)", "", "Correlation", "Drift correction"]
    assert field.currentData(ChoiceField.SHORT_LABEL_ROLE) == "Auto"
    height = item.rect.height()

    field.setCurrentIndex(field.findData("drift"))
    assert len(item.fields) == 5 and item.rect.height() == height + 3 * GRID
    item.fields[1].widget().setCurrentIndex(1)  # Exhaustive
    item.fields[2].widget().click()  # Whiten
    assert graph.nodes[align.id].values["drift"] == "exhaustive" and graph.nodes[align.id].values["whiten"] == "off"

    field.setCurrentIndex(field.findData(""))  # resets the settings, which choosing drift correction shows again
    assert graph.nodes[align.id].values == {"alignment": ""} and item.fields == [proxy, match]
    field.setCurrentIndex(field.findData("drift"))
    assert item.fields[1].widget().currentData() == "" and item.fields[2].widget().isChecked()
    assert len(item.fields) == 5


@pytest.mark.parametrize("key", NODE_TYPES)
def test_every_node_has_a_body_fitting_its_rows(view, key):
    graph = Graph()
    node = graph.add_node(key, 0, 0)
    view.set_graph(graph, ViewState())
    item = view.scene().node_items[node.id]
    rows = 1 + len(item.fields) + max(graph.input_count(node.id), len(graph.output_labels(node.id)))
    assert item.rect == QRectF(0, 0, item.rect.width(), rows * GRID) and item.rect.width() > 0


def test_align_audio_inputs_grow_each_with_an_output_beside_it(view):
    graph = Graph()
    ref, a, b = graph.add_node("input", 0, 0), graph.add_node("input", 0, 96), graph.add_node("input", 0, 192)
    align = graph.add_node("align", 240, 0)
    out = graph.add_node("output", 480, 0)
    view.set_graph(graph, ViewState())
    scene = view.scene()
    item = scene.node_items[align.id]
    assert [port.is_open for port in item.inputs] == [False, True] and len(item.outputs) == 1  # the empty one's
    assert item.outputs[0].is_open
    height = item.rect.height()
    scene.connect_ports(scene.node_items[ref.id].outputs[0], item.inputs[0])
    assert len(item.inputs) == 2 and len(item.outputs) == 1  # the reference has no output
    scene.connect_ports(scene.node_items[a.id].outputs[0], item.inputs[1])
    scene.connect_ports(scene.node_items[b.id].outputs[0], item.inputs[2])
    assert [port.is_open for port in item.inputs] == [False, False, False, True]
    assert len(item.outputs) == 3 and item.rect.height() == height + 2 * GRID
    assert [port.is_open for port in item.outputs] == [False, False, True]  # only the empty input's
    assert [port.y() for port in item.outputs] == [port.y() for port in item.inputs[1:]]  # beside its input
    scene.connect_ports(item.outputs[1], scene.node_items[out.id].inputs[0])
    scene.wire_items[Connection(a.id, 0, align.id, 1)].setSelected(True)
    scene.delete_selected()
    assert len(item.inputs) == 3 and len(item.outputs) == 2
    assert [port.is_open for port in item.outputs] == [False, True]
    wire = scene.wire_items[Connection(align.id, 0, out.id, 0)]  # moved up with its input
    assert wire.src is item.outputs[0] and item.outputs[0].y() == item.inputs[1].y()
    scene.undo()
    item = scene.node_items[align.id]
    assert len(item.outputs) == 3 and scene.wire_items[Connection(align.id, 1, out.id, 0)].src is item.outputs[1]


def test_a_wire_from_aligns_empty_output_waits_for_its_input_which_fills_the_port(view):
    graph = Graph()
    stem = graph.add_node("input", 0, 0)
    align = graph.add_node("align", 240, 0)
    out = graph.add_node("output", 480, 0)
    view.set_graph(graph, ViewState())
    scene = view.scene()
    item = scene.node_items[align.id]
    scene.connect_ports(item.outputs[0], scene.node_items[out.id].inputs[0])
    assert item.outputs[0].is_open  # connected, but nothing comes out until its input is
    scene.connect_ports(scene.node_items[stem.id].outputs[0], item.inputs[1])
    assert [port.is_open for port in item.outputs] == [False, True]
    assert scene.wire_items[Connection(align.id, 0, out.id, 0)].src is item.outputs[0]


def test_mix_inputs_grow_and_shrink_with_its_wires(view):
    graph = Graph()
    a, b = graph.add_node("input", 0, 0), graph.add_node("input", 0, 96)
    mix = graph.add_node("mix", 240, 0)
    view.set_graph(graph, ViewState())
    scene = view.scene()
    item = scene.node_items[mix.id]
    assert [port.is_open for port in item.inputs] == [True]  # just the empty input
    height = item.rect.height()
    scene.connect_ports(scene.node_items[a.id].outputs[0], item.inputs[0])
    assert len(item.inputs) == 2
    scene.connect_ports(scene.node_items[b.id].outputs[0], item.inputs[1])
    assert len(item.inputs) == 3
    assert [port.is_open for port in item.inputs] == [False, False, True]  # only the new empty one
    assert item.rect.height() == height + 2 * GRID
    scene.wire_items[Connection(a.id, 0, mix.id, 0)].setSelected(True)
    scene.delete_selected()
    assert len(item.inputs) == 2
    assert scene.wire_items[Connection(b.id, 0, mix.id, 0)].dst is item.inputs[0]  # moved up to close the gap


def test_open_dropdown_is_drawn_above_ports_and_other_nodes(view):
    graph = Graph()
    split = graph.add_node("split_mid_side", 0, 0)
    graph.add_node("output", 216, 0)  # right next to it, where the opened list overlaps
    view.set_graph(graph, ViewState())
    item = view.scene().node_items[split.id]
    proxy = item.fields[0]
    others = [i for i in view.scene().node_items.values() if i is not item]
    proxy.widget().showPopup()
    assert all(item.zValue() > other.zValue() for other in others)
    assert all(proxy.zValue() > port.zValue() for port in item.inputs + item.outputs)
    proxy.widget().hidePopup()
    assert item.zValue() == proxy.zValue() == 0


def test_ports_grow_and_shrink_smoothly(view):
    graph, scene, stems, mix, _ = stems_and_mix(view, 1)
    port = scene.node_items[mix.id].inputs[0]
    scene.show_targets([scene.node_items[stems[0].id].outputs[0]])
    assert port.scale() < 1.25 and port.pen().color() != TARGET_PORT  # on its way
    QTest.qWait(250)
    assert port.scale() == 1.25 and port.pen().color() == TARGET_PORT  # the empty input's ring
    scene.show_targets([])
    QTest.qWait(250)
    assert port.scale() == 1 and port.pen().color() == PORT
