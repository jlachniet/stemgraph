from PySide6.QtCore import Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QApplication

from canvas.node import separate
from canvas.node.fields import CAPTION_GAP, CHOICE_CHROME
from canvas.node.separate import SEPARATE_MAX_WIDTH
from canvas.view.view import EditorView
from canvas_helpers import add_node
from document.graph import GRID, Graph
from document.node import Connection
from document.node_types import NODE_TYPES
from document.project import ViewState
from separation.mvsep.catalog import catalog
from separation.mvsep.models import resolve_outputs
from strings import node_text


def separate_item(view: EditorView, x: float = 0):
    add_node(view, "mvsep", x)
    scene = view.scene()
    node = next(n for n in scene.graph.nodes.values() if n.type_key == "mvsep" and n.x == x)
    return scene, node.id


def row_names(scene, node_id) -> list[str]:
    return list(scene.node_items[node_id].separate_rows)


def settle(qapp) -> None:
    qapp.processEvents()  # fields act once their own signal has finished


def test_separate_node_says_it_is_paid(view):
    scene, node_id = separate_item(view)
    item = scene.node_items[node_id]
    assert item.toolTip() == node_text.PAID_TIP
    assert item.width == NODE_TYPES["mvsep"].width * GRID


def test_separate_node_while_mvsep_s_models_are_unknown(view):
    scene, node_id = separate_item(view)
    assert row_names(scene, node_id) == ["note"]
    assert scene.node_items[node_id].field_items["note"].widget().text() == node_text.MVSEP_MODELS_LOADING
    catalog().failed = True
    catalog().changed.emit()
    assert scene.node_items[node_id].field_items["note"].widget().text() == node_text.MVSEP_MODELS_UNAVAILABLE


def test_choosing_a_category_and_model_sets_the_outputs(view, models, qapp):
    scene, node_id = separate_item(view)
    assert row_names(scene, node_id) == ["category", "model"]
    assert scene.node_items[node_id].outputs == []
    category = scene.node_items[node_id].field_items["category"].widget()
    category.setCurrentIndex(category.findData("Vocals / Instrumental"))
    settle(qapp)
    node = scene.graph.nodes[node_id]
    first = dict(models.groups())["Vocals / Instrumental"][0]
    assert node.values["model"] == first.id and node.values["model_name"] == first.name
    assert node.outputs == tuple(resolve_outputs(first, {}))
    assert len(scene.node_items[node_id].outputs) == len(node.outputs)

    scene.choose_model(node_id, "12")  # MDX-B Karaoke
    node = scene.graph.nodes[node_id]
    assert [key for key, _ in node.outputs] == ["instrum", "vocalslead"]
    assert row_names(scene, node_id) == ["category", "model", "add_opt1"]
    assert node.values["add_opt1"] == "0"  # its default, saved as chosen


def test_an_option_that_changes_the_outputs_keeps_wires_on_the_same_stems(view, models, qapp):
    scene, node_id = separate_item(view)
    scene.choose_model(node_id, "12")
    add_node(view, "output", 480, 0)
    out = next(n.id for n in scene.graph.nodes.values() if n.type_key == "output")
    scene.graph.connect(node_id, 1, out, 0)  # vocalslead
    scene.sync_wires()
    scene.commit()
    option = scene.node_items[node_id].field_items["add_opt1"].widget()
    option.setCurrentIndex(option.findData("1"))
    settle(qapp)
    node = scene.graph.nodes[node_id]
    assert len(node.outputs) == 5
    assert scene.graph.sources(out) == [Connection(node_id, [k for k, _ in node.outputs].index("vocalslead"), out, 0)]
    assert len(scene.wire_items) == 1

    scene.undo()  # one step: the option and the outputs together
    node = scene.graph.nodes[node_id]
    assert node.values["add_opt1"] == "0" and len(node.outputs) == 2
    assert scene.graph.sources(out) == [Connection(node_id, 1, out, 0)]


def test_options_that_apply_only_to_some_choices(view, models):
    scene, node_id = separate_item(view)
    scene.choose_model(node_id, "40")
    assert row_names(scene, node_id) == ["category", "model", "add_opt1", "add_opt2"]
    scene.set_option(node_id, "add_opt1", "171")
    assert row_names(scene, node_id) == ["category", "model", "add_opt1", "add_opt2", "add_opt3"]
    scene.set_option(node_id, "add_opt3", "1")
    assert "vocals-fullness-level-1" in dict(scene.graph.nodes[node_id].outputs)


