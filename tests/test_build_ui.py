import os

import numpy as np
import pytest
import soundfile
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QDialogButtonBox

import audio
import build
import export
import formats
import progress
import strings
import window
from editor import app_settings
from graph import Graph
from progress import ClipDialog, ProgressDialog, turn_down_default
from window import MainWindow

# --- Fixtures ---


@pytest.fixture
def errors(monkeypatch) -> list[str]:
    shown: list[str] = []
    monkeypatch.setattr(window, "show_error", lambda parent, text: shown.append(text))
    return shown


@pytest.fixture
def builds(monkeypatch) -> list:
    """Replaces the progress window: records (plan, folder, title) instead of building."""
    started = []

    class FakeDialog:
        def __init__(self, parent, plan, folder, title, token=None) -> None:
            started.append((plan, folder, title))
            self.token = token
            assert not parent.build_action.isEnabled() and not parent.view.build_button.isEnabled()

        def exec(self) -> int:
            return 0

    monkeypatch.setattr(window, "ProgressDialog", FakeDialog)
    return started


def choosing(folder: str, chosen_format=None, outputs: set[str] | None = None, starts: list | None = None):
    """A stand-in for the Build dialog that chooses `folder` ("" cancels), `chosen_format` (or the one it starts
    with), and the Outputs named in `outputs` (or all of them); it records the folder it started at in `starts`."""
    def prompt(parent, graph, name, start, remembered):
        if starts is not None:
            starts.append(start)
        if not folder:
            return None
        built = {node.id: outputs is None or node.values.get("name") in outputs
                 for node in graph.nodes.values() if node.type_key == "output"}
        return export.BuildChoice(built, folder, chosen_format or remembered)
    return prompt


@pytest.fixture
def folders(monkeypatch):
    """Call with the folder to choose in the next Build dialog ("" cancels); records where its folder started."""
    starts: list[str] = []

    def choose(folder: str, **choices) -> None:
        monkeypatch.setattr(window, "choose_build", choosing(folder, starts=starts, **choices))

    choose.starts = starts
    return choose


@pytest.fixture
def win(qapp, errors):
    w = MainWindow()
    w.resize(800, 600)
    w.show()
    yield w
    w._saved = None  # skip the unsaved-changes prompt
    w.is_modified = lambda: False
    w.close()


def buildable(w: MainWindow, tmp_path, name: str = "Vocals") -> None:
    """Put Input (a short WAV) → Output `name` on the canvas."""
    path = tmp_path / "song.wav"
    soundfile.write(path, np.zeros((100, 2), dtype=np.float32), 44100, subtype="FLOAT")
    g = Graph()
    source = g.add_node("input", 0, 0)
    g.set_value(source.id, "file", str(path))
    out = g.add_node("output", 300, 0)
    g.set_value(out.id, "name", name)
    g.connect(source.id, 0, out.id, 0)
    w.view.set_graph(g, w.view.view_state())


# --- Starting a build ---


def test_build_menu_item_and_button(win):
    file_menu = win.menuBar().actions()[0].menu()
    items = [(a.text(), a.shortcut().toString()) for a in file_menu.actions() if not a.isSeparator()]
    assert items[-2:] == [("&Build…", "Ctrl+B"), ("E&xit", "Ctrl+Q")]
    button = win.view.build_button
    assert button.text() == "Build" and button.toolTip() == "Build (Ctrl+B)"
    assert button.x() == 12 and button.geometry().bottom() == win.view.height() - 12 - 1


def test_the_button_starts_a_build(win, tmp_path, folders, builds):
    buildable(win, tmp_path)
    folders(str(tmp_path))
    win.view.build_button.click()
    assert len(builds) == 1
    plan, folder, title = builds[0]
    assert plan.files == ["Vocals.flac"] and folder == str(tmp_path) and title == "Building Untitled"
    assert win.build_action.isEnabled() and win.view.build_button.isEnabled()


def test_problems_are_shown_before_the_folder_prompt(win, errors, folders, builds):
    folders("should not be asked")
    win.build()
    assert errors == [strings.CANT_BUILD_YET.format(problems="• " + strings.NOTHING_TO_BUILD)]
    assert folders.starts == [] and builds == []


def test_cancelling_the_folder_prompt_builds_nothing(win, tmp_path, folders, builds):
    buildable(win, tmp_path)
    folders("")
    win.build()
    assert builds == []


