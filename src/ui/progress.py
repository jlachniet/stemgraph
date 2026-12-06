"""The build progress window: the current step, "Step 3/7" with what the build is waiting on ("Step 3/7 ·
uploading to MVSEP"), and a log. The build runs on a background thread. Before the files are written, it asks what
to do about any that would clip."""

import html
import threading

from PySide6.QtCore import QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout

from building.plan import DONE, ERROR, INFO, WARNING, Plan
from building.run import run as run_build
from strings import progress_text
from theme import FIELD_BACKGROUND, FIELD_BORDER, TEXT
from ui.clip_dialog import ask_about_clipping

LOG_COLORS = {
    INFO: TEXT.name(),
    WARNING: "#ffca16",  # amber-11 (Radix dark)
    ERROR: "#ff9592",    # red-11 (Radix dark)
    DONE: TEXT.name(),   # but its "Done." is DONE_COLOR
}
DONE_COLOR = "#71d083"  # grass-11 (Radix dark), like the Build button and Outputs: a yellower green than green-11
LOG_STYLE = f"""
QPlainTextEdit {{
    background: {FIELD_BACKGROUND}; color: {TEXT.name()};
    border: 1px solid {FIELD_BORDER}; border-radius: 3px;
}}
"""
MARGIN = 16
TOP_MARGIN = 8  # the title bar already sets the dialog's contents apart










class BuildThread(QThread):
    step_started = Signal(int, str)
    activity = Signal(str)  # what the build is waiting on: an ACTIVITY_ string
    logged = Signal(str, str)  # kind, text
    finished_build = Signal(bool)  # True if every file was written
    # (file name, peak in dBFS) of each file that would clip; the build waits until `answer` is called
    clipping = Signal(list)

    def __init__(self, plan: Plan, folder: str, token: str | None = None) -> None:
        super().__init__()
        self.plan = plan
        self.folder = folder
        self.token = token
        self.cancel_requested = threading.Event()
        self._answered = threading.Event()
        self._answer: float | None = None

    def run(self) -> None:
        ok = run_build(self.plan, self.folder, self.step_started.emit, self.logged.emit,
                       self.cancel_requested.is_set, self.token, activity=self.activity.emit,
                       choose_gain=self.choose_gain)
        self.finished_build.emit(ok)

    def choose_gain(self, peaks: list[tuple[str, float]]) -> float | None:
        """Called on the build's thread: ask on the main thread what to do about clipping, and wait for the answer.
        Cancelling there cancels the build."""
        self._answered.clear()
        self.clipping.emit(peaks)
        self._answered.wait()
        if self._answer is None:
            self.cancel_requested.set()
        return self._answer

    def answer(self, gain: float | None) -> None:
        """Called on the main thread with the answer to `clipping`."""
        self._answer = gain
        self._answered.set()


class ProgressDialog(QDialog):
    """Runs a build and shows its progress. Esc and ✕ cancel while it runs, and close it afterwards."""

    def __init__(self, parent, plan: Plan, folder: str, title: str, token: str | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.folder = folder
        self.total = len(plan.steps)
        self.succeeded = False
        self.shown_count = 0  # the step count shown
        self.activity_text = ""  # what the build is waiting on, shown after the step count while it runs

        self.step = QLabel(progress_text.STARTING)
        font = self.step.font()
        font.setBold(True)
        self.step.setFont(font)
        self.count = QLabel()
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setStyleSheet(LOG_STYLE)
        self.log.setFont(QFont("Consolas"))
        self.log.setMinimumSize(560, 240)

        self.buttons = QDialogButtonBox()
        self.cancel_button = self.buttons.addButton(QDialogButtonBox.Cancel)
        self.cancel_button.clicked.connect(self.cancel)
        self.open_button = QPushButton(progress_text.OPEN_FOLDER)
        self.open_button.clicked.connect(self.open_folder)
        self.close_button = self.buttons.addButton(QDialogButtonBox.Close)
        self.close_button.clicked.connect(self.accept)
        self.open_button.hide()
        self.close_button.hide()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(MARGIN, TOP_MARGIN, MARGIN, MARGIN)
        layout.setSpacing(8)
        layout.addWidget(self.step)
        layout.addWidget(self.count)
        layout.addWidget(self.log, 1)
        layout.addSpacing(MARGIN - 8)
        layout.addWidget(self.buttons)
        self._show_count(0)

        self.thread = BuildThread(plan, folder, token)
        self.thread.step_started.connect(self._step_started)
        self.thread.activity.connect(self._activity)
        self.thread.logged.connect(self._logged)
        self.thread.finished_build.connect(self._finished)
        self.thread.clipping.connect(self._clipping)

    def exec(self) -> int:
        self.thread.start()
        return super().exec()

    def running(self) -> bool:
        return self.thread.isRunning() or self.close_button.isHidden()

    def _show_count(self, done: int) -> None:
        self.shown_count = done
        if self.activity_text:
            text = progress_text.STEP_COUNT_ACTIVITY.format(done=done, total=self.total, activity=self.activity_text)
        else:
            text = progress_text.STEP_COUNT.format(done=done, total=self.total)
        self.count.setText(text)

    def _step_started(self, index: int, label: str) -> None:
        self.step.setText(label)
        self._show_count(index + 1)

    def _activity(self, text: str) -> None:
        self.activity_text = text
        self._show_count(self.shown_count)

    def _logged(self, kind: str, text: str) -> None:
        color = LOG_COLORS[kind]
        done = progress_text.LOG_DONE if kind == DONE and text.startswith(progress_text.LOG_DONE) else ""
        head = f'<span style="color:{DONE_COLOR}">{html.escape(done)}</span>' if done else ""
        self.log.appendHtml(f'<span style="color:{color}; white-space:pre-wrap">{head}'
                            f'{html.escape(text[len(done):])}</span>')

    def _clipping(self, peaks: list) -> None:
        gain = ask_about_clipping(self, [tuple(item) for item in peaks], self.thread.plan.export.floating)
        if gain is None:
            self.cancel_button.setEnabled(False)
        self.thread.answer(gain)

    def _finished(self, ok: bool) -> None:
        self.thread.wait()
        self.succeeded = ok
        self.activity_text = ""
        self._show_count(self.shown_count)
        if ok:
            self.step.setText(progress_text.DONE)
            self._show_count(self.total)
            self.buttons.addButton(self.open_button, QDialogButtonBox.ActionRole)
            self.open_button.show()
        elif self.thread.cancel_requested.is_set():
            self.step.setText(progress_text.CANCELLED)
        else:
            self.step.setText(progress_text.BUILD_FAILED)
        self.cancel_button.hide()
        self.close_button.show()
        self.close_button.setDefault(True)
        self.close_button.setFocus()

    def cancel(self) -> None:
        if not self.thread.cancel_requested.is_set():
            self.thread.cancel_requested.set()
            self.cancel_button.setEnabled(False)
            self._logged(INFO, progress_text.CANCELLING)

    def open_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.folder))

    def reject(self) -> None:  # Esc and ✕
        if self.running():
            self.cancel()
        else:
            super().reject()

    def closeEvent(self, event) -> None:
        if self.running():
            self.cancel()
            event.ignore()
        else:
            event.accept()
