from itertools import combinations

import pytest
from PySide6.QtCore import QPoint, QPointF
from PySide6.QtWidgets import QMenu

from canvas.view.view import EditorView
from canvas_helpers import aligned_stems
from document.graph import Graph
from document.node_types import NODE_TYPES
from document.project import ViewState
from strings import canvas_text


def show(view: EditorView, graph: Graph, *selected) -> None:
    view.set_graph(graph, ViewState(0.5, 200, 200))
    for node in selected:
        view.scene().node_items[node.id].setSelected(True)


def fed_by(graph: Graph, type_key: str) -> dict[int, list[tuple[int, int, int]]]:
    """By node id, for each node of a type, what feeds it: (node id, output, input), by input."""
    return {node_id: [(c.src, c.src_output, c.dst_input) for c in graph.sources(node_id)]
            for node_id, node in graph.nodes.items() if node.type_key == type_key}


def wired_outputs(graph: Graph) -> dict[int, tuple[int, int]]:
    """By Output node id, the (node id, output) wired to it."""
    return {node_id: fed[0][:2] for node_id, fed in fed_by(graph, "output").items()}


def menu_titles(menu) -> list[str]:
    return [action.text() for action in menu.actions() if not action.isSeparator()]


def menu_action(menu, *path: str):
    """The action at the end of a path of menu titles."""
    *submenus, title = path
    for name in submenus:
        menu = next(a for a in menu.actions() if a.text() == name).menu()
    return next(a for a in menu.actions() if a.text() == title)


def test_maps_each_of_a_nodes_outputs_to_an_output(view):
    graph, align = aligned_stems(3)
    show(view, graph, align)
    scene = view.scene()
    before = graph.state()
    scene.map_to("output")
    wired = wired_outputs(graph)
    assert sorted(wired.values()) == [(align.id, 0), (align.id, 1), (align.id, 2), (align.id, 3)]
    assert {item.node.id for item in scene.selectedItems()} == set(wired)
    scene.undo()
    assert graph.state() == before


def test_outputs_go_right_of_the_node_in_port_order_the_first_level_with_its_port(view):
    graph, align = aligned_stems(3)
    show(view, graph, align)
    scene = view.scene()
    scene.map_to("output")
    source = scene.node_items[align.id]
    by_output = {output: scene.node_items[dst] for dst, (_, output) in wired_outputs(graph).items()}
    assert all(item.x() > source.x() + source.width for item in by_output.values())
    assert [by_output[o].y() for o in range(4)] == sorted(by_output[o].y() for o in range(4))
    assert by_output[0].inputs[0].scenePos().y() == source.outputs[0].scenePos().y()


def test_outputs_already_wired_to_an_output_are_skipped(view):
    graph, align = aligned_stems(2)
    existing = graph.add_node("output", 600, 600)
    graph.connect(align.id, 1, existing.id, 0)
    show(view, graph, align)
    scene = view.scene()
    assert scene.mappable("output", scene.selected_sources()) == [(align.id, 0), (align.id, 2)]
    assert scene.mappable("mix", scene.selected_sources()) == [(align.id, 0), (align.id, 1), (align.id, 2)]
    scene.map_to("output")
    scene.node_items[align.id].setSelected(True)
    menu = scene.selection_menu()
    assert not menu_action(menu, canvas_text.MENU_MAP_EACH_TO, NODE_TYPES["output"].title).isEnabled()


def test_maps_every_selected_nodes_outputs_without_overlapping_anything(view):
    graph = Graph()
    song = graph.add_node("input", 0, 0)
    split = graph.add_node("split_mid_side", 288, 0)
    gain = graph.add_node("gain", 288, 120)
    graph.add_node("mix", 576, 0)  # in the way of the Split's Outputs
    graph.connect(song.id, 0, split.id, 0)
    graph.connect(song.id, 0, gain.id, 0)
    show(view, graph, split, gain, song)
    scene = view.scene()
    scene.map_to("output")
    assert sorted(wired_outputs(graph).values()) == [(song.id, 0), (split.id, 0), (split.id, 1), (gain.id, 0)]
    rects = [item.sceneBoundingRect() for item in scene.node_items.values()]
    assert not any(a.intersects(b) for a, b in combinations(rects, 2))


def test_nothing_to_map_leaves_the_graph_alone(view):
    graph = Graph()
    out = graph.add_node("output", 0, 0)
    show(view, graph, out)
    scene = view.scene()
    menu = scene.selection_menu()
    assert menu.actions()[0].text() == canvas_text.MENU_MAP_OUTPUT_TO and menu.actions()[1].isSeparator()
    assert not any(a.isEnabled() for a in menu.actions()[0].menu().actions() if not a.isSeparator())
    scene.map_to("mix")
    assert not scene.can_undo()