def test_the_alignments_a_build_finds_are_saved_with_the_project(win, tmp_path, folders, monkeypatch):
    class RunningDialog:  # builds at once, without a window
        def __init__(self, parent, plan, folder, title, token=None) -> None:
            self.plan, self.folder = plan, folder

        def exec(self) -> int:
            assert build.run(self.plan, self.folder, lambda *args: None, lambda *args: None, lambda: False)
            return 0

    monkeypatch.setattr(window, "ProgressDialog", RunningDialog)
    rng = np.random.default_rng(1)
    stem = rng.uniform(-0.5, 0.5, (4000, 2)).astype(np.float32)
    soundfile.write(tmp_path / "stem.wav", stem, 44100, subtype="FLOAT")
    soundfile.write(tmp_path / "mix.wav", np.concatenate((np.zeros((300, 2), np.float32), stem)), 44100,
                    subtype="FLOAT")
    g = Graph()
    mix, source = (g.add_node("input", 0, y) for y in (0, 100))
    g.set_value(mix.id, "file", str(tmp_path / "mix.wav"))
    g.set_value(source.id, "file", str(tmp_path / "stem.wav"))
    align = g.add_node("align", 250, 0)
    g.connect(mix.id, 0, align.id, 0)
    g.connect(source.id, 0, align.id, 1)
    out = g.add_node("output", 500, 0)
    g.connect(align.id, 0, out.id, 0)
    win.view.set_graph(g, win.view.view_state())
    folders(str(tmp_path))

    win.build()
    assert list(win.alignments.latest) == [(align.id, 1)] and win.alignments.dirty and win.isWindowModified()
    path = str(tmp_path / "song.sgp")
    assert win._save_to(path) and not win.alignments.dirty
    found = dict(win.alignments.entries)
    win._open_path(path)
    assert win.alignments.entries == found and not win.is_modified()


def test_existing_files_are_only_replaced_when_confirmed(win, tmp_path, folders, builds, monkeypatch):
    buildable(win, tmp_path)
    (tmp_path / "Vocals.flac").write_bytes(b"old")
    folders(str(tmp_path))
    asked = []
    monkeypatch.setattr(window, "ask_to_replace", lambda parent, names: asked.append(names) or False)
    win.build()
    assert asked == [["Vocals.flac"]] and builds == []

    monkeypatch.setattr(window, "ask_to_replace", lambda parent, names: True)
    win.build()
    assert len(builds) == 1


def test_replace_prompt_lists_the_files(monkeypatch):
    shown = []

    def fake_message(parent, text, buttons, default, labels=None):
        shown.append((text, labels))
        return QDialogButtonBox.Yes

    monkeypatch.setattr(window, "message", fake_message)
    assert window.ask_to_replace(None, ["A.wav", "B.wav"])
    assert shown == [("These files already exist in the export folder:\n\n    A.wav\n    B.wav\n\nReplace them?",
                      {QDialogButtonBox.Yes: "Replace"})]


# --- Export folder memory ---


def test_untitled_projects_start_in_documents_then_the_last_untitled_folder(win, tmp_path, folders, builds):
    buildable(win, tmp_path)
    folders(str(tmp_path))
    win.build()
    win._show(Graph(), win.view.view_state(), None)  # File > New
    buildable(win, tmp_path)
    win.build()
    assert os.path.normcase(folders.starts[0]) != os.path.normcase(str(tmp_path))  # Documents at first
    assert folders.starts[1] == str(tmp_path)
    assert app_settings().value(window.UNTITLED_EXPORT_DIR_KEY) == str(tmp_path)


def test_saved_projects_remember_their_own_folder(win, tmp_path, folders, builds):
    project = tmp_path / "song.sgp"
    export = tmp_path / "exports"
    export.mkdir()
    buildable(win, tmp_path)
    assert win._save_to(str(project))

    folders(str(export))
    win.build()
    assert folders.starts[0] == str(tmp_path)  # the project's folder by default
    assert win._stored_export_dir(str(project)) == str(export)

    win._open_path(str(project))  # a fresh session with the same project
    win.build()
    assert folders.starts[1] == str(export)
    assert not win.is_modified()  # the folder isn't part of the project


