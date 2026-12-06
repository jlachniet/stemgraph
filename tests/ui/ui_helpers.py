"""Helpers the window and panel tests share: projects to open, prompts' answers, keys and nodes."""

import time

import numpy as np
import soundfile
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox

from document.graph import Graph
from document.project import ViewState, save
from ui import export
from ui.window.window import MainWindow

SAVE, DISCARD, CANCEL = QDialogButtonBox.Save, QDialogButtonBox.Discard, QDialogButtonBox.Cancel


class Prompts:
    """Answers for the unsaved-changes prompt, in order, and the project names it was asked about."""

    def __init__(self) -> None:
        self.answers: list = []
        self.asked: list[str] = []

    def __call__(self, parent, name: str):
        self.asked.append(name)
        return self.answers.pop(0)


def add_node(w: MainWindow, key: str = "output", x: float = 0, y: float = 0) -> None:
    w.view.scene().add_node(key, QPointF(x, y))


def node_count(w: MainWindow) -> int:
    return len(w.view.scene().graph.nodes)


def saved_project(tmp_path, name: str = "song.sgp", nodes: int = 1, view: ViewState | None = None) -> str:
    graph = Graph()
    for i in range(nodes):
        graph.add_node("output", i * 240, 0)
    path = str(tmp_path / name)
    save(graph, view or ViewState(), path)
    return path.replace("\\", "/")


def focused():
    return QApplication.focusWidget()


def press(key, modifier=Qt.NoModifier) -> None:
    QTest.keyClick(focused(), key, modifier)


def wait_until(condition, timeout: float = 5.0) -> None:
    """Process events until `condition()` holds, such as a background task having finished."""
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "timed out"
        QApplication.processEvents()
        time.sleep(0.01)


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
