"""The build progress window: the current step, "Step 3/7" with what the build is waiting on ("Step 3/7 ·
uploading to MVSEP"), and a log. The build runs on a background thread. Before the files are written, it asks what
to do about any that would clip."""

import html
import math
import threading

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

import build
import strings
from editor import FIELD_BACKGROUND, FIELD_BORDER, FIELD_STYLE, GRID, MENU_HEADING, PAID, TEXT

LOG_COLORS = {
    build.INFO: TEXT.name(),
    build.WARNING: "#ffca16",  # amber-11 (Radix dark)
    build.ERROR: "#ff9592",    # red-11 (Radix dark)
    build.DONE: TEXT.name(),   # but its "Done." is DONE_COLOR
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
COLUMN_GAP = 24
CLIP_ROWS = 8  # a longer list of clipping files scrolls
MAX_TURN_DOWN = 60.0  # dB


def turn_down_default(peak: float) -> float:
    """What the clipping prompt suggests turning every file down by, for a loudest peak of `peak` dBFS: the whole dB
    that brings it to 0 dBFS or below (2.96 dB gives 3). Rounded first, so that 3.0000000001 dB still gives 3."""
    return float(min(MAX_TURN_DOWN, math.ceil(round(peak, 6))))


def _signed(db: float) -> str:
    """"+0.50", "−0.04"."""
    return f"{db:+.2f}".replace("-", "−")


class ClipDialog(QDialog):
    """Lists the files that would clip, with their peaks, and asks how far to turn every file down. Turn Down is the
    default; Let Clip writes them as they are; Cancel (and Esc) cancels the build."""

    LET_CLIP = 2  # the result of Let Clip; Accepted is Turn Down

    def __init__(self, parent, peaks: list[tuple[str, float]], floating: bool) -> None:
        super().__init__(parent)
        self.setWindowTitle(strings.CLIP_TITLE)
        self.loudest = max(peak for _, peak in peaks)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        layout.setSpacing(MARGIN)
        if floating:
            intro = strings.CLIP_ONE_FLOAT if len(peaks) == 1 else strings.CLIP_MANY_FLOAT
        else:
            intro = strings.CLIP_ONE if len(peaks) == 1 else strings.CLIP_MANY
        layout.addWidget(QLabel(intro))
        layout.addWidget(self._list(peaks))
        if floating:
            note = QLabel(strings.CLIP_FLOAT_NOTE)
            note.setWordWrap(True)
            layout.addWidget(note)

        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(QLabel(strings.CLIP_GAIN_CAPTION))
        self.gain = QDoubleSpinBox()
        self.gain.setStyleSheet(FIELD_STYLE)
        self.gain.setFixedHeight(GRID)
        self.gain.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.gain.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.gain.setRange(0.0, MAX_TURN_DOWN)
        self.gain.setDecimals(1)
        self.gain.setSingleStep(1.0)
        self.gain.setSuffix(strings.DB_SUFFIX)
        self.gain.setFixedWidth(self.gain.fontMetrics().horizontalAdvance("00.0" + strings.DB_SUFFIX) + 16)
        self.gain.setValue(turn_down_default(self.loudest))
        row.addWidget(self.gain)
        row.addStretch(1)
        layout.addLayout(row)
        self.result_label = QLabel()
        layout.addWidget(self.result_label)

        self.buttons = QDialogButtonBox()
        self.turn_down_button = self.buttons.addButton(strings.CLIP_TURN_DOWN, QDialogButtonBox.AcceptRole)
        self.turn_down_button.clicked.connect(self.accept)
        self.turn_down_button.setDefault(True)
        self.let_clip_button = self.buttons.addButton(strings.CLIP_KEEP if floating else strings.CLIP_LET_CLIP,
                                                      QDialogButtonBox.ActionRole)
        self.let_clip_button.setAutoDefault(False)
        self.let_clip_button.clicked.connect(lambda: self.done(self.LET_CLIP))
        self.cancel_button = self.buttons.addButton(QDialogButtonBox.Cancel)
        self.cancel_button.setAutoDefault(False)
        self.cancel_button.clicked.connect(self.reject)
        layout.addWidget(self.buttons)

        self.gain.valueChanged.connect(self._show_result)
        self._show_result()
        self.setMinimumWidth(420)
        self.turn_down_button.setFocus()  # not the box, which would open with its number selected

    def _list(self, peaks: list[tuple[str, float]]) -> QWidget:
        """The files and their peaks, loudest first, in two columns; scrolling past CLIP_ROWS of them."""
        table = QWidget()
        grid = QGridLayout(table)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(COLUMN_GAP)
        grid.setVerticalSpacing(4)
        for row, (file_name, peak) in enumerate(sorted(peaks, key=lambda item: -item[1])):
            name = QLabel(strings.CLIP_FILE.format(file=file_name))
            name.setTextFormat(Qt.PlainText)
            grid.addWidget(name, row, 0)
            grid.addWidget(QLabel(strings.CLIP_PEAK.format(db=peak)), row, 1, Qt.AlignRight)
        grid.setColumnStretch(0, 1)
        if len(peaks) <= CLIP_ROWS:
            return table
        scroll = QScrollArea()
        scroll.setWidget(table)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        rows = table.sizeHint().height() * CLIP_ROWS // len(peaks)
        scroll.setFixedHeight(rows)
        return scroll

    def _show_result(self) -> None:
        result = self.loudest - self.gain.value()
        self.result_label.setText(strings.CLIP_RESULT.format(db=_signed(result)))
        color = PAID.name() if result > 0 else MENU_HEADING  # amber while it would still clip
        self.result_label.setStyleSheet(f"color: {color};")
        self.turn_down_button.setEnabled(self.gain.value() > 0)

    def chosen(self) -> float | None:
        """Show the prompt. Returns the dB to turn every file down by (0 to let them clip), or None to cancel."""
        result = self.exec()
        if result == QDialog.Accepted:
            return self.gain.value()
        return 0.0 if result == self.LET_CLIP else None


def ask_about_clipping(parent, peaks: list[tuple[str, float]], floating: bool) -> float | None:
    """Ask what to do about files that would clip, given (file name, peak in dBFS) of each: how many dB to turn every
    file down by (0 to let them clip), or None to cancel the build. `floating` says the files are 32-bit float, which
    keeps the peaks."""
    return ClipDialog(parent, peaks, floating).chosen()


class BuildThread(QThread):
    step_started = Signal(int, str)
    activity = Signal(str)  # what the build is waiting on: an ACTIVITY_ string
    logged = Signal(str, str)  # kind, text
    finished_build = Signal(bool)  # True if every file was written
    # (file name, peak in dBFS) of each file that would clip; the build waits until `answer` is called
    clipping = Signal(list)

    def __init__(self, plan: build.Plan, folder: str, token: str | None = None) -> None:
        super().__init__()
        self.plan = plan
        self.folder = folder
        self.token = token
        self.cancel_requested = threading.Event()
        self._answered = threading.Event()
        self._answer: float | None = None

    def run(self) -> None:
        ok = build.run(self.plan, self.folder, self.step_started.emit, self.logged.emit,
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

    def __init__(self, parent, plan: build.Plan, folder: str, title: str, token: str | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.folder = folder
        self.total = len(plan.steps)
        self.succeeded = False
        self.shown_count = 0  # the step count shown
        self.activity_text = ""  # what the build is waiting on, shown after the step count while it runs

        self.step = QLabel(strings.STARTING)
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
        self.open_button = QPushButton(strings.OPEN_FOLDER)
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
            text = strings.STEP_COUNT_ACTIVITY.format(done=done, total=self.total, activity=self.activity_text)
        else:
            text = strings.STEP_COUNT.format(done=done, total=self.total)
        self.count.setText(text)

    def _step_started(self, index: int, label: str) -> None:
        self.step.setText(label)
        self._show_count(index + 1)

    def _activity(self, text: str) -> None:
        self.activity_text = text
        self._show_count(self.shown_count)

    def _logged(self, kind: str, text: str) -> None:
        color = LOG_COLORS[kind]
        done = strings.LOG_DONE if kind == build.DONE and text.startswith(strings.LOG_DONE) else ""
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
            self.step.setText(strings.DONE)
            self._show_count(self.total)
            self.buttons.addButton(self.open_button, QDialogButtonBox.ActionRole)
            self.open_button.show()
        elif self.thread.cancel_requested.is_set():
            self.step.setText(strings.CANCELLED)
        else:
            self.step.setText(strings.BUILD_FAILED)
        self.cancel_button.hide()
        self.close_button.show()
        self.close_button.setDefault(True)
        self.close_button.setFocus()

    def cancel(self) -> None:
        if not self.thread.cancel_requested.is_set():
            self.thread.cancel_requested.set()
            self.cancel_button.setEnabled(False)
            self._logged(build.INFO, strings.CANCELLING)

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
