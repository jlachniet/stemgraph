"""For EditorView: its cursor modes, Edit and Drag, with Space held for Drag while it's down."""

from PySide6.QtCore import Qt

from canvas.view.controls import DRAG


class CursorModes:
    """For EditorView: its cursor modes, Edit and Drag, with Space held for Drag while it's down."""

    def mode(self) -> str:
        return self._mode

    def set_mode(self, mode: str) -> None:
        self._mode = mode
        self._mode_changed()
        self.mode_changed.emit(mode)

    def _effective_mode(self) -> str:
        return DRAG if self._space_held else self._mode

    def _mode_changed(self) -> None:
        mode = self._effective_mode()
        if mode == DRAG:
            self._leave_text_box()
        self.controls.show_mode(mode)
        self._update_cursor()

    def _update_cursor(self) -> None:
        if self._pan_from is not None:
            self.viewport().setCursor(Qt.ClosedHandCursor)
        elif self._effective_mode() == DRAG:
            self.viewport().setCursor(Qt.OpenHandCursor)
        else:
            self.viewport().unsetCursor()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Space and not self._typing():
            if not event.isAutoRepeat():
                self._space_held = True
                self._mode_changed()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:
        if event.key() == Qt.Key_Space and self._space_held:
            if not event.isAutoRepeat():
                self._space_held = False
                self._mode_changed()
            return
        super().keyReleaseEvent(event)

    def focusOutEvent(self, event) -> None:
        if self._space_held:  # the Space release may go to another window
            self._space_held = False
            self._mode_changed()
        super().focusOutEvent(event)
