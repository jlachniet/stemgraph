"""Helpers the canvas tests share: adding nodes, and clicking and dragging on the canvas."""

from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QGraphicsProxyWidget

from canvas.scene.inputs import INPUT_SPACING
from canvas.view.view import EditorView
from document.graph import Graph
from document.node import Node
from document.project import ViewState


def add_node(view: EditorView, key: str = "output", x: float = 0, y: float = 0) -> None:
    view.scene().add_node(key, QPointF(x, y))


def node_fields(view: EditorView) -> list:
    return [item.widget() for item in view.scene().items() if isinstance(item, QGraphicsProxyWidget)]


def drag(view: EditorView, start: QPointF, end: QPointF, modifiers=Qt.NoModifier) -> None:
    """Left-drag between two scene points, in a few steps."""
    a, b = view.mapFromScene(start), view.mapFromScene(end)
    QTest.mousePress(view.viewport(), Qt.LeftButton, modifiers, a)
    for i in range(1, 5):
        QTest.mouseMove(view.viewport(), a + (b - a) * i / 4)
    QTest.mouseRelease(view.viewport(), Qt.LeftButton, modifiers, b)


def click(view: EditorView, at: QPointF, modifiers=Qt.NoModifier) -> None:
    QTest.mouseClick(view.viewport(), Qt.LeftButton, modifiers, view.mapFromScene(at))


def stems_and_mix(view: EditorView, count: int, wired: tuple = ()):
    """Stems in a column, a Mix and an Output; the stems numbered in `wired` already feed the Mix."""
    graph = Graph()
    stems = [graph.add_node("input", 0, i * INPUT_SPACING) for i in range(count)]
    mix = graph.add_node("mix", 288, 0)
    out = graph.add_node("output", 288, 240)
    for index, stem in enumerate(wired):
        graph.connect(stems[stem].id, 0, mix.id, index)
    view.set_graph(graph, ViewState(0.5, 200, 200))
    return graph, view.scene(), stems, mix, out


def aligned_stems(count: int) -> tuple[Graph, Node]:
    """A Match Stems to Mix node of `count` stem Inputs and a mix Input, all left of it."""
    graph = Graph()
    align = graph.add_node("match_stems", 288, 0)
    reference = graph.add_node("input", 0, 0)
    graph.connect(reference.id, 0, align.id, 0)
    for i in range(1, count + 1):
        graph.add_source(graph.add_node("input", 0, i * INPUT_SPACING).id, 0, align.id)
    return graph, align