def test_save_as_keeps_the_export_folder(win, tmp_path, folders, builds):
    export = tmp_path / "exports"
    export.mkdir()
    buildable(win, tmp_path)
    folders(str(export))
    win.build()  # untitled
    assert win._save_to(str(tmp_path / "a.sgp"))
    assert win._save_to(str(tmp_path / "b.sgp"))
    assert win._stored_export_dir(str(tmp_path / "a.sgp")) == str(export)
    assert win._stored_export_dir(str(tmp_path / "b.sgp")) == str(export)


def test_a_remembered_folder_that_was_deleted_falls_back_to_the_project_folder(win, tmp_path, folders, builds):
    project = tmp_path / "song.sgp"
    buildable(win, tmp_path)
    assert win._save_to(str(project))
    win._store_export_dir(str(project), str(tmp_path / "gone"))
    folders("")
    win.build()
    assert folders.starts == [str(tmp_path)]


# --- Progress window ---


def run_dialog(qapp, dialog: ProgressDialog) -> None:
    dialog.thread.start()
    dialog.thread.wait()
    qapp.processEvents()  # deliver the thread's queued signals


def test_progress_window_shows_steps_log_and_done(qapp, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    w = MainWindow()
    buildable(w, tmp_path)
    plan = build.make_plan(w.view.scene().graph)
    dialog = ProgressDialog(w, plan, str(out), "Building Untitled")
    assert dialog.count.text() == strings.STEP_COUNT.format(done=0, total=4) and dialog.close_button.isHidden()
    dialog._activity(strings.ACTIVITY_READING)
    assert dialog.count.text() == strings.STEP_COUNT_ACTIVITY.format(done=0, total=4,
                                                                     activity=strings.ACTIVITY_READING)

    run_dialog(qapp, dialog)
    assert dialog.succeeded and dialog.step.text() == strings.DONE
    assert dialog.count.text() == strings.STEP_COUNT.format(done=4, total=4)
    assert dialog.log.toPlainText().splitlines() == [
        "Loading song.wav", "Preparing Vocals.flac", "Checking levels", "Writing Vocals.flac",
        f"Done. Wrote 1 file to {out}."]
    block = dialog.log.document().lastBlock().begin()
    done = block.fragment()
    block += 1
    rest = block.fragment()
    assert done.text() == strings.LOG_DONE and done.charFormat().foreground().color().name() == progress.DONE_COLOR
    assert rest.text() == f" Wrote 1 file to {out}." and rest.charFormat().foreground().color() == progress.TEXT
    assert not dialog.open_button.isHidden() and not dialog.close_button.isHidden()
    assert dialog.cancel_button.isHidden()
    assert os.listdir(out) == ["Vocals.flac"]
    w._saved = None
    w.is_modified = lambda: False
    w.close()


def test_progress_window_cancel(qapp, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    w = MainWindow()
    buildable(w, tmp_path)
    dialog = ProgressDialog(w, build.make_plan(w.view.scene().graph), str(out), "Building")
    dialog.reject()  # Esc before it starts running: cancels rather than closing
    assert dialog.thread.cancel_requested.is_set()
    run_dialog(qapp, dialog)
    assert not dialog.succeeded and dialog.step.text() == "Cancelled"
    assert dialog.open_button.isHidden() and os.listdir(out) == []
    w._saved = None
    w.is_modified = lambda: False
    w.close()


# --- Choosing Outputs and formats ---


def two_outputs(w: MainWindow, tmp_path) -> None:
    """Input → Outputs "Vocals" and "Other"."""
    path = tmp_path / "song.wav"
    soundfile.write(path, np.zeros((100, 2), dtype=np.float32), 44100, subtype="FLOAT")
    g = Graph()
    source = g.add_node("input", 0, 0)
    g.set_value(source.id, "file", str(path))
    for y, name in enumerate(("Vocals", "Other")):
        out = g.add_node("output", 300, y * 100)
        g.set_value(out.id, "name", name)
        g.connect(source.id, 0, out.id, 0)
    w.view.set_graph(g, w.view.view_state())


def test_the_outputs_chosen_are_kept_in_the_project_as_one_undo_step(win, tmp_path, folders, builds):
    two_outputs(win, tmp_path)
    scene = win.view.scene()
    folders(str(tmp_path), outputs={"Vocals"})
    win.build()
    assert builds[0][0].files == ["Vocals.flac"]
    other = next(n for n in scene.graph.nodes.values() if n.values.get("name") == "Other")
    assert not other.builds and win.is_modified()
    scene.undo()
    assert scene.graph.nodes[other.id].builds


def test_the_format_chosen_is_remembered_for_the_next_build(win, tmp_path, monkeypatch, builds):
    buildable(win, tmp_path)
    started_with = []
    flac = formats.Export(formats.FLAC, {"flac_level": "8"})

    def prompt(parent, graph, name, start, remembered):
        started_with.append(remembered)
        return export.BuildChoice({n.id: True for n in graph.nodes.values() if n.type_key == "output"}, start, flac)

    monkeypatch.setattr(window, "choose_build", prompt)
    win.build()
    win.build()
    assert started_with[0] == formats.Export() and started_with[1].to_dict() == flac.to_dict()
    assert builds[0][0].files == ["Vocals.flac"]


# --- The clipping prompt ---


@pytest.mark.parametrize("peak, suggested", [(2.96, 3.0), (3.0, 3.0), (3.0000000001, 3.0), (0.01, 1.0)])
def test_the_suggested_turn_down_is_the_whole_db_that_stops_the_clipping(peak, suggested):
    assert turn_down_default(peak) == suggested


@pytest.mark.parametrize("press, answer", [("turn_down_button", 3.0), ("let_clip_button", 0.0),
                                            ("cancel_button", None)])
def test_the_clipping_prompt_answers(qapp, press, answer):
    dialog = ClipDialog(None, [("Quiet.wav", 0.4), ("Loud.wav", 2.96)], floating=False)
    assert dialog.gain.value() == 3.0
    assert dialog.result_label.text() == strings.CLIP_RESULT.format(db="−0.04")
    QTimer.singleShot(0, getattr(dialog, press).click)
    assert dialog.chosen() == answer


def test_the_clipping_prompt_warns_while_the_turn_down_isnt_enough(qapp):
    dialog = ClipDialog(None, [("Loud.wav", 2.96)], floating=True)
    dialog.gain.setValue(1.0)
    assert dialog.result_label.text() == strings.CLIP_RESULT.format(db="+1.96")
    dialog.gain.setValue(0.0)
    assert not dialog.turn_down_button.isEnabled()
    assert dialog.let_clip_button.text() == strings.CLIP_KEEP



def test_the_clipping_prompt_opens_on_turn_down_with_nothing_selected(qapp):
    dialog = ClipDialog(None, [("Loud.flac", 7.11)], floating=False)
    dialog.show()
    qapp.processEvents()
    assert dialog.focusWidget() is dialog.turn_down_button
    assert not dialog.gain.lineEdit().hasSelectedText()
    dialog.close()

def loud_plan(tmp_path):
    path = tmp_path / "loud.wav"
    soundfile.write(path, np.full((100, 2), 2.0, dtype=np.float32), 44100, subtype="FLOAT")
    g = Graph()
    source = g.add_node("input", 0, 0)
    g.set_value(source.id, "file", str(path))
    out = g.add_node("output", 300, 0)
    g.set_value(out.id, "name", "Loud")
    g.connect(source.id, 0, out.id, 0)
    return build.make_plan(g, export=formats.Export(formats.WAV, {"wav_depth": formats.DEPTH_24}))


def run_until_done(qapp, dialog: ProgressDialog) -> None:
    dialog.thread.start()
    while dialog.running():
        qapp.processEvents()  # the build waits on the main thread's answer to the clipping prompt
    qapp.processEvents()


@pytest.mark.parametrize("answer", [6.0, None])
def test_the_progress_window_asks_about_clipping_before_writing(qapp, tmp_path, monkeypatch, answer):
    out = tmp_path / "out"
    out.mkdir()
    asked = []
    monkeypatch.setattr(progress, "ask_about_clipping",
                        lambda parent, peaks, floating: asked.append((peaks, floating)) or answer)
    dialog = ProgressDialog(None, loud_plan(tmp_path), str(out), "Building Untitled")
    run_until_done(qapp, dialog)
    assert [([(name, round(peak, 2)) for name, peak in peaks], floating) for peaks, floating in asked] == [
        ([("Loud.wav", 6.02)], False)]
    if answer is None:
        assert not dialog.succeeded and dialog.step.text() == strings.CANCELLED and os.listdir(out) == []
    else:
        assert dialog.succeeded and audio.peak_dbfs(soundfile.read(out / "Loud.wav")[0]) < 0
