from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest

from canvas.view.view import EditorView
from canvas_helpers import add_node, click, drag, node_fields
from document.graph import GRID, Graph
from document.project import ViewState


def state(view: EditorView) -> tuple:
    return view.scene().graph.state()


def node_items(view: EditorView) -> list:
    return sorted(view.scene().node_items.values(), key=lambda item: item.node.id)


def title_point(item) -> QPointF:
    return item.scenePos() + QPointF(GRID, GRID / 2)


def test_each_edit_is_one_undo_step_and_redo_replays_it(view):
    scene = view.scene()
    empty = state(view)
    add_node(view, "input")
    one = state(view)
    add_node(view, "output", 480, 0)
    two = state(view)
    scene.undo()
    assert state(view) == one and scene.can_redo()
    scene.undo()
    assert state(view) == empty and not scene.can_undo()
    scene.redo()
    scene.redo()
    assert state(view) == two and not scene.can_redo()


def test_a_new_edit_clears_redo(view):
    scene = view.scene()
    add_node(view)
    scene.undo()
    add_node(view, "input")
    assert not scene.can_redo()


def test_changing_a_setting_is_one_undo_step(view):
    scene = view.scene()
    empty = state(view)
    scene.set_setting("resampling", "exact")
    scene.set_setting("resampling", "exact")  # no change: no step
    assert scene.graph.setting("resampling") == "exact"
    scene.undo()
    assert state(view) == empty and not scene.can_undo()
    scene.redo()
    assert scene.graph.setting("resampling") == "exact"


def test_dragging_several_nodes_is_one_undo_step(view):
    add_node(view, "output", 0, 0)
    add_node(view, "output", 0, 240)
    before = state(view)
    view.scene().select_all()
    first = node_items(view)[0]
    drag(view, title_point(first), title_point(first) + QPointF(4 * GRID, 2 * GRID))
    assert [(i.node.x, i.node.y) for i in node_items(view)] == [(96, 48), (96, 288)]
    view.scene().undo()
    assert state(view) == before


def test_typing_a_name_is_one_undo_step_ending_when_the_box_is_left(view, qapp):
    add_node(view)
    before = state(view)
    proxy = node_items(view)[0].fields[0]
    click(view, proxy.sceneBoundingRect().center())
    QTest.keyClicks(qapp.focusWidget(), "Vox")
    assert view.text_field().text() == "Vox"
    click(view, QPointF(-400, -400))  # empty canvas
    assert view.text_field() is None
    view.scene().undo()
    assert state(view) == before


def test_choosing_an_algorithm_is_one_undo_step(view):
    add_node(view, "split_mid_side")
    before = state(view)
    node_fields(view)[0].setCurrentIndex(2)
    view.scene().undo()
    assert state(view) == before


def test_undo_selects_what_it_changed_and_shows_it(view):
    add_node(view, "output", 0, 0)
    add_node(view, "output", 0, 240)
    scene = view.scene()
    scene.select_all()
    scene.delete_selected()
    view.centerOn(QPointF(5000, 5000))
    scene.undo()
    assert len(scene.selectedItems()) == 2
    visible = view.mapToScene(view.viewport().rect()).boundingRect()
    assert visible.intersects(scene.nodes_rect())


def test_undo_restores_wires(view):
    add_node(view, "input", 0, 0)
    add_node(view, "output", 480, 0)
    scene = view.scene()
    a, b = node_items(view)
    scene.connect_ports(a.outputs[0], b.inputs[0])
    scene.clearSelection()
    a.setSelected(True)
    scene.delete_selected()
    assert not scene.wire_items
    scene.undo()
    assert len(scene.wire_items) == 1


def test_deleting_several_wires_into_a_mix_deletes_each(view):
    for y in (0, 96, 192):
        add_node(view, "input", 0, y)
    add_node(view, "mix", 480, 0)
    scene = view.scene()
    *inputs, mix = node_items(view)
    for item in inputs:
        scene.graph.add_source(item.node.id, 0, mix.node.id)
    scene.sync_wires()
    scene.clearSelection()
    for connection, wire in scene.wire_items.items():
        wire.setSelected(connection.src != inputs[2].node.id)
    scene.delete_selected()
    assert [c.src for c in scene.graph.connections] == [inputs[2].node.id]


