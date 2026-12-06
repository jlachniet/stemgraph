from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QGraphicsProxyWidget, QLineEdit

from ui.window.recent import recent_labels
from ui.window.window import MainWindow
from ui_helpers import DISCARD, add_node, node_count


def test_recent_labels_number_and_escape():
    paths = [f"C:/p/song{i}.sgp" for i in range(1, 11)]
    paths[0] = "C:/p/rock & roll.sgp"
    labels = recent_labels(paths)
    assert labels[0] == "&1 rock && roll"
    assert labels[1] == "&2 song2"
    assert labels[9] == "10 song10"


def test_recent_labels_disambiguate_same_name():
    labels = recent_labels(["C:/a/mix.sgp", "C:/b/mix.sgp", "C:/b/other.sgp"])
    assert labels == ["&1 mix (a)", "&2 mix (b)", "&3 other"]


def test_recent_files_newest_first_without_duplicates_and_capped(win, tmp_path):
    paths = [(tmp_path / f"p{i}.sgp").as_posix() for i in range(12)]
    for path in paths:
        win._add_recent(path)
    win._add_recent(paths[5])
    expected = [paths[5]] + [p for p in reversed(paths) if p != paths[5]][:9]
    assert win.recent_files() == expected
    labels = [a.text() for a in win.recent_menu.actions()]
    assert labels[:2] == ["&1 p5", "&2 p11"]
    assert labels[-2:] == ["", "&Clear Recent"]  # separator, then Clear


def test_clear_recent_empties_and_disables_menu(win, tmp_path):
    assert not win.recent_menu.isEnabled()
    win._add_recent((tmp_path / "a.sgp").as_posix())
    assert win.recent_menu.isEnabled()
    win.recent_menu.actions()[-1].trigger()
    assert win.recent_files() == []
    assert not win.recent_menu.isEnabled()


def view_menu(w: MainWindow):
    return w.menuBar().actions()[2].menu()


def test_menu_bar_has_file_edit_view_then_help(win):
    assert [a.text() for a in win.menuBar().actions()] == ["&File", "&Edit", "&View", "&Help"]


def test_view_menu_items_and_shortcuts(win):
    items = [(a.text(), a.shortcut().toString()) for a in view_menu(win).actions()]
    assert items == [
        ("Zoom &In", "Ctrl+="),
        ("Zoom &Out", "Ctrl+-"),
        ("&100%", "Ctrl+0"),
        ("Zoom to &Fit", "Ctrl+1"),
        ("", ""),
        ("&Edit Mode", "V"),
        ("&Drag Mode", "H"),
    ]


def test_zoom_shortcuts(win, qapp):
    view = win.view
    for key, modifier, zoom in [
        (Qt.Key_Equal, Qt.ControlModifier, 1.1),
        (Qt.Key_Plus, Qt.ControlModifier, 1.25),
        (Qt.Key_Minus, Qt.ControlModifier, 1.1),
        (Qt.Key_0, Qt.ControlModifier, 1.0),
    ]:
        QTest.keyClick(view, key, modifier)
        assert view.view_state().zoom == zoom


def test_zoom_items_disabled_at_limits(win):
    for _ in range(20):
        win.view.zoom_in()
    assert not win.zoom_in_action.isEnabled() and win.zoom_out_action.isEnabled()
    for _ in range(20):
        win.view.zoom_out()
    assert win.zoom_in_action.isEnabled() and not win.zoom_out_action.isEnabled()


def test_mode_items_follow_keys_and_corner_buttons(win):
    edit, drag = win.mode_actions["edit"], win.mode_actions["drag"]
    assert edit.isChecked() and not drag.isChecked()
    QTest.keyClick(win.view, Qt.Key_H)
    assert win.view.mode() == "drag" and drag.isChecked()
    QTest.keyClick(win.view, Qt.Key_V)
    assert win.view.mode() == "edit" and edit.isChecked()
    drag.trigger()
    assert win.view.mode() == "drag"
    win.view.controls.edit_mode.click()
    assert edit.isChecked() and not drag.isChecked()


def test_typing_mode_keys_in_a_name_box_types_them(win, qapp):
    # V and H switch cursor modes, but not while typing in a node.
    add_node(win)
    view = win.view
    proxy = next(item for item in view.scene().items() if isinstance(item, QGraphicsProxyWidget))
    name_box = proxy.widget()
    assert isinstance(name_box, QLineEdit)
    click_at = view.mapFromScene(proxy.sceneBoundingRect().center())
    QTest.mouseClick(view.viewport(), Qt.LeftButton, Qt.NoModifier, click_at)
    for key in (Qt.Key_V, Qt.Key_H):
        QTest.keyClick(qapp.focusWidget(), key)
    assert name_box.text() == "vh"
    assert view.mode() == "edit"


def edit_menu(w: MainWindow):
    return w.menuBar().actions()[1].menu()


def enabled_edit_items(w: MainWindow) -> set[str]:
    w._update_edit_actions()
    return {command for command, action in w.edit_actions.items() if action.isEnabled()}


