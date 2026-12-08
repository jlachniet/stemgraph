from PySide6.QtCore import QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication, QComboBox, QGraphicsProxyWidget

from canvas.node.fields import MAX_LIST_ROWS, ChoiceField
from canvas.view.view import EditorView
from canvas.view.zoom import FIT_MARGIN
from canvas_helpers import add_node, stems_and_mix
from document.graph import Graph
from document.project import ViewState
from theme import FIELD_STYLE


def on_screen(view: EditorView) -> QRect:
    """Where all the nodes are drawn, in viewport pixels."""
    return view.mapFromScene(view.scene().nodes_rect()).boundingRect()


def wheel(view: EditorView, at: QPoint, notches: int = 1) -> None:
    """Turn the mouse wheel over viewport point `at`: up (away from you) for positive notches."""
    position = QPointF(at)
    QApplication.sendEvent(view.viewport(), QWheelEvent(
        position, QPointF(view.viewport().mapToGlobal(at)), QPoint(), QPoint(0, 120 * notches), Qt.NoButton,
        Qt.NoModifier, Qt.NoScrollPhase, False))


def test_the_wheel_zooms_the_canvas(view):
    wheel(view, QPoint(400, 300))
    assert view.view_state().zoom > 1.0


def open_long_dropdown(view: EditorView, qapp, current: int = 0):
    """Put a dropdown of 30 choices in the scene and open it; return it and its opened list's item."""
    proxy = QGraphicsProxyWidget()
    proxy.setWidget(ChoiceField())
    view.scene().addItem(proxy)
    field = proxy.widget()
    field.setStyleSheet(FIELD_STYLE)  # as node fields have
    field.addItems([f"Choice {number}" for number in range(30)])
    field.setCurrentIndex(current)
    field.showPopup()
    qapp.processEvents()
    popup = next(i for i in view.scene().items()
                 if isinstance(i, QGraphicsProxyWidget) and i.widget().windowType() == Qt.Popup)
    return field, popup, proxy


def test_a_long_dropdown_list_scrolls_with_its_current_choice_over_the_box(view, qapp):
    field, popup, proxy = open_long_dropdown(view, qapp, current=20)
    rows = field.view().sizeHintForRow(0)
    assert popup.sceneBoundingRect().height() < (MAX_LIST_ROWS + 1) * rows + 16  # not all 30 rows tall
    assert field.view().verticalScrollBar().isVisibleTo(popup.widget())
    current = field.view().visualRect(field.view().currentIndex())
    top = field.view().viewport().mapTo(popup.widget(), current.topLeft()).y()
    assert popup.sceneBoundingRect().top() + top == proxy.sceneBoundingRect().top()
    field.hidePopup()


def test_the_wheel_scrolls_an_opened_dropdown_rather_than_zooming(view, qapp):
    field, popup, _ = open_long_dropdown(view, qapp)
    scroll_bar = field.view().verticalScrollBar()
    assert scroll_bar.maximum() > 0 and scroll_bar.value() == 0
    over = view.mapFromScene(popup.sceneBoundingRect().center())
    canvas = view.view_state()

    wheel(view, over, -1)  # down
    assert view.view_state() == canvas
    assert scroll_bar.value() > 0
    wheel(view, over, 1)
    assert view.view_state() == canvas
    assert scroll_bar.value() == 0
    wheel(view, over, 5)  # past the top: the list can't take it, and the canvas doesn't either
    assert view.view_state() == canvas and scroll_bar.value() == 0
    field.hidePopup()


def test_the_wheel_cannot_scroll_a_short_list_with_a_separator_past_its_end(view, qapp, monkeypatch):
    # On Windows, under the app's style sheet, Qt opens a list with a separator a pixel short of its rows; the
    # offscreen platform the tests run on doesn't, so do it here.
    qt_show_popup = QComboBox.showPopup

    def show_popup_a_pixel_short(field):
        qt_show_popup(field)
        container = field.view().window()
        container.resize(container.width(), container.height() - 1)
        container.layout().activate()
    monkeypatch.setattr(QComboBox, "showPopup", show_popup_a_pixel_short)
    graph = Graph()
    align = graph.add_node("match_stems", 0, 0)
    view.set_graph(graph, ViewState())
    field = view.scene().node_items[align.id].fields[0].widget()  # Auto, a separator, then the algorithms
    field.showPopup()
    qapp.processEvents()
    popup = next(i for i in view.scene().items()
                 if isinstance(i, QGraphicsProxyWidget) and i.widget().windowType() == Qt.Popup)
    wheel(view, view.mapFromScene(popup.sceneBoundingRect().center()), -3)  # down
    assert field.view().visualRect(field.model().index(0, 0)).top() == 0
    field.hidePopup()