def test_suboptions_are_indented_one_cell_however_deeply_nested(view):
    add_node(view, "align")
    add_node(view, "subtract", 0, 240)
    align, subtract = view.scene().node_items.values()
    assert align.suboptions == {"precision", "drift", "whiten", "polarity"}
    assert subtract.suboptions == {"alignment", "precision", "drift", "whiten"}
    fields = subtract.field_items
    assert fields["whiten"].x() == fields["align"].x() + GRID  # nested twice, under Algorithm under Align first
    assert fields["match"].x() == fields["align"].x()


def test_every_mvsep_model_option_is_indented_under_model(view, models):
    scene, node_id = separate_item(view)
    scene.choose_model(node_id, "40")
    scene.set_option(node_id, "add_opt1", "171")  # shows add_opt3, nested under add_opt1, still one cell in
    item = scene.node_items[node_id]
    assert item.suboptions == {"add_opt1", "add_opt2", "add_opt3"}


def test_mvsep_node_is_as_wide_as_its_model_needs(view, models, monkeypatch):
    scene, node_id = separate_item(view)
    for model in models.models:
        scene.choose_model(node_id, model.id)
        item = scene.node_items[node_id]
        assert item.width % GRID == 0
        assert NODE_TYPES["mvsep"].width * GRID <= item.width <= SEPARATE_MAX_WIDTH * GRID

    # Uncapped (the test font may be wide enough to reach the cap), every choice fits, with no cell to spare.
    monkeypatch.setattr(separate, "SEPARATE_MAX_WIDTH", 100)
    for model in models.models:
        scene.choose_model(node_id, model.id)
        item = scene.node_items[node_id]
        spare = []
        for name in item.separate_rows:
            proxy = item.field_items[name]
            widest = max(item._text_width(proxy.widget().itemText(i)) for i in range(proxy.widget().count()))
            assert proxy.widget().width() >= widest + CHOICE_CHROME
            spare.append(proxy.widget().width() - CHOICE_CHROME - widest)
        assert item.width == NODE_TYPES["mvsep"].width * GRID or min(spare) < GRID


def test_captions_are_not_cut_short(view):
    add_node(view, "output")
    item = next(iter(view.scene().node_items.values()))
    room = item._box_left("name") - 8 - CAPTION_GAP
    metrics = QFontMetrics(QApplication.font())
    assert metrics.elidedText(node_text.NAME_CAPTION, Qt.ElideRight, room) == node_text.NAME_CAPTION


def test_a_model_mvsep_no_longer_offers_is_shown_but_fixed(view, models):
    graph = Graph()
    node = graph.add_node("mvsep", 0, 0)
    graph.set_value(node.id, "model", "999")
    graph.set_value(node.id, "model_name", "Old Model")
    graph.set_outputs(node.id, [("vocals", "Vocals")])
    view.set_graph(graph, ViewState())
    item = view.scene().node_items[node.id]
    field = item.field_items["model"].widget()
    assert item.separate_rows == ["model"] and not field.isEnabled()
    assert field.currentText() == node_text.MODEL_REMOVED.format(name="Old Model")
    assert len(item.outputs) == 1  # its wires stay


def test_the_info_button_opens_the_models_page_in_the_browser(view, models, monkeypatch):
    opened = []
    monkeypatch.setattr(separate.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    scene, node_id = separate_item(view)
    item = scene.node_items[node_id]
    assert not item.help_button.isEnabled()  # no model chosen yet
    scene.choose_model(node_id, "40")
    item = scene.node_items[node_id]
    button, chooser = item.help_button, item.field_items["model"].widget()
    assert button.isEnabled() and button.toolTip() == node_text.MODEL_HELP_TIP
    category = item.field_items["category"]
    right = item.field_items["model"].x() + chooser.width() + separate.HELP_GAP + button.width()
    assert right == category.x() + category.widget().width()  # it ends where the fields above and below do
    button.click()
    assert opened == ["https://mvsep.com/algorithms/34?lang=en"]

    scene.choose_model(node_id, "26")  # MVSEP has no page about it
    button = scene.node_items[node_id].help_button
    assert not button.isEnabled() and button.toolTip() == node_text.MODEL_NO_HELP_TIP


def test_a_model_no_longer_offered_has_no_info_page(view, models):
    graph = Graph()
    node = graph.add_node("mvsep", 0, 0)
    graph.set_value(node.id, "model", "999")
    graph.set_value(node.id, "model_name", "Old Model")
    view.set_graph(graph, ViewState())
    assert not view.scene().node_items[node.id].help_button.isEnabled()


def test_a_known_model_shows_while_the_list_is_loading(view):
    graph = Graph()
    node = graph.add_node("mvsep", 0, 0)
    graph.set_value(node.id, "model", "40")
    graph.set_value(node.id, "model_name", "BS Roformer")
    view.set_graph(graph, ViewState())
    item = view.scene().node_items[node.id]
    assert item.separate_rows == ["model", "note"]
    assert item.field_items["model"].widget().currentText() == "BS Roformer"
