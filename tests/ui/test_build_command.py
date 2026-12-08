import numpy as np
import soundfile
from PySide6.QtWidgets import QDialogButtonBox

from building import run
from document.graph import Graph
from strings import build_text
from ui import dialogs
from ui.window import build, window
from ui_helpers import buildable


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
    assert errors == [build_text.CANT_BUILD_YET.format(problems="• " + build_text.NOTHING_TO_BUILD)]
    assert folders.starts == [] and builds == []


def test_cancelling_the_folder_prompt_builds_nothing(win, tmp_path, folders, builds):
    buildable(win, tmp_path)
    folders("")
    win.build()
    assert builds == []


def test_the_alignments_a_build_finds_are_kept_on_this_computer(win, tmp_path, folders, monkeypatch):
    class RunningDialog:  # builds at once, without a window
        def __init__(self, parent, plan, folder, title, token=None) -> None:
            self.plan, self.folder = plan, folder

        def exec(self) -> int:
            assert run.run(self.plan, self.folder, lambda *args: None, lambda *args: None, lambda: False)
            return 0

    monkeypatch.setattr(build, "ProgressDialog", RunningDialog)
    rng = np.random.default_rng(1)
    stem = rng.uniform(-0.5, 0.5, (4000, 2)).astype(np.float32)
    soundfile.write(tmp_path / "stem.wav", stem, 44100, subtype="FLOAT")
    soundfile.write(tmp_path / "mix.wav", np.concatenate((np.zeros((300, 2), np.float32), stem)), 44100,
                    subtype="FLOAT")
    g = Graph()
    mix, source = (g.add_node("input", 0, y) for y in (0, 100))
    g.set_value(mix.id, "file", str(tmp_path / "mix.wav"))
    g.set_value(source.id, "file", str(tmp_path / "stem.wav"))
    align = g.add_node("match_stems", 250, 0)
    g.connect(mix.id, 0, align.id, 0)
    g.connect(source.id, 0, align.id, 1)
    out = g.add_node("output", 500, 0)
    g.connect(align.id, 1, out.id, 0)
    win.view.set_graph(g, win.view.view_state())
    folders(str(tmp_path))

    win.build()
    assert win.alignments.count() == 1
    assert window.alignment_store().count() == 1  # as after a restart


def test_existing_files_are_only_replaced_when_confirmed(win, tmp_path, folders, builds, monkeypatch):
    buildable(win, tmp_path)
    (tmp_path / "Vocals.flac").write_bytes(b"old")
    folders(str(tmp_path))
    asked = []
    monkeypatch.setattr(dialogs, "ask_to_replace", lambda parent, names: asked.append(names) or False)
    win.build()
    assert asked == [["Vocals.flac"]] and builds == []

    monkeypatch.setattr(dialogs, "ask_to_replace", lambda parent, names: True)
    win.build()
    assert len(builds) == 1


def test_replace_prompt_lists_the_files(monkeypatch):
    shown = []

    def fake_message(parent, text, buttons, default, labels=None):
        shown.append((text, labels))
        return QDialogButtonBox.Yes

    monkeypatch.setattr(dialogs, "message", fake_message)
    assert dialogs.ask_to_replace(None, ["A.wav", "B.wav"])
    assert shown == [("These files already exist in the export folder:\n\n    A.wav\n    B.wav\n\nReplace them?",
                      {QDialogButtonBox.Yes: "Replace"})]
