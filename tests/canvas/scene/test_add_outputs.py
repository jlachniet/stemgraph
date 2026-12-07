from itertools import combinations

from canvas.scene.inputs import INPUT_SPACING
from canvas.view.view import EditorView
from document.graph import Graph
from document.project import ViewState


def show(view: EditorView, graph: Graph, *selected) -> None:
    view.set_graph(graph, ViewState(0.5, 200, 200))
    for node in selected:
        view.scene().node_items[node.id].setSelected(True)


def aligned_stems(count: int) -> tuple[Graph, object]:
    """An Align of `count` stems to a reference, all Inputs."""
    graph = Graph()
    align = graph.add_node("align", 288, 0)
    reference = graph.add_node("input", 0, 0)
    graph.connect(reference.id, 0, align.id, 0)
    for i in range(1, count + 1):
        graph.add_source(graph.add_node("input", 0, i * INPUT_SPACING).id, 0, align.id)
    return graph, align


def wired_outputs(graph: Graph) -> dict[int, tuple[int, int]]:
    """By Output node id, the (node id, output) wired to it."""
    return {c.dst: (c.src, c.src_output) for c in graph.connections if graph.nodes[c.dst].type_key == "output"}


def test_adds_an_output_for_each_of_an_aligns_outputs_but_the_empty_one(view):
    graph, align = aligned_stems(3)
    show(view, graph, align)
    scene = view.scene()
    before = graph.state()
    scene.add_outputs()
    wired = wired_outputs(graph)
    assert sorted(wired.values()) == [(align.id, 0), (align.id, 1), (align.id, 2)]
    assert {item.node.id for item in scene.selectedItems()} == set(wired)
    scene.undo()
    assert graph.state() == before


def test_outputs_go_right_of_the_node_in_port_order_the_first_level_with_its_port(view):
    graph, align = aligned_stems(3)
    show(view, graph, align)
    scene = view.scene()
    scene.add_outputs()
    source = scene.node_items[align.id]
    by_output = {output: scene.node_items[dst] for dst, (_, output) in wired_outputs(graph).items()}
    assert all(item.x() > source.x() + source.width for item in by_output.values())
    assert [by_output[o].y() for o in range(3)] == sorted(by_output[o].y() for o in range(3))
    assert by_output[0].inputs[0].scenePos().y() == source.outputs[0].scenePos().y()


def test_outputs_already_wired_to_an_output_are_skipped(view):
    graph, align = aligned_stems(2)
    existing = graph.add_node("output", 600, 600)
    graph.connect(align.id, 1, existing.id, 0)
    show(view, graph, align)
    scene = view.scene()
    assert scene.unmapped_outputs() == [(align.id, 0)]
    scene.add_outputs()
    assert scene.unmapped_outputs() == []
    menu = scene.selection_menu()
    assert not menu.actions()[0].isEnabled()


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
    scene.add_outputs()
    assert sorted(wired_outputs(graph).values()) == [(song.id, 0), (split.id, 0), (split.id, 1), (gain.id, 0)]
    rects = [item.sceneBoundingRect() for item in scene.node_items.values()]
    assert not any(a.intersects(b) for a, b in combinations(rects, 2))


def test_nothing_to_add_leaves_the_graph_alone(view):
    graph = Graph()
    out = graph.add_node("output", 0, 0)
    show(view, graph, out)
    scene = view.scene()
    menu = scene.selection_menu()
    assert not menu.actions()[0].isEnabled()
    scene.add_outputs()
    assert not scene.can_undo()
