from PySide6.QtWidgets import QFileDialog

from document.project import ViewState
from ui_helpers import CANCEL, DISCARD, SAVE, add_node, node_count, saved_project


def test_starts_as_unmodified_untitled_project(win):
    assert win.windowTitle() == "Untitled[*] - stemgraph"
    assert not win.isWindowModified()
    assert node_count(win) == 0


def test_edits_mark_project_modified(win):
    add_node(win)
    assert win.isWindowModified()


def test_edits_undone_by_hand_clear_the_asterisk(win, file_dialogs, tmp_path):
    add_node(win)
    file_dialogs(save=str(tmp_path / "song.sgp"))
    win.save()
    scene = win.view.scene()
    node_id = next(iter(scene.graph.nodes))
    item = scene.node_items[node_id]

    scene.set_value(node_id, "name", "x")
    assert win.isWindowModified()
    scene.set_value(node_id, "name", "")
    assert not win.isWindowModified()

    item.setPos(240, 0)
    assert win.isWindowModified()
    item.setPos(0, 0)
    assert not win.isWindowModified()


def test_view_changes_do_not_mark_project_modified(win):
    win.view.zoom_in()
    win.view.zoom_to_fit()
    win.view.set_mode("drag")
    assert not win.isWindowModified()


def test_save_untitled_asks_for_path_and_adds_extension(win, file_dialogs, tmp_path):
    add_node(win)
    file_dialogs(save=str(tmp_path / "song"))
    assert win.save()
    assert (tmp_path / "song.sgp").is_file()
    assert win.windowTitle() == "song[*] - stemgraph"
    assert not win.isWindowModified()
    assert win.recent_files() == [(tmp_path / "song.sgp").as_posix()]


def test_save_again_does_not_ask_for_path(win, file_dialogs, tmp_path):
    file_dialogs(save=str(tmp_path / "song.sgp"))
    win.save()
    file_dialogs(save="")  # would cancel, if it were asked
    add_node(win)
    assert win.save()
    assert not win.isWindowModified()


def test_cancelled_save_as_changes_nothing(win, file_dialogs):
    add_node(win)
    file_dialogs(save="")
    assert not win.save()
    assert win.path is None
    assert win.isWindowModified()


def test_failed_save_shows_error_and_stays_modified(win, file_dialogs, errors, tmp_path):
    add_node(win)
    file_dialogs(save=str(tmp_path / "missing folder" / "song.sgp"))
    assert not win.save()
    assert len(errors) == 1 and errors[0].startswith("Couldn't save song.sgp.")
    assert win.path is None
    assert win.isWindowModified()


def test_no_prompt_without_unsaved_changes(win, prompts):
    win.new()
    assert prompts.asked == []


def test_cancel_keeps_the_project(win, prompts):
    add_node(win)
    prompts.answers = [CANCEL]
    win.new()
    assert prompts.asked == ["Untitled"]
    assert node_count(win) == 1


def test_dont_save_discards_changes(win, prompts):
    add_node(win)
    prompts.answers = [DISCARD]
    win.new()
    assert node_count(win) == 0
    assert not win.isWindowModified()


def test_save_from_prompt_saves_then_continues(win, prompts, file_dialogs, tmp_path):
    add_node(win)
    prompts.answers = [SAVE]
    file_dialogs(save=str(tmp_path / "song.sgp"))
    win.new()
    assert (tmp_path / "song.sgp").is_file()
    assert node_count(win) == 0
    assert win.path is None


def test_cancelling_save_as_from_prompt_cancels_everything(win, prompts, file_dialogs):
    add_node(win)
    prompts.answers = [SAVE]
    file_dialogs(save="")
    win.new()
    assert node_count(win) == 1


def test_close_is_cancelled_from_prompt(win, prompts):
    add_node(win)
    prompts.answers = [CANCEL]
    assert not win.close()
    assert win.isVisible()


def test_close_without_changes_needs_no_prompt(win, prompts):
    assert win.close()
    assert prompts.asked == []


def test_new_resets_graph_and_view(win, prompts):
    add_node(win)
    win.view.zoom_in()
    prompts.answers = [DISCARD]
    win.new()
    assert node_count(win) == 0
    assert win.view.view_state() == ViewState()
    assert win.windowTitle() == "Untitled[*] - stemgraph"


def test_open_restores_graph_view_and_title(win, file_dialogs, tmp_path):
    path = saved_project(tmp_path, nodes=2, view=ViewState(1.5, 120, 24))
    file_dialogs(open=path)
    win.open()
    assert node_count(win) == 2
    assert win.view.view_state() == ViewState(1.5, 120, 24)
    assert win.windowTitle() == "song[*] - stemgraph"
    assert not win.isWindowModified()
    assert win.recent_files() == [path]


def test_open_dialog_offers_all_files(win, monkeypatch, tmp_path):
    filters = []

    def cancelled_dialog(parent, title, folder, file_filter):
        filters.append(file_filter)
        return "", ""

    monkeypatch.setattr(QFileDialog, "getOpenFileName", cancelled_dialog)
    win.open()
    assert filters == ["stemgraph Project Files (*.sgp);;All Files (*)"]


def test_invalid_file_shows_error_and_keeps_project(win, prompts, errors, file_dialogs, tmp_path):
    (tmp_path / "bad.sgp").write_text("not json")
    add_node(win)
    prompts.answers = [DISCARD]
    file_dialogs(open=str(tmp_path / "bad.sgp"))
    win.open()
    assert errors == ["Couldn't open bad.sgp.\n\nThe file isn't a stemgraph project, or it is damaged."]
    assert node_count(win) == 1
    assert win.isWindowModified()
    assert win.recent_files() == []


def test_opening_the_open_file_reloads_it(win, prompts, tmp_path):
    path = saved_project(tmp_path)
    assert win.open_file(path)
    add_node(win, x=480)
    prompts.answers = [DISCARD]
    win.open_file(path)
    assert node_count(win) == 1
    assert not win.isWindowModified()


def test_missing_recent_file_shows_error_and_is_removed(win, prompts, errors, tmp_path):
    missing = (tmp_path / "gone.sgp").as_posix()
    win._add_recent(missing)
    add_node(win)
    assert not win.open_file(missing)
    assert errors == [f"gone.sgp couldn't be found.\n\n{missing}"]
    assert prompts.asked == []  # nothing would be replaced, so no need to ask
    assert win.recent_files() == []
