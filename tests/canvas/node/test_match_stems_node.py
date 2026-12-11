"""The Match Stems to Mix node on the canvas: its alignment settings, which show and hide others, and its stems."""

from canvas.node.fields import CheckField, ChoiceField
from canvas_helpers import click
from document.graph import GRID, Graph
from document.node import Connection
from document.project import ViewState


def test_already_aligned_hides_the_alignment_settings_and_moves_the_ports_up(view):
    graph = Graph()
    song = graph.add_node("input", 0, 0)
    node = graph.add_node("match_stems", 240, 0)
    graph.set_value(node.id, "alignment", "drift")
    graph.connect(song.id, 0, node.id, 0)
    view.set_graph(graph, ViewState())
    scene = view.scene()
    item = scene.node_items[node.id]
    algorithm, mode, whiten, cuts, polarity, match = item.fields
    assert isinstance(whiten.widget(), CheckField) and whiten.widget().isChecked()
    assert isinstance(cuts.widget(), CheckField) and cuts.widget().isChecked() and cuts.widget().text() == "Find cuts"
    assert isinstance(match.widget(), CheckField) and match.widget().isChecked()  # Match level, never hidden
    assert algorithm.widget().currentText() == "Drift correction"
    assert mode.widget().currentText() == "Fast" and polarity.widget().currentText() == "Match"
    height, port_y = item.rect.height(), item.inputs[0].y()
    wire = scene.wire_items[Connection(song.id, 0, node.id, 0)]

    algorithm.widget().setCurrentIndex(algorithm.widget().findData("aligned"))
    assert graph.nodes[node.id].values["alignment"] == "aligned"
    assert item.fields == [algorithm, match]
    assert not mode.isVisible() and not whiten.isVisible() and not cuts.isVisible() and not polarity.isVisible()
    assert item.rect.height() == height - 4 * GRID and item.inputs[0].y() == port_y - 4 * GRID
    assert wire.path().pointAtPercent(1) == wire.mapFromScene(item.inputs[0].scenePos())
    assert scene.fields_in_order()[-2:] == [algorithm, match]  # Tab skips the hidden fields

    scene.undo()  # rebuilds the node as it was
    item = scene.node_items[node.id]
    assert len(item.fields) == 6 and item.rect.height() == height


def test_unchecking_whiten_stores_it_and_hides_nothing(view):
    graph = Graph()
    node = graph.add_node("match_stems", 0, 0)
    graph.set_value(node.id, "alignment", "correlation")
    view.set_graph(graph, ViewState())
    scene = view.scene()
    item = scene.node_items[node.id]
    algorithm, precision, whiten, cuts, polarity, match = item.fields
    assert whiten.widget().isChecked()
    height = item.rect.height()

    click(view, whiten.mapToScene(whiten.widget().rect().center()))  # on the label, not just the box
    assert graph.nodes[node.id].values["whiten"] == "off" and not whiten.widget().isChecked()
    assert item.fields == [algorithm, precision, whiten, cuts, polarity, match] and item.rect.height() == height


def test_unchecking_find_cuts_stores_it_and_hides_nothing(view):
    graph = Graph()
    node = graph.add_node("match_stems", 0, 0)
    graph.set_value(node.id, "alignment", "drift")
    view.set_graph(graph, ViewState())
    item = view.scene().node_items[node.id]
    fields = item.fields
    cuts = fields[3]
    assert cuts.widget().isChecked() and cuts.widget().toolTip()
    height = item.rect.height()

    click(view, cuts.mapToScene(cuts.widget().rect().center()))
    assert graph.nodes[node.id].values["cuts"] == "off" and not graph.nodes[node.id].is_on("cuts")
    assert item.fields == fields and item.rect.height() == height
    click(view, cuts.mapToScene(cuts.widget().rect().center()))
    assert graph.nodes[node.id].values["cuts"] == "" and graph.nodes[node.id].is_on("cuts")


def test_unchecking_match_level_stores_it(view):
    graph = Graph()
    node = graph.add_node("match_stems", 0, 0)
    view.set_graph(graph, ViewState())
    _, match = view.scene().node_items[node.id].fields
    assert match.widget().isChecked()

    click(view, match.mapToScene(match.widget().rect().center()))
    assert graph.nodes[node.id].values["match"] == "off" and not match.widget().isChecked()
    click(view, match.mapToScene(match.widget().rect().center()))
    assert graph.nodes[node.id].values["match"] == "" and graph.nodes[node.id].is_on("match")


def test_correlation_shows_its_precision_and_drift_correction_its_mode_below_it(view):
    graph = Graph()
    align = graph.add_node("match_stems", 0, 0)
    graph.set_value(align.id, "alignment", "correlation")
    view.set_graph(graph, ViewState())
    scene = view.scene()
    item = scene.node_items[align.id]
    algorithm, precision, whiten, cuts, polarity, match = item.fields
    # Better choices come later in a list, so the default, Sub-sample, isn't first and says it's the default.
    assert [precision.widget().itemText(i) for i in range(precision.widget().count())] == [
        "Whole sample", "Sub-sample (default)"]
    assert precision.widget().currentData(ChoiceField.SHORT_LABEL_ROLE) == "Sub-sample"
    height, algorithm_y, precision_y = item.rect.height(), algorithm.y(), precision.y()
    precision.widget().setCurrentIndex(precision.widget().findData("whole_sample"))
    assert graph.nodes[align.id].values["precision"] == "whole_sample" and len(item.fields) == 6

    field = algorithm.widget()
    field.setCurrentIndex(field.findData("drift"))
    assert graph.nodes[align.id].values["alignment"] == "drift"
    assert len(item.fields) == 6 and item.fields[0] is algorithm and algorithm.y() == algorithm_y  # the box stays put
    mode = item.fields[1]
    assert mode is not precision and mode.y() == precision_y and item.rect.height() == height  # in its place
    assert [mode.widget().itemText(i) for i in range(mode.widget().count())] == ["Fast", "Exhaustive"]
    mode.widget().setCurrentIndex(mode.widget().findData("exhaustive"))
    assert graph.nodes[align.id].values["drift"] == "exhaustive" and len(item.fields) == 6

    field.setCurrentIndex(field.findData("correlation"))
    assert item.fields[1] is precision and precision.widget().currentData() == "whole_sample"