def type_in_name_box(w: MainWindow, qapp, text: str) -> QLineEdit:
    proxy = next(item for item in w.view.scene().items() if isinstance(item, QGraphicsProxyWidget))
    click_at = w.view.mapFromScene(proxy.sceneBoundingRect().center())
    QTest.mouseClick(w.view.viewport(), Qt.LeftButton, Qt.NoModifier, click_at)
    QTest.keyClicks(qapp.focusWidget(), text)
    return proxy.widget()


def test_edit_menu_items_and_shortcuts(win):
    items = [(a.text(), [k.toString() for k in a.shortcuts()]) for a in edit_menu(win).actions()]
    assert items == [
        ("&Undo", ["Ctrl+Z"]),
        ("&Redo", ["Ctrl+Y"]),
        ("", []),
        ("Cu&t", ["Ctrl+X"]),
        ("&Copy", ["Ctrl+C"]),
        ("&Paste", ["Ctrl+V"]),
        ("&Duplicate", ["Ctrl+D"]),
        ("De&lete", ["Del", "Backspace"]),
        ("", []),
        ("Select &All", ["Ctrl+A"]),
    ]


def test_edit_items_are_greyed_out_when_they_do_nothing(win, qapp):
    qapp.clipboard().setText("")
    assert enabled_edit_items(win) == set()
    add_node(win, "input")
    add_node(win, "output", 480, 0)
    assert enabled_edit_items(win) == {"undo", "select_all"}
    scene = win.view.scene()
    a, b = (scene.node_items[i] for i in (1, 2))
    scene.connect_ports(a.outputs[0], b.inputs[0])
    scene.clearSelection()
    next(iter(scene.wire_items.values())).setSelected(True)
    assert enabled_edit_items(win) == {"undo", "delete", "select_all"}  # a wire alone can only be deleted
    a.setSelected(True)
    assert enabled_edit_items(win) == {"undo", "cut", "copy", "duplicate", "delete", "select_all"}
    scene.copy()
    scene.undo()
    assert "paste" in enabled_edit_items(win) and "redo" in enabled_edit_items(win)


def test_edit_shortcuts_act_on_the_graph(win):
    add_node(win, "output", 0, 0)
    view = win.view
    QTest.keyClick(view, Qt.Key_A, Qt.ControlModifier)
    QTest.keyClick(view, Qt.Key_D, Qt.ControlModifier)
    assert node_count(win) == 2
    QTest.keyClick(view, Qt.Key_Backspace)
    assert node_count(win) == 1
    QTest.keyClick(view, Qt.Key_Z, Qt.ControlModifier)
    assert node_count(win) == 2
    QTest.keyClick(view, Qt.Key_Y, Qt.ControlModifier)
    assert node_count(win) == 1
    QTest.keyClick(view, Qt.Key_A, Qt.ControlModifier)
    QTest.keyClick(view, Qt.Key_Delete)
    assert node_count(win) == 0


def test_edit_commands_act_on_the_text_while_typing(win, qapp):
    add_node(win)
    box = type_in_name_box(win, qapp, "abc")
    focus = qapp.focusWidget()
    QTest.keyClick(focus, Qt.Key_A, Qt.ControlModifier)
    assert box.selectedText() == "abc"
    QTest.keyClick(focus, Qt.Key_C, Qt.ControlModifier)
    assert qapp.clipboard().text() == "abc"
    QTest.keyClick(focus, Qt.Key_End)
    QTest.keyClick(focus, Qt.Key_Backspace)
    assert box.text() == "ab" and node_count(win) == 1
    QTest.keyClick(focus, Qt.Key_Z, Qt.ControlModifier)
    assert box.text() == "abc"
    QTest.keyClick(focus, Qt.Key_D, Qt.ControlModifier)  # Duplicate does nothing while typing
    assert node_count(win) == 1
    win.edit_actions["paste"].trigger()  # the menu item too
    assert box.text() == "abcabc"


def test_undo_back_to_the_saved_state_clears_the_unsaved_marker(win, file_dialogs, tmp_path):
    add_node(win)
    file_dialogs(save=str(tmp_path / "song.sgp"))
    win.save()
    add_node(win, "input", 480, 0)
    assert win.isWindowModified()
    win.edit("undo")
    assert not win.isWindowModified()
    win.edit("redo")
    assert win.isWindowModified()


def test_new_project_has_no_undo_history(win, prompts):
    add_node(win)
    prompts.answers = [DISCARD]
    win.new()
    assert "undo" not in enabled_edit_items(win)


def test_paste_from_the_menu_lands_next_to_the_copied_nodes(win):
    add_node(win, "output", 0, 0)
    scene = win.view.scene()
    scene.select_all()
    win.edit("copy")
    win.edit("paste")  # the mouse isn't over the canvas
    assert sorted((n.x, n.y) for n in scene.graph.nodes.values()) == [(0, 0), (24, 24)]
