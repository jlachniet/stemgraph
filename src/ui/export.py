"""The Build dialog: which Outputs to build, the folder to write them to, and the file format with its options. It
comes before anything else a build does, since the Outputs chosen decide what the build checks and pays for."""

import os
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from building.names import output_names
from canvas.node.fields import choice_field
from document.field_values import RATES, SETTINGS
from document.graph import GRID, Graph
from dsp import formats
from strings import build_text
from theme import FIELD_STYLE, MENU_HEADING
from ui.output_list import OutputList

MARGIN = 16
CAPTION_GAP = 16  # between a caption and its field, as in Preferences
FOLDER_GAP = 8  # between the folder's caption, its box and Browse
BROWSE_PAD = 8  # either side of Browse's text: narrower than a standard button, leaving the folder more room
SECTION_GAP = MARGIN  # between the folder, the Outputs and the format
HEADING_GAP = 4  # between "Outputs to build:" and its list
OPTION_GAP = 4  # between the format's rows
FIELD_WIDTH = 10 * GRID  # of the dropdowns
FOLDER_WIDTH = 14 * GRID  # the folder box's least width, which sets the dialog's
RATE_LABELS = {RATES[value]: label for value, label, _ in SETTINGS["rate"]}


@dataclass
class BuildChoice:
    """What the Build dialog chose."""

    outputs: dict[int, bool]  # by Output node id, whether it's built
    folder: str
    export: formats.Export


def rate_label(rate: int) -> str:
    """"44.1 kHz"."""
    return RATE_LABELS.get(rate) or f"{rate / 1000:g} kHz"




