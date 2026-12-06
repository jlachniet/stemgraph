"""For MainWindow: the recently opened or saved projects, and the File menu's list of them."""

import os
from pathlib import Path

from preferences import app_settings
from strings import canvas_text

MAX_RECENT = 10
RECENT_FILES_KEY = "recent_files"         # QSettings key: recently opened or saved projects, newest first


class RecentFiles:
    """For MainWindow: the recently opened or saved projects, and the File menu's list of them."""

    def recent_files(self) -> list[str]:
        value = app_settings().value(RECENT_FILES_KEY, [])
        if isinstance(value, str):  # QSettings returns a one-item list as a plain string
            value = [value]
        return [str(p) for p in value or []]

    def _set_recent_files(self, paths: list[str]) -> None:
        settings = app_settings()
        if paths:
            settings.setValue(RECENT_FILES_KEY, paths[:MAX_RECENT])
        else:
            settings.remove(RECENT_FILES_KEY)
        self._update_recent_menu()
        self.recent_changed.emit()

    def _add_recent(self, path: str) -> None:
        path = os.path.abspath(path).replace("\\", "/")
        self._set_recent_files([path] + [p for p in self.recent_files() if not same_file(p, path)])

    def _remove_recent(self, path: str) -> None:
        self._set_recent_files([p for p in self.recent_files() if not same_file(p, path)])

    def _update_recent_menu(self) -> None:
        menu = self.recent_menu
        menu.clear()
        paths = self.recent_files()
        for path, label in zip(paths, recent_labels(paths), strict=True):
            action = menu.addAction(label)
            action.setToolTip(path)
            action.triggered.connect(lambda checked=False, p=path: self.open_recent(p))
        if paths:
            menu.addSeparator()
            menu.addAction(canvas_text.MENU_CLEAR_RECENT).triggered.connect(lambda: self._set_recent_files([]))
        menu.setEnabled(bool(paths))


def recent_labels(paths: list[str]) -> list[str]:
    """Menu labels for the recent files: "&1 name", with the parent folder added when names clash."""
    names = [Path(p).stem for p in paths]
    labels = []
    for i, (path, name) in enumerate(zip(paths, names, strict=True), start=1):
        text = name
        if names.count(name) > 1:
            text = canvas_text.RECENT_ITEM_FOLDER.format(name=name, folder=Path(path).parent.name or Path(path).parent)
        text = text.replace("&", "&&")
        number = f"&{i}" if i < 10 else str(i)
        labels.append(canvas_text.RECENT_ITEM.format(number=number, name=text))
    return labels


def same_file(a: str, b: str) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))
