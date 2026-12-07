from PySide6.QtCore import QPointF, Qt

from canvas.view.view import EditorView
from canvas_helpers import aligned_stems, click, drag
from document.graph import GRID
from document.project import ViewState


def show_align(view: EditorView, stems: int = 3):
    """An Align of `stems` Inputs, with a Mix to its right, shown around the Align's outputs."""
    graph, align = aligned_stems(stems)
    mix = graph.add_node("mix", 720, 0)
    view.set_graph(graph, ViewState())
    scene = view.scene()
    item = scene.node_items[align.id]
    view.centerOn(item.outputs[1].scenePos())
    return graph, scene, item, scene.node_items[mix.id]


def picked(scene) -> list[int]:
    return [port.index for port in scene.picked_ports()]


def test_ctrl_click_toggles_an_output_port_and_shift_click_adds_one(view):
    graph, scene, item, _ = show_align(view)
    before = graph.state()
    outputs = item.outputs
    click(view, outputs[0].scenePos(), Qt.ControlModifier)
    click(view, outputs[2].scenePos(), Qt.ShiftModifier)
    assert picked(scene) == [0, 2]
    click(view, outputs[0].scenePos(), Qt.ControlModifier)
    click(view, outputs[2].scenePos(), Qt.ShiftModifier)
    assert picked(scene) == [2]
    assert not item.isSelected() and graph.state() == before


def test_a_click_picks_just_that_output_port(view):
    graph, scene, item, mix = show_align(view)
    before = graph.state()
    mix.setSelected(True)
    click(view, item.outputs[0].scenePos())
    assert picked(scene) == [0] and not mix.isSelected()
    click(view, item.outputs[1].scenePos(), Qt.ControlModifier)
    assert picked(scene) == [0, 1]
    click(view, item.outputs[2].scenePos())
    assert picked(scene) == [2]
    assert graph.state() == before and not scene.can_undo()


def test_a_click_on_a_port_that_cant_be_picked_changes_nothing(view):
    _, scene, item, mix = show_align(view)
    item.outputs[0].setSelected(True)
    click(view, item.outputs[-1].scenePos())  # beside the empty input
    click(view, mix.inputs[0].scenePos())
    assert picked(scene) == [0]


def test_dragging_an_output_port_still_wires_it(view):
    graph, scene, item, mix = show_align(view)
    drag(view, item.outputs[1].scenePos(), mix.inputs[0].scenePos())
    assert [(c.src_output, c.dst_input) for c in graph.sources(mix.node.id)] == [(1, 0)]
    assert not picked(scene)


def test_the_empty_inputs_output_port_cant_be_picked(view):
    _, scene, item, _ = show_align(view)
    click(view, item.outputs[-1].scenePos(), Qt.ControlModifier)
    assert item.outputs[-1].is_open and not picked(scene)


def test_a_selection_box_around_just_output_ports_picks_them_and_not_their_node(view):
    _, scene, item, _ = show_align(view)
    right, top, bottom = item.x() + item.width, item.outputs[0].scenePos().y(), item.outputs[1].scenePos().y()
    drag(view, QPointF(right + 2 * GRID, top - GRID / 2), QPointF(right - GRID / 2, bottom + GRID / 3))
    assert picked(scene) == [0, 1]
    assert not item.isSelected() and not scene.can_delete()


def test_a_selection_box_reaching_into_the_node_selects_the_node_as_before(view):
    _, scene, item, _ = show_align(view)
    right, top, bottom = item.x() + item.width, item.outputs[0].scenePos().y(), item.outputs[1].scenePos().y()
    drag(view, QPointF(right + 2 * GRID, top - GRID / 2), QPointF(right - 2 * GRID, bottom + GRID / 3))
    assert item.isSelected() and not picked(scene)


def test_clicking_a_node_clears_the_picks(view):
    _, scene, item, _ = show_align(view)
    item.outputs[0].setSelected(True)
    click(view, item.scenePos() + QPointF(GRID, GRID / 2))
    assert item.isSelected() and not picked(scene)


def test_dragging_a_picked_port_wires_all_picked_ports_into_a_mix(view):
    graph, scene, item, mix = show_align(view)
    item.outputs[2].setSelected(True)
    item.outputs[0].setSelected(True)
    drag(view, item.outputs[2].scenePos(), mix.inputs[0].scenePos())
    assert [(c.src_output, c.dst_input) for c in graph.sources(mix.node.id)] == [(0, 0), (2, 1)]
    assert not picked(scene)


def test_picked_ports_dropped_on_empty_canvas_offer_the_map_to_menu_there(view, monkeypatch):
    _, scene, item, _ = show_align(view)
    dropped = []
    monkeypatch.setattr(scene, "drop_on_canvas", lambda ports, pos, _: dropped.append((ports, pos)))
    item.outputs[0].setSelected(True)
    item.outputs[1].setSelected(True)
    drag(view, item.outputs[1].scenePos(), item.outputs[1].scenePos() + QPointF(4 * GRID, 0))
    ((ports, pos),) = dropped
    assert ports == item.outputs[:2]
    assert abs(pos.x() - (item.outputs[1].scenePos().x() + 4 * GRID)) <= 1
