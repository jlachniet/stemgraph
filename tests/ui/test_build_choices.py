import os

import numpy as np
import soundfile

from document.graph import Graph
from dsp import formats
from preferences import app_settings
from ui import dialogs, export
from ui.window import build
from ui.window.window import MainWindow
from ui_helpers import buildable


def test_untitled_projects_start_in_documents_then_the_last_untitled_folder(win, tmp_path, folders, builds):
    buildable(win, tmp_path)
    folders(str(tmp_path))
    win.build()
    win._show(Graph(), win.view.view_state(), None)  # File > New
    buildable(win, tmp_path)
    win.build()
    assert os.path.normcase(folders.starts[0]) != os.path.normcase(str(tmp_path))  # Documents at first
    assert folders.starts[1] == str(tmp_path)
    assert app_settings().value(build.UNTITLED_EXPORT_DIR_KEY) == str(tmp_path)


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

    monkeypatch.setattr(dialogs, "choose_build", prompt)
    win.build()
    win.build()
    assert started_with[0] == formats.Export() and started_with[1].to_dict() == flac.to_dict()
    assert builds[0][0].files == ["Vocals.flac"]