class BuildDialog(QDialog):
    """Chooses the folder, the Outputs to build (an OutputList of them, in build order, named as by
    building/names.py), and the format; each format's options sit below it, indented by a grid cell (see
    docs/design.md). Build is the default, and is greyed out until an Output is chosen and the folder exists."""

    def __init__(self, parent, graph: Graph, name: str, folder: str, export: formats.Export,
                 browse: Callable[[QWidget, str], str]) -> None:
        """`browse(parent, start)` asks for a folder, starting at `start`; "" if cancelled."""
        super().__init__(parent)
        self.setWindowTitle(build_text.BUILD_TITLE.format(name=name))
        self.export = formats.Export(export.format, dict(export.options))
        self.rate = RATES[graph.setting("rate")]
        self.browse_folder = browse

        layout = QVBoxLayout(self)
        layout.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        layout.setSpacing(0)
        layout.setSizeConstraint(QLayout.SetFixedSize)  # grows and shrinks as options show and hide

        layout.addLayout(self._folder_row(folder))
        layout.addSpacing(SECTION_GAP)

        layout.addWidget(QLabel(build_text.BUILD_OUTPUTS_HEADING))
        layout.addSpacing(HEADING_GAP)
        names = output_names(graph)
        self.outputs = OutputList({node_id: name.strip() for node_id, name in names.items()},
                                  {node_id: graph.nodes[node_id].builds for node_id in names})
        self.outputs.itemSelectionChanged.connect(self._update_build)
        layout.addWidget(self.outputs)
        layout.addSpacing(SECTION_GAP)

        layout.addLayout(self._format_grid())

        self.note = QLabel()
        self.note.setStyleSheet(f"color: {MENU_HEADING};")
        self.note.setWordWrap(True)
        layout.addSpacing(8)
        layout.addWidget(self.note)

        layout.addSpacing(MARGIN + 8)
        layout.addWidget(self._button_box())

        self._show_options()
        self._update_build()

    def _folder_row(self, folder: str) -> QHBoxLayout:
        """The folder, its box taking the room its caption and Browse leave."""
        folder_row = QHBoxLayout()
        folder_row.setContentsMargins(0, 0, 0, 0)
        folder_row.setSpacing(FOLDER_GAP)
        self.folder = QLineEdit(folder)
        self._style(self.folder)
        self.folder.setMinimumWidth(FOLDER_WIDTH)
        self.folder.textChanged.connect(self._update_build)
        self.browse_button = QPushButton(build_text.BUILD_BROWSE)
        self.browse_button.setAutoDefault(False)
        self.browse_button.clicked.connect(self._browse)
        standard = self.browse_button.sizeHint().width()
        self.browse_button.setFixedWidth(
            self.browse_button.fontMetrics().horizontalAdvance(build_text.BUILD_BROWSE) + 2 * BROWSE_PAD)
        self.folder.setMinimumWidth(FOLDER_WIDTH + standard - self.browse_button.width())  # the room Browse gave up
        folder_row.addWidget(QLabel(build_text.BUILD_FOLDER_CAPTION))
        folder_row.addWidget(self.folder, 1)
        folder_row.addWidget(self.browse_button)
        return folder_row

    def _format_grid(self) -> QGridLayout:
        """The format, and below it every format's options, each on a row of its own, shown while its format (and
        choices) call for it."""
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(CAPTION_GAP)
        grid.setVerticalSpacing(OPTION_GAP)
        grid.setColumnStretch(1, 1)
        self.format_field = choice_field("format", formats.FORMAT_CHOICES, self.export.format)
        self._style(self.format_field)
        self.format_field.currentIndexChanged.connect(self._format_chosen)
        grid.addWidget(QLabel(build_text.BUILD_FORMAT_CAPTION), 0, 0)
        grid.addWidget(self.format_field, 0, 1, Qt.AlignLeft)

        self.option_rows: dict[str, tuple[QLabel, QWidget]] = {}
        for row, (option_name, option) in enumerate(formats.OPTIONS.items(), start=1):
            caption = QLabel(option.caption)
            caption.setContentsMargins(GRID, 0, 0, 0)  # a suboption of Format
            field = choice_field(option_name, option.choices, self.export.option(option_name))
            self._style(field)
            field.currentIndexChanged.connect(
                lambda index, option_name=option_name, field=field: self._option_chosen(option_name, field))
            grid.addWidget(caption, row, 0)
            grid.addWidget(field, row, 1, Qt.AlignLeft)
            self.option_rows[option_name] = (caption, field)
        return grid

    def _button_box(self) -> QDialogButtonBox:
        """Build, the default, and Cancel."""
        self.buttons = QDialogButtonBox()
        self.build_button = self.buttons.addButton(build_text.BUILD_OK, QDialogButtonBox.AcceptRole)
        self.build_button.setDefault(True)
        self.build_button.clicked.connect(self.accept)
        self.cancel_button = self.buttons.addButton(QDialogButtonBox.Cancel)
        self.cancel_button.setAutoDefault(False)
        self.cancel_button.clicked.connect(self.reject)
        return self.buttons

    @staticmethod
    def _style(field: QWidget) -> None:
        field.setStyleSheet(FIELD_STYLE)
        field.setFixedHeight(GRID)
        field.setFocusPolicy(Qt.StrongFocus)
        if not isinstance(field, QLineEdit):
            field.setMinimumWidth(FIELD_WIDTH)

    def _browse(self) -> None:
        folder = self.browse_folder(self, self.folder.text())
        if folder:
            self.folder.setText(os.path.normpath(folder))

    def _format_chosen(self, index: int) -> None:
        self.export = formats.Export(self.format_field.itemData(index), self.export.options)
        self._show_options()

    def _option_chosen(self, option_name: str, field) -> None:
        self.export = self.export.with_option(option_name, field.currentData())
        self._show_options()

    def _show_options(self) -> None:
        shown = self.export.shown_options()
        for option_name, (caption, field) in self.option_rows.items():
            caption.setVisible(option_name in shown)
            field.setVisible(option_name in shown)
        file_rate = self.export.file_rate(self.rate)
        if file_rate != self.rate:
            self.note.setText(build_text.BUILD_RESAMPLED.format(
                format=formats.FORMATS[self.export.format].label, rate=rate_label(self.rate),
                target=rate_label(file_rate)))
        self.note.setVisible(file_rate != self.rate)

    def _update_build(self) -> None:
        chosen = any(self.outputs.chosen().values())
        self.build_button.setEnabled(chosen and os.path.isdir(self.folder.text()))

    def choice(self) -> BuildChoice:
        return BuildChoice(self.outputs.chosen(), os.path.normpath(self.folder.text()), self.export)


def choose(parent, graph: Graph, name: str, folder: str, export: formats.Export,
           browse: Callable[[QWidget, str], str]) -> BuildChoice | None:
    """Show the Build dialog for the project called `name`, starting at `folder` and `export`. None if cancelled."""
    dialog = BuildDialog(parent, graph, name, folder, export, browse)
    return dialog.choice() if dialog.exec() == QDialog.Accepted else None
