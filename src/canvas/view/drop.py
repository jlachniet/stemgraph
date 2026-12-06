"""For EditorView: dropping audio files on the canvas."""

from PySide6.QtCore import QPoint, QPointF, Qt

from ui.audio_files import dropped_paths, is_audio_file


class FileDrops:
    """For EditorView: dropping audio files on the canvas. The view handles drops rather than the scene, which
    ignores them while in drag mode."""

    def _drop_target(self, paths: list[str], pos: QPoint) -> int | None:
        """The Input a drop at `pos` would set the file of: one is under it, and the drop is a single audio file."""
        if len(paths) != 1 or not is_audio_file(paths[0]):
            return None
        return self.scene().input_at(self.mapToScene(pos))

    def dragEnterEvent(self, event) -> None:
        if dropped_paths(event.mimeData()):
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        paths = dropped_paths(event.mimeData())
        if paths:
            self.scene().show_drop_target(self._drop_target(paths, event.position().toPoint()))
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self.scene().show_drop_target(None)

    def dropEvent(self, event) -> None:
        self.scene().show_drop_target(None)
        paths = dropped_paths(event.mimeData())
        if not paths:
            event.ignore()
            return
        event.setDropAction(Qt.CopyAction)
        event.accept()
        pos = event.position().toPoint()
        self.files_dropped.emit(paths, QPointF(self.mapToScene(pos)), self._drop_target(paths, pos))
