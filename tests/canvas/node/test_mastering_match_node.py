from canvas.node.fields import CheckField, ChoiceField
from canvas_helpers import click
from document.graph import GRID, Graph
from document.project import ViewState


def test_match_mastering_shows_its_eq_settings_under_match_eq_until_it_is_unchecked(view):
    graph = Graph()
    mastering = graph.add_node("mastering_match", 0, 0)
    view.set_graph(graph, ViewState())
    scene = view.scene()
    item = scene.node_items[mastering.id]
    assert item.suboptions == {"phase", "resolution", "max_boost"} and item.width == 9 * GRID
    eq, phase, dynamics = item.fields
    assert isinstance(eq.widget(), CheckField) and eq.widget().text() == "Match EQ" and eq.widget().isChecked()
    assert isinstance(phase.widget(), ChoiceField) and phase.x() > eq.x()
    assert dynamics.widget().text() == "Match dynamics" and dynamics.widget().isChecked()
    height = item.rect.height()

    click(view, eq.mapToScene(eq.widget().rect().center()))
    assert graph.nodes[mastering.id].values == {"eq": "off"}
    assert item.fields == [eq, dynamics] and not phase.isVisible()
    assert item.rect.height() == height - GRID