def test_copy_and_paste_steps_further_each_time(view):
    add_node(view, "output", 0, 0)
    scene = view.scene()
    scene.select_all()
    scene.copy()
    scene.paste()
    scene.paste()
    assert sorted((n.x, n.y) for n in scene.graph.nodes.values()) == [(0, 0), (24, 24), (48, 48)]
    assert [item.node.id for item in scene.selectedItems()] == [3]
    scene.copy()  # a new copy starts again from its own position
    scene.paste()
    assert scene.graph.nodes[4].x == 72


def test_paste_at_a_point_and_cut(view):
    add_node(view, "input", 0, 0)
    add_node(view, "output", 480, 0)
    scene = view.scene()
    a, b = node_items(view)
    scene.connect_ports(a.outputs[0], b.inputs[0])
    scene.select_all()
    scene.cut()
    assert not scene.graph.nodes
    scene.paste(QPointF(250, 100))
    assert sorted((n.x, n.y) for n in scene.graph.nodes.values()) == [(240, 96), (720, 96)]
    assert len(scene.graph.connections) == 1
    assert len(scene.selectedItems()) == 3  # both nodes and their wire
    scene.undo()
    assert not scene.graph.nodes


def test_pasting_into_another_project(view):
    add_node(view, "output")
    view.scene().set_value(1, "name", "Vocals")
    view.scene().select_all()
    view.scene().copy()
    graph = Graph()
    graph.set_value(graph.add_node("output", 0, 0).id, "name", "Vocals")
    view.set_graph(graph, ViewState())
    assert view.scene().can_paste()
    view.scene().paste()
    assert graph.nodes[2].values["name"] == "Vocals 2"


def test_duplicate_leaves_the_clipboard_alone(view, qapp):
    qapp.clipboard().setText("hello")
    add_node(view, "output", 0, 0)
    scene = view.scene()
    scene.select_all()
    scene.duplicate()
    assert sorted((n.x, n.y) for n in scene.graph.nodes.values()) == [(0, 0), (24, 24)]
    assert qapp.clipboard().text() == "hello" and not scene.can_paste()


def selected_ids(view: EditorView) -> set:
    return {item.node.id for item in view.scene().selectedItems() if hasattr(item, "node")}


def three_nodes(view: EditorView) -> list:
    for x in (0, 480, 960):
        add_node(view, "output", x, 0)
    view.scene().clearSelection()
    view.zoom_to_fit()
    return node_items(view)


def test_click_shift_click_and_ctrl_click(view):
    a, b, c = three_nodes(view)
    click(view, title_point(a))
    assert selected_ids(view) == {1}
    click(view, title_point(b), Qt.ShiftModifier)
    click(view, title_point(b), Qt.ShiftModifier)  # Shift only adds
    assert selected_ids(view) == {1, 2}
    click(view, title_point(c), Qt.ControlModifier)
    click(view, title_point(a), Qt.ControlModifier)
    assert selected_ids(view) == {2, 3}
    click(view, title_point(b))
    assert selected_ids(view) == {2}


def test_selection_box_selects_what_it_touches(view):
    three_nodes(view)
    drag(view, QPointF(-12, -12), QPointF(500, 12))  # touches the first two
    assert selected_ids(view) == {1, 2}
    assert view._band_start is None


def test_selection_box_with_shift_adds_and_with_ctrl_toggles(view):
    a, b, c = three_nodes(view)
    a.setSelected(True)
    drag(view, QPointF(960 - 12, -12), QPointF(960 + 12, 12), Qt.ShiftModifier)
    assert selected_ids(view) == {1, 3}
    drag(view, QPointF(-12, -12), QPointF(500, 12), Qt.ControlModifier)
    assert selected_ids(view) == {2, 3}


def test_click_on_empty_canvas_and_escape_clear_the_selection(view):
    three_nodes(view)
    view.scene().select_all()
    click(view, QPointF(400, 200))
    assert not selected_ids(view)
    view.scene().select_all()
    QTest.keyClick(view, Qt.Key_Escape)
    assert not selected_ids(view)


def test_selection_box_scrolls_at_the_window_edge(view):
    add_node(view, "output", 0, 0)
    add_node(view, "output", 3000, 0)
    viewport = view.viewport()
    QTest.mousePress(viewport, Qt.LeftButton, Qt.NoModifier, QPoint(viewport.width() // 2, 10))
    QTest.mouseMove(viewport, QPoint(viewport.width() - 2, 10))
    before = view.horizontalScrollBar().value()
    view._band_scroll()
    assert view.horizontalScrollBar().value() > before
    QTest.mouseRelease(viewport, Qt.LeftButton, Qt.NoModifier, QPoint(viewport.width() - 2, 10))
