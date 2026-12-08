from PySide6.QtCore import QPointF

from canvas_helpers import aligned_stems
from document.graph import GRID, Graph
from document.project import ViewState


def label_tip(item, output: int) -> str:
    """The tip shown while hovering over the middle of an output's label."""
    row = item.first_port_row + item.output_rows[output]
    point = item.scenePos() + QPointF(item.width * 3 / 4, GRID * (row + 0.5))
    return next((i.toolTip() for i in item.scene().items(point) if i.toolTip()), "")


def test_stem_outputs_name_what_feeds_their_inputs_over_the_port_and_label(view):
    graph, align = aligned_stems(2)
    stems = [c.src for c in graph.sources(align.id)][1:]
    graph.set_value(stems[0], "name", "Drums")
    graph.set_value(stems[1], "name", "Bass")
    view.set_graph(graph, ViewState())
    item = view.scene().node_items[align.id]
    assert [port.toolTip() for port in item.outputs] == ["", "Drums", "Bass"]  # none on the residual
    assert [label_tip(item, output) for output in range(3)] == ["", "Drums", "Bass"]
    view.scene().set_value(stems[0], "name", "Kick")
    assert item.outputs[1].toolTip() == label_tip(item, 1) == "Kick"


def test_a_stem_output_beside_the_residual_names_its_stem(view):
    graph = Graph()
    song = graph.add_node("input", 0, 0)
    vocals = graph.add_node("input", 0, 120)
    subtract = graph.add_node("match_stems", 288, 0)
    graph.set_value(song.id, "name", "Song")
    graph.set_value(vocals.id, "name", "Vocals")
    graph.connect(song.id, 0, subtract.id, 0)
    graph.add_source(vocals.id, 0, subtract.id)
    view.set_graph(graph, ViewState())
    item = view.scene().node_items[subtract.id]
    assert [port.toolTip() for port in item.outputs] == ["", "Vocals"]
    assert label_tip(item, 1) == "Vocals"


def test_nodes_without_an_output_per_input_have_no_output_tips(view):
    graph, _ = aligned_stems(2)
    mix = graph.add_node("mix", 600, 0)
    graph.add_source(1, 0, mix.id)
    view.set_graph(graph, ViewState())
    item = view.scene().node_items[mix.id]
    assert not item.outputs[0].toolTip() and not label_tip(item, 0)
