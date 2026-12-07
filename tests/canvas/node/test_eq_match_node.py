from canvas.node.fields import ChoiceField
from document.graph import GRID, Graph
from document.project import ViewState


def test_match_eq_shows_its_settings_indented_once_a_phase_is_chosen(view):
    graph = Graph()
    eq = graph.add_node("eq_match", 0, 0)
    view.set_graph(graph, ViewState())
    item = view.scene().node_items[eq.id]
    assert item.suboptions == {"resolution", "max_boost"} and item.width == 9 * GRID
    (proxy,) = item.fields
    field = proxy.widget()
    assert [field.itemText(i) for i in range(field.count())] == [
        "Auto (Minimum, defaults)", "", "Linear", "Minimum", "Match per band"]
    assert field.currentData(ChoiceField.SHORT_LABEL_ROLE) == "Auto"

    field.setCurrentIndex(field.findData("minimum"))
    _, resolution, max_boost = item.fields
    assert resolution.widget().currentText() == "1/12 octave (default)"
    assert max_boost.widget().currentText() == "12 dB (default)"
    max_boost.widget().setCurrentIndex(max_boost.widget().findData("none"))
    assert graph.nodes[eq.id].values == {"phase": "minimum", "max_boost": "none"}