def test_one_output_gets_a_single_map_output_to_menu(view):
    graph = Graph()
    gain = graph.add_node("gain", 0, 0)
    show(view, graph, gain)
    menu = view.scene().selection_menu()
    assert menu.actions()[0].text() == canvas_text.MENU_MAP_OUTPUT_TO and menu.actions()[1].isSeparator()
    menu_action(menu, canvas_text.MENU_MAP_OUTPUT_TO, NODE_TYPES["mix"].title).trigger()
    assert list(fed_by(graph, "mix").values()) == [[(gain.id, 0, 0)]]


def test_mapping_all_to_one_node_wires_them_to_its_growing_inputs_in_order(view):
    graph, align = aligned_stems(3)
    show(view, graph, align)
    scene = view.scene()
    scene.map_to("mix", all_in_one=True)
    ((mix_id, fed),) = fed_by(graph, "mix").items()
    assert fed == [(align.id, 0, 0), (align.id, 1, 1), (align.id, 2, 2), (align.id, 3, 3)]
    mix, source = scene.node_items[mix_id], scene.node_items[align.id]
    assert mix.x() > source.x() + source.width
    assert mix.inputs[0].scenePos().y() == source.outputs[0].scenePos().y()
    assert [item.node.id for item in scene.selectedItems()] == [mix_id]


def test_mapping_to_other_types_makes_one_node_each_fed_through_their_main_input(view):
    graph, align = aligned_stems(2)
    show(view, graph, align)
    scene = view.scene()
    scene.map_to("gain")
    scene.clearSelection()
    scene.node_items[align.id].setSelected(True)
    scene.map_to("level_match")
    assert sorted(fed_by(graph, "gain").values()) == [[(align.id, o, 0)] for o in range(3)]
    # Into the Audio input, not the Reference
    assert sorted(fed_by(graph, "level_match").values()) == [[(align.id, o, 1)] for o in range(3)]
    scene.clearSelection()
    scene.node_items[align.id].setSelected(True)
    scene.map_to("mix")
    assert sorted(fed_by(graph, "mix").values()) == [[(align.id, o, 0)] for o in range(3)]


def test_only_types_whose_inputs_grow_can_take_all_in_one_node(view):
    graph, align = aligned_stems(2)
    show(view, graph, align)
    with pytest.raises(ValueError):
        view.scene().map_to("gain", all_in_one=True)


def test_picked_ports_are_mapped_instead_of_their_nodes_outputs(view):
    graph, align = aligned_stems(3)
    show(view, graph, align)
    scene = view.scene()
    item = scene.node_items[align.id]
    item.outputs[2].setSelected(True)
    item.outputs[0].setSelected(True)
    assert scene.selected_sources() == [(align.id, 0), (align.id, 2)]
    scene.map_to("mix", all_in_one=True)
    assert list(fed_by(graph, "mix").values()) == [[(align.id, 0, 0), (align.id, 2, 1)]]
    assert not scene.picked_ports()


def test_map_menus_offer_types_with_inputs_and_for_all_in_one_those_whose_inputs_grow(view):
    graph, align = aligned_stems(2)
    show(view, graph, align)
    menu = view.scene().selection_menu()
    each, all_in_one = menu.actions()[0].menu(), menu.actions()[1].menu()
    titles = menu_titles(each)
    assert NODE_TYPES["input"].title not in titles
    assert sorted(titles) == sorted(t.title for t in NODE_TYPES.values() if t.map_input is not None)
    assert titles[0] == NODE_TYPES["output"].title
    assert sum(action.isSeparator() for action in each.actions()) == 3  # grouped as in Add Node
    assert menu_titles(all_in_one) == [NODE_TYPES[key].title for key in ("match_stems", "mix")]


def test_a_drop_maps_to_the_chosen_type_at_the_drop_point(view):
    graph, align = aligned_stems(2)
    show(view, graph)
    scene = view.scene()
    sources = [(align.id, 0), (align.id, 1)]
    menu = QMenu()
    scene.add_map_menus(menu, sources, QPointF(960, 480))
    menu_action(menu, canvas_text.MENU_MAP_ALL_TO, NODE_TYPES["mix"].title).trigger()
    ((mix_id, fed),) = fed_by(graph, "mix").items()
    assert [s[:2] for s in fed] == sources
    assert scene.node_items[mix_id].pos() == QPointF(960, 480)
    menu_action(menu, canvas_text.MENU_MAP_EACH_TO, NODE_TYPES["mix"].title).trigger()
    assert len(fed_by(graph, "mix")) == 3


def test_a_drop_on_a_node_offers_nothing(view):
    graph, align = aligned_stems(2)
    show(view, graph)
    scene = view.scene()
    ports = scene.node_items[align.id].outputs[:2]
    scene.drop_on_canvas(ports, scene.node_items[align.id].sceneBoundingRect().center(), QPoint())
    assert not fed_by(graph, "mix") and not scene.can_undo()
