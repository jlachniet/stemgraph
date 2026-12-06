"""Main window: the menus, the title bar, dialogs, and keeping track of the open project file."""

import os
import threading
from pathlib import Path

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtWidgets import QDialogButtonBox, QMainWindow

from alignment.alignments import AlignmentStore
from canvas.view.view import EditorView
from document.graph import Graph
from document.project import EXTENSION, ViewState, snapshot
from preferences import cache_limit, new_graph
from separation.mvsep.catalog import data_folder
from separation.store.store import SeparationStore
from strings import app_text, file_text
from trash import move_to_trash
from ui import dialogs
from ui.audio_files import audio_files, dropped_paths
from ui.panels.about import AboutPanel
from ui.panels.panels import Panel
from ui.panels.project_settings import ProjectSettingsPanel
from ui.panels.settings import SettingsPanel
from ui.panels.start import StartPanel
from ui.window.build import BuildCommand
from ui.window.files import ProjectFiles
from ui.window.menus import Menus
from ui.window.recent import MAX_RECENT, RecentFiles


def separation_store() -> SeparationStore:
    """The per-user store of MVSEP separations made on this computer (see separation/store)."""
    return SeparationStore(os.path.join(data_folder(), "separations"), move_to_trash, cache_limit())


def alignment_store() -> AlignmentStore:
    """The alignments builds found on this computer (see alignment/alignments.py)."""
    return AlignmentStore(os.path.join(data_folder(), "alignments.json"))


class MainWindow(ProjectFiles, Menus, RecentFiles, BuildCommand, QMainWindow):
    recent_changed = Signal()  # the recent files list changed

    def __init__(self) -> None:
        super().__init__()
        self.panel: Panel | None = None  # the start, About or Project Settings panel, while one is open
        self.path: str | None = None  # the open project file; None while untitled
        self.store = separation_store()  # the MVSEP separations made on this computer
        self.alignments = alignment_store()  # and the alignments builds found
        # Tidying, and keeping the store within its limit, moves files: not something to wait for.
        threading.Thread(target=self.store.upkeep, daemon=True).start()
        self.view = EditorView(new_graph())
        self.view.scene_replaced.connect(self._watch_scene)
        self.setCentralWidget(self.view)
        self._build_menu()
        self._watch_scene()
        self.view.build_requested.connect(self.build)
        self.view.files_dropped.connect(self.add_files)
        self.setAcceptDrops(True)  # files dropped outside the canvas, such as on the start panel
        self._saved = snapshot(self.view.scene().graph)
        self._export_dir: str | None = None  # folder the open project was built to in this session
        self._update_title()

    # --- Title and unsaved changes ---

    def _watch_scene(self) -> None:
        scene = self.view.scene()
        scene.edited.connect(self._update_title)
        for signal in (scene.edited, scene.history_changed, scene.selectionChanged, scene.focusItemChanged):
            signal.connect(self._update_edit_actions)
        self._update_edit_actions()

    def is_modified(self) -> bool:
        return snapshot(self.view.scene().graph) != self._saved

    def _display_name(self) -> str:
        return Path(self.path).stem if self.path else app_text.UNTITLED

    def _update_title(self) -> None:
        self.setWindowTitle(app_text.WINDOW_TITLE.format(name=self._display_name(), app=app_text.APP_NAME))
        self.setWindowModified(self.is_modified())

    def _show(self, graph: Graph, view: ViewState, path: str | None) -> None:
        """Make `graph` the open project, saved at `path`."""
        self._close_panel()
        self.view.set_graph(graph, view)
        self.path = path
        self._saved = snapshot(graph)
        self._export_dir = None
        self._update_title()

    def maybe_save(self) -> bool:
        """Before throwing away the open project: offer to save unsaved changes. False means don't go ahead."""
        if not self.is_modified():
            return True
        choice = dialogs.ask_to_save(self, self._display_name())
        if choice == QDialogButtonBox.Save:
            return self.save()
        return choice == QDialogButtonBox.Discard

    def closeEvent(self, event) -> None:
        if self.maybe_save():
            event.accept()
        else:
            event.ignore()

    # --- Start, About, Project Settings and Settings panels ---

    def show_start(self) -> None:
        """Show the start panel: New, Open… and the recent projects. Closed once a project is started or opened."""
        self._open_panel(StartPanel(self, MAX_RECENT))

    def show_about(self) -> None:
        self._open_panel(AboutPanel(self))

    def show_project_settings(self) -> None:
        self._open_panel(ProjectSettingsPanel(self))

    def show_settings(self) -> None:
        self._open_panel(SettingsPanel(self))

    def _open_panel(self, panel: Panel) -> None:
        self._close_panel()
        self.panel = panel
        panel.closed.connect(lambda: self._forget_panel(panel))
        panel.open()

    def _forget_panel(self, panel) -> None:
        if self.panel is panel:
            self.panel = None

    def _close_panel(self) -> None:
        if self.panel:
            self.panel.dismiss()

    # --- Dropping files ---

    def dragEnterEvent(self, event) -> None:
        if dropped_paths(event.mimeData()):
            event.setDropAction(Qt.CopyAction)
            event.accept()

    def dropEvent(self, event) -> None:
        paths = dropped_paths(event.mimeData())
        if paths:
            event.setDropAction(Qt.CopyAction)
            event.accept()
            self.add_files(paths, None, None)

    def add_files(self, paths: list[str], pos: QPointF | None, target: int | None) -> None:
        """Files dropped on the window or chosen with Add Inputs…, in natural name order. A project among them is
        opened. Otherwise each audio file gets an Input in a column at scene point `pos` (or the middle of the
        canvas), except that a single file dropped on an Input (`target`) becomes its file. Dropped on the start
        panel, they start a new project."""
        projects = [path for path in paths if path.lower().endswith(EXTENSION) and os.path.isfile(path)]
        if projects:
            if self.maybe_save():
                self._open_path(projects[0])
            return
        files = audio_files(paths)
        if not files:
            dialogs.show_error(self, file_text.NO_AUDIO_FILES)
            return
        if isinstance(self.panel, StartPanel) and self.panel.isVisible():
            if not self.maybe_save():
                return
            self._show(new_graph(), ViewState(), None)
            pos = target = None
        self._close_panel()
        scene = self.view.scene()
        if target is not None:
            scene.set_input_file(target, files[0])
            return
        if pos is None:
            pos = self.view.mapToScene(self.view.viewport().rect().center())
        scene.add_inputs(files, pos)