def test_alignment_settings_show_once_an_algorithm_is_chosen_by_name(view):
    graph = Graph()
    align = graph.add_node("match_stems", 0, 0)
    view.set_graph(graph, ViewState())
    scene = view.scene()
    item = scene.node_items[align.id]
    proxy, match = item.fields  # Auto stands for the default settings too, but not for Match level
    field = proxy.widget()
    # The opened list says Auto is the default settings, and a separator sets it apart from the others.
    assert [field.itemText(i) for i in range(field.count())] == [
        "Auto (Drift correction, defaults)", "", "Already aligned", "Correlation", "Drift correction"]
    assert field.currentData(ChoiceField.SHORT_LABEL_ROLE) == "Auto"
    height = item.rect.height()

    field.setCurrentIndex(field.findData("drift"))
    assert len(item.fields) == 6 and item.rect.height() == height + 4 * GRID
    item.fields[1].widget().setCurrentIndex(1)  # Exhaustive
    item.fields[2].widget().click()  # Whiten
    assert graph.nodes[align.id].values["drift"] == "exhaustive" and graph.nodes[align.id].values["whiten"] == "off"

    field.setCurrentIndex(field.findData(""))  # resets the settings, which choosing drift correction shows again
    assert graph.nodes[align.id].values == {"alignment": ""} and item.fields == [proxy, match]
    field.setCurrentIndex(field.findData("drift"))
    assert item.fields[1].widget().currentData() == "" and item.fields[2].widget().isChecked()
    assert len(item.fields) == 6


def test_auto_alignment_says_already_aligned_when_every_stem_is_known_to_be(view):
    graph = Graph()
    song, other = graph.add_node("input", 0, 0), graph.add_node("input", 0, 96)
    vocals = graph.add_node("gain", 0, 192)  # keeps the song's timing
    node = graph.add_node("match_stems", 240, 0)
    graph.connect(song.id, 0, vocals.id, 0)
    view.set_graph(graph, ViewState())
    scene = view.scene()
    field = scene.node_items[node.id].fields[0].widget()

    def auto() -> str:
        return field.itemText(field.findData(""))

    assert auto() == "Auto (Drift correction, defaults)"  # no stems yet
    scene.connect_ports(scene.node_items[song.id].outputs[0], scene.node_items[node.id].inputs[0])
    scene.connect_ports(scene.node_items[vocals.id].outputs[0], scene.node_items[node.id].inputs[1])
    assert auto() == "Auto (Already aligned)"
    scene.connect_ports(scene.node_items[other.id].outputs[0], scene.node_items[node.id].inputs[2])
    assert auto() == "Auto (Drift correction, defaults)"
    scene.undo()
    assert scene.node_items[node.id].fields[0].widget().itemText(0) == "Auto (Already aligned)"


def test_stem_inputs_grow_each_with_an_output_beside_it(view):
    graph = Graph()
    mix, a, b = graph.add_node("input", 0, 0), graph.add_node("input", 0, 96), graph.add_node("input", 0, 192)
    node = graph.add_node("match_stems", 240, 0)
    out = graph.add_node("output", 480, 0)
    view.set_graph(graph, ViewState())
    scene = view.scene()
    item = scene.node_items[node.id]
    assert [port.is_open for port in item.inputs] == [False, True] and len(item.outputs) == 1  # the residual
    height = item.rect.height()
    scene.connect_ports(scene.node_items[mix.id].outputs[0], item.inputs[0])
    assert len(item.inputs) == 2 and len(item.outputs) == 1
    scene.connect_ports(scene.node_items[a.id].outputs[0], item.inputs[1])
    scene.connect_ports(scene.node_items[b.id].outputs[0], item.inputs[2])
    assert [port.is_open for port in item.inputs] == [False, False, False, True]
    assert len(item.outputs) == 3 and item.rect.height() == height + 2 * GRID
    assert not any(port.is_open for port in item.outputs)
    assert [port.y() for port in item.outputs] == [port.y() for port in item.inputs[:3]]  # beside its input
    scene.connect_ports(item.outputs[2], scene.node_items[out.id].inputs[0])
    scene.wire_items[Connection(a.id, 0, node.id, 1)].setSelected(True)
    scene.delete_selected()
    assert len(item.inputs) == 3 and len(item.outputs) == 2
    wire = scene.wire_items[Connection(node.id, 1, out.id, 0)]  # moved up with its input
    assert wire.src is item.outputs[1] and item.outputs[1].y() == item.inputs[1].y()
    scene.undo()
    item = scene.node_items[node.id]
    assert len(item.outputs) == 3 and scene.wire_items[Connection(node.id, 2, out.id, 0)].src is item.outputs[2]
