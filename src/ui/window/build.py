"""For MainWindow: the Build command, and the folders projects were last built to."""

import json
import os
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtWidgets import QApplication

from building import build
from building.plan import BuildProblems, Plan
from document.field_values import OFF
from dsp import formats
from mvsep.api import credentials
from mvsep.api.catalog import catalog
from preferences import app_settings
from strings import build_text, progress_text
from ui import dialogs, paid
from ui.progress import ProgressDialog

EXPORT_DIRS_KEY = "export_dirs"  # QSettings key: JSON object, project file -> folder it was last built to
UNTITLED_EXPORT_DIR_KEY = "untitled_export_dir"  # QSettings key: folder untitled projects were last built to
EXPORT_FORMAT_KEY = "export_format"  # QSettings key: JSON object, the format last built to (formats.Export.to_dict)


class BuildCommand:
    """For MainWindow: the Build command, and the folders projects were last built to."""

    def build(self) -> None:
        """Ask which Outputs to build, where and in what format; check the graph; confirm replacing files and paying
        for MVSEP; then build with a progress window. The Outputs come first, since they decide what the
        build checks and pays for."""
        try:
            token = credentials.get_key()
        except credentials.KeyStoreError:
            token = None  # then a build that needs it says so
        scene = self.view.scene()
        if not any(node.type_key == "output" for node in scene.graph.nodes.values()):
            self._show_problems([build_text.NOTHING_TO_BUILD])
            return
        choice = dialogs.choose_build(self, scene.graph, self._display_name(), self._export_dir_start(),
                                      export_format())
        if choice is None:
            return
        app_settings().setValue(EXPORT_FORMAT_KEY, json.dumps(choice.export.to_dict()))
        scene.set_values([(node_id, "build", "" if built else OFF) for node_id, built in choice.outputs.items()])
        # Processing an Input's audio with MVSEP, or aligning it, reads its whole file, to find it saved.
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            plan = build.make_plan(scene.graph, catalog(), self.store, bool(token), choice.export, self.alignments)
        except BuildProblems as error:
            QApplication.restoreOverrideCursor()
            self._show_problems(error.problems)
            return
        QApplication.restoreOverrideCursor()
        folder = choice.folder
        existing = build.existing_files(plan, folder)
        if existing and not dialogs.ask_to_replace(self, existing):
            return
        if plan.credits and not paid.confirm(self, plan, token):
            return
        self._export_dir = folder
        if self.path:
            self._store_export_dir(self.path, folder)
        else:
            app_settings().setValue(UNTITLED_EXPORT_DIR_KEY, folder)

        self.build_action.setEnabled(False)
        self.view.build_button.setEnabled(False)
        try:
            ProgressDialog(self, plan, folder, progress_text.PROGRESS_TITLE.format(name=self._display_name()),
                           token).exec()
        finally:
            self.build_action.setEnabled(True)
            self.view.build_button.setEnabled(True)
            self._use_results(plan)

    def _show_problems(self, problems: list[str]) -> None:
        listed = "\n".join(build_text.PROBLEM_ITEM.format(problem=p) for p in problems)
        dialogs.show_error(self, build_text.CANT_BUILD_YET.format(problems=listed))

    def _use_results(self, plan: Plan) -> None:
        """Give each MVSEP node the outputs its result really returned (even a failed build may have got some),
        and remember them for its model and options."""
        scene = self.view.scene()
        for node_id, key in plan.result_keys.items():
            result = self.store.get(self.store.resolve(key))  # found mid-build to be another's (see aliases.py)
            if node_id in scene.graph.nodes and result:
                returned = list(result.outputs.items())
                catalog().learn(result.model, result.options, returned)
                scene.use_returned_outputs(node_id, returned)
        self._update_title()

    def _export_dir_start(self) -> str:
        """Where the export folder prompt starts: the folder this project was last built to, if it still exists;
        otherwise the project's folder (Documents for untitled projects)."""
        documents = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
        if self.path:
            remembered, default = self._stored_export_dir(self.path), str(Path(self.path).parent)
        else:
            remembered, default = app_settings().value(UNTITLED_EXPORT_DIR_KEY), documents
        for folder in (self._export_dir, remembered, default, documents):
            if folder and os.path.isdir(folder):
                return folder
        return documents

    def _export_dirs(self) -> dict[str, str]:
        try:
            value = json.loads(app_settings().value(EXPORT_DIRS_KEY, "{}"))
        except (TypeError, ValueError):
            return {}
        return value if isinstance(value, dict) else {}

    def _stored_export_dir(self, project: str) -> str | None:
        folder = self._export_dirs().get(_path_key(project))
        return folder if isinstance(folder, str) else None

    def _store_export_dir(self, project: str, folder: str) -> None:
        folders = self._export_dirs()
        folders[_path_key(project)] = folder
        app_settings().setValue(EXPORT_DIRS_KEY, json.dumps(folders, ensure_ascii=False))


def export_format() -> formats.Export:
    """The format last built to, or the default."""
    try:
        data = json.loads(app_settings().value(EXPORT_FORMAT_KEY, "{}"))
    except (TypeError, ValueError):
        data = {}
    return formats.Export.from_dict(data)


def _path_key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path)).replace("\\", "/")
