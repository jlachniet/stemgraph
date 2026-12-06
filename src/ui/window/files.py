"""For MainWindow: new, opening and saving projects, and the folder their dialogs start in."""

import os
from pathlib import Path

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QFileDialog

from document.project import EXTENSION, ProjectError, ViewState, load, save, snapshot
from preferences import app_settings, new_graph
from strings import app_text, file_text
from ui import dialogs
from ui.window.recent import same_file

PROJECT_FILTER = file_text.PROJECT_FILTER.format(extension=EXTENSION)
OPEN_FILTER = PROJECT_FILTER + ";;" + file_text.ALL_FILES_FILTER  # loading checks the contents, so any file will do
LAST_PROJECT_DIR_KEY = "last_project_dir"  # QSettings key: folder the project dialogs last used



class ProjectFiles:
    """For MainWindow: new, opening and saving projects, and the folder their dialogs start in."""

    # --- File actions ---

    def new(self) -> None:
        if self.maybe_save():
            self._show(new_graph(), ViewState(), None)

    def open(self) -> None:
        if not self.maybe_save():
            return
        path, _ = QFileDialog.getOpenFileName(self, file_text.OPEN_PROJECT_TITLE, self._dialog_dir(), OPEN_FILTER)
        if path:
            self._remember_dir(path)
            self._open_path(path)

    def open_file(self, path: str) -> bool:
        """Open the project at `path`, chosen from the recent projects or passed on the command line; whether it
        opened. A missing file is dropped from the recent projects."""
        if not os.path.isfile(path):
            dialogs.show_error(self, file_text.PROJECT_NOT_FOUND.format(file=Path(path).name, path=path))
            self._remove_recent(path)
            return False
        return self.maybe_save() and self._open_path(path)

    def _open_path(self, path: str) -> bool:
        try:
            graph, view = load(path)
        except (ProjectError, OSError) as error:
            reason = error if isinstance(error, ProjectError) else (error.strerror or error)
            dialogs.show_error(self, file_text.CANT_OPEN.format(file=Path(path).name, reason=reason))
            return False
        self._show(graph, view, path)
        self._add_recent(path)
        return True

    def save(self) -> bool:
        if self.path is None:
            return self.save_as()
        return self._save_to(self.path)

    def save_as(self) -> bool:
        name = Path(self.path).name if self.path else app_text.UNTITLED + EXTENSION
        start = os.path.join(self._dialog_dir(), name)
        path, _ = QFileDialog.getSaveFileName(self, file_text.SAVE_PROJECT_TITLE, start, PROJECT_FILTER)
        if not path:
            return False
        if not path.lower().endswith(EXTENSION):
            path += EXTENSION
        self._remember_dir(path)
        return self._save_to(path)

    def _save_to(self, path: str) -> bool:
        graph = self.view.scene().graph
        try:
            save(graph, self.view.view_state(), path)
        except OSError as error:
            dialogs.show_error(self, file_text.CANT_SAVE.format(file=Path(path).name, reason=error.strerror or error))
            return False
        if self.path is None or not same_file(self.path, path):
            folder = self._export_dir or (self._stored_export_dir(self.path) if self.path else None)
            if folder:
                self._store_export_dir(path, folder)  # Save As keeps the export folder
        self.path = path
        self._saved = snapshot(graph)
        self._update_title()
        self._add_recent(path)
        return True

    # --- Dialog folder ---

    def _dialog_dir(self) -> str:
        documents = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
        folder = app_settings().value(LAST_PROJECT_DIR_KEY, documents)
        return folder if os.path.isdir(folder) else documents

    def _remember_dir(self, path: str) -> None:
        app_settings().setValue(LAST_PROJECT_DIR_KEY, str(Path(path).parent))
