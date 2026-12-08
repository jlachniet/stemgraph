import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtTest import QTest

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


@pytest.mark.parametrize("key", NODE_TYPES)
def test_every_node_has_a_body_fitting_its_rows(view, key):
    graph = Graph()
    node = graph.add_node(key, 0, 0)
    view.set_graph(graph, ViewState())
    item = view.scene().node_items[node.id]
    rows = 1 + len(item.fields) + max(graph.input_count(node.id), len(graph.output_labels(node.id)))
    assert item.rect == QRectF(0, 0, item.rect.width(), rows * GRID) and item.rect.width() > 0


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
