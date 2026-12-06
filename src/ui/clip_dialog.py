"""The clipping prompt: asked before a build writes files that would clip, how far to turn every file down."""

import math

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from document.graph import GRID
from strings import build_text, node_text
from theme import FIELD_STYLE, MENU_HEADING, PAID
from ui.dialogs import DIALOG_MARGIN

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
        self.setWindowTitle(build_text.CLIP_TITLE)
        self.loudest = max(peak for _, peak in peaks)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(DIALOG_MARGIN, DIALOG_MARGIN, DIALOG_MARGIN, DIALOG_MARGIN)
        layout.setSpacing(DIALOG_MARGIN)
        if floating:
            intro = build_text.CLIP_ONE_FLOAT if len(peaks) == 1 else build_text.CLIP_MANY_FLOAT
        else:
            intro = build_text.CLIP_ONE if len(peaks) == 1 else build_text.CLIP_MANY
        layout.addWidget(QLabel(intro))
        layout.addWidget(self._list(peaks))
        if floating:
            note = QLabel(build_text.CLIP_FLOAT_NOTE)
            note.setWordWrap(True)
            layout.addWidget(note)

        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(QLabel(build_text.CLIP_GAIN_CAPTION))
        self.gain = QDoubleSpinBox()
        self.gain.setStyleSheet(FIELD_STYLE)
        self.gain.setFixedHeight(GRID)
        self.gain.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.gain.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.gain.setRange(0.0, MAX_TURN_DOWN)
        self.gain.setDecimals(1)
        self.gain.setSingleStep(1.0)
        self.gain.setSuffix(node_text.DB_SUFFIX)
        self.gain.setFixedWidth(self.gain.fontMetrics().horizontalAdvance("00.0" + node_text.DB_SUFFIX) + 16)
        self.gain.setValue(turn_down_default(self.loudest))
        row.addWidget(self.gain)
        row.addStretch(1)
        layout.addLayout(row)
        self.result_label = QLabel()
        layout.addWidget(self.result_label)

        self.buttons = QDialogButtonBox()
        self.turn_down_button = self.buttons.addButton(build_text.CLIP_TURN_DOWN, QDialogButtonBox.AcceptRole)
        self.turn_down_button.clicked.connect(self.accept)
        self.turn_down_button.setDefault(True)
        self.let_clip_button = self.buttons.addButton(build_text.CLIP_KEEP if floating else build_text.CLIP_LET_CLIP,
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
            name = QLabel(build_text.CLIP_FILE.format(file=file_name))
            name.setTextFormat(Qt.PlainText)
            grid.addWidget(name, row, 0)
            grid.addWidget(QLabel(build_text.CLIP_PEAK.format(db=peak)), row, 1, Qt.AlignRight)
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
        self.result_label.setText(build_text.CLIP_RESULT.format(db=_signed(result)))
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
