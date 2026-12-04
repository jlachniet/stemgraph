"""Running slow work, such as a request to MVSEP, on a background thread, with its result delivered on the GUI
thread."""

import threading
from collections.abc import Callable

from PySide6.QtCore import QObject, Signal


class Task(QObject):
    """Runs `function()` on a thread of its own once started. `finished(result, error)` is then emitted on the
    thread the Task was made on: error is None if it returned, otherwise the exception it raised."""

    finished = Signal(object, object)
    _done = Signal(object, object)  # emitted on the worker thread; queued to this object's thread

    _running: set["Task"] = set()  # kept alive until they finish, whoever else holds them

    def __init__(self, function: Callable) -> None:
        super().__init__()
        self.function = function
        self._done.connect(self._finish)

    def start(self) -> "Task":
        Task._running.add(self)
        threading.Thread(target=self._run, daemon=True).start()
        return self

    def _run(self) -> None:
        try:
            result = self.function()
        except Exception as error:  # delivered to whoever is waiting, as a result would be
            self._done.emit(None, error)
        else:
            self._done.emit(result, None)

    def _finish(self, result, error) -> None:
        Task._running.discard(self)
        self.finished.emit(result, error)