def test_zoom_to_fit_without_nodes_goes_to_100_percent_at_origin(view):
    view.zoom_in()
    view.zoom_to_fit()
    assert view.view_state() == ViewState(1.0, 0, 0)


def test_zoom_to_fit_does_not_zoom_in_past_100_percent(view):
    add_node(view, x=480, y=240)
    view.zoom_out()
    view.zoom_to_fit()
    assert view.view_state().zoom == 1.0
    assert view.viewport().rect().contains(on_screen(view))


def test_zoom_to_fit_shows_all_nodes_with_a_margin(view):
    add_node(view, "input", 0, 0)
    add_node(view, "output", 2000, 1200)
    view.zoom_to_fit()
    assert view.view_state().zoom < 1.0
    inside = view.viewport().rect().adjusted(FIT_MARGIN, FIT_MARGIN, -FIT_MARGIN, -FIT_MARGIN)
    assert inside.contains(on_screen(view))


def test_zoom_to_fit_uses_the_largest_step_that_fits(view):
    add_node(view, "input", 0, 0)
    add_node(view, "output", 2000, 1200)
    view.zoom_to_fit()
    view.zoom_in()
    inside = view.viewport().rect().adjusted(FIT_MARGIN, FIT_MARGIN, -FIT_MARGIN, -FIT_MARGIN)
    assert not inside.contains(on_screen(view))


def test_set_graph_shows_its_nodes_and_wires_at_the_saved_view(view):
    graph = Graph()
    a = graph.add_node("input", 0, 0)
    b = graph.add_node("output", 240, 0)
    graph.connect(a.id, 0, b.id, 0)
    view.set_graph(graph, ViewState(0.5, 120, 24))
    assert set(view.scene().node_items) == {a.id, b.id}
    assert len(view.scene().wire_items) == 1
    assert view.view_state() == ViewState(0.5, 120, 24)


def test_canvas_menu_keeps_node_types_in_a_submenu_grouped_by_category(view):
    menu = view.scene().canvas_menu(QPointF(0, 0))
    add_inputs, nodes, divider, paste = menu.actions()
    assert nodes.text() == "Add &Node" and add_inputs.text() == "Add &Inputs…"
    assert divider.isSeparator() and paste.text() == "&Paste"
    entries = [None if a.isSeparator() else a.data() for a in nodes.menu().actions()]
    assert entries == ["input", "output", None, "mvsep", "match_stems", "split_mid_side", None, "dynamics_match",
                       "eq_match", "level_match", "mastering_match", None, "gain", "invert", "map_channels", "mix",
                       "pan"]


def test_empty_canvas_hint_floats_in_the_middle_of_the_view(view):
    def hint_shown() -> bool:
        """Whether there's text in the middle strip of the view: the grid lines are much darker."""
        image = view.viewport().grab().toImage()
        middle = image.height() // 2
        return any(image.pixelColor(x, y).lightness() > 80
                   for x in range(image.width()) for y in range(middle - 6, middle + 6))

    assert hint_shown()
    view.centerOn(QPointF(5000, 5000))  # it doesn't pan away with the canvas
    view.zoom_in()
    assert hint_shown()
    add_node(view, "output", 2400, 2400)
    view.centerOn(QPointF(0, 0))
    assert not hint_shown()


def test_dragging_a_wire_shows_where_it_can_go(view):
    graph, scene, stems, mix, out = stems_and_mix(view, 2)
    graph.connect(mix.id, 0, out.id, 0)
    split = graph.add_node("split_mid_side", 600, 0)
    graph.connect(mix.id, 0, split.id, 0)
    view.set_graph(graph, ViewState())
    scene = view.scene()
    items = scene.node_items

    def lit(node) -> list[bool]:
        return [port.is_target for port in items[node.id].inputs + items[node.id].outputs]

    scene.show_targets([items[stems[0].id].outputs[0]])  # one stem's output
    assert lit(mix) == [True, False] and lit(out) == [True] and lit(split) == [True, False, False]
    assert items[stems[1].id].opacity() < 1 and items[stems[0].id].opacity() == 1  # nothing to plug into
    scene.show_targets([items[mix.id].inputs[-1]])  # backwards, from the Mix's empty input
    assert lit(stems[0]) == [True] and lit(stems[1]) == [True]
    assert lit(split) == [False, False, False] and items[split.id].opacity() < 1  # it's fed by the Mix: a loop
    scene.show_targets([items[s.id].outputs[0] for s in stems])  # several outputs: only a Mix
    assert lit(mix) == [True, False] and items[out.id].opacity() < 1 and items[split.id].opacity() < 1
    scene.show_targets([])
    assert all(item.opacity() == 1 and not any(p.is_target for p in item.inputs + item.outputs)
               for item in items.values())
