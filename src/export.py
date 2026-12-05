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
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

import build
import formats
import strings
from editor import (
    FIELD_BACKGROUND,
    FIELD_BORDER,
    FIELD_BORDER_ACTIVE,
    FIELD_STYLE,
    GRID,
    HOVER_BACKGROUND,
    MENU_HEADING,
    TEXT,
    choice_field,
)
from graph import RATES, SETTINGS, Graph

MARGIN = 16
CAPTION_GAP = 16  # between a caption and its field, as in Settings
FOLDER_GAP = 8  # between the folder's caption, its box and Browse
BROWSE_PAD = 8  # either side of Browse's text: narrower than a standard button, leaving the folder more room
SECTION_GAP = MARGIN  # between the folder, the Outputs and the format
HEADING_GAP = 4  # between "Outputs to build:" and its list
OPTION_GAP = 4  # between the format's rows
OUTPUT_ROWS = 10  # a longer list of Outputs scrolls
ROW_PAD = 6  # from the Output list's border to a row's text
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


SELECTED_BACKGROUND = "#205d9e"  # blue-7: an Output that will be built
LIST_STYLE = f"""
QListWidget {{
    background: {FIELD_BACKGROUND}; color: {TEXT.name()};
    border: 1px solid {FIELD_BORDER}; border-radius: 3px; outline: none; padding: 1px 0;
}}
QListWidget:focus {{ border-color: {FIELD_BORDER_ACTIVE}; }}
QListWidget::item {{ height: {GRID}px; padding: 0 {ROW_PAD}px; border: none; }}
QListWidget::item:hover {{ background: {HOVER_BACKGROUND}; }}
QListWidget::item:selected {{ background: {SELECTED_BACKGROUND}; color: {TEXT.name()}; }}
QListWidget QScrollBar:vertical {{ background: {FIELD_BACKGROUND}; width: 10px; margin: 0 2px 0 0; }}
QListWidget QScrollBar::handle:vertical {{ background: {FIELD_BORDER}; border-radius: 4px; min-height: 24px; }}
QListWidget QScrollBar::handle:vertical:hover {{ background: {FIELD_BORDER_ACTIVE}; }}
QListWidget QScrollBar::add-line, QListWidget QScrollBar::sub-line {{ height: 0; }}
QListWidget QScrollBar::add-page, QListWidget QScrollBar::sub-page {{ background: none; }}
"""


class OutputList(QListWidget):
    """A multiple-selection list box of the Outputs: the ones selected (highlighted) are built. Clicking one selects
    it alone; Ctrl-click adds or removes one, Shift-click or dragging selects a run of them, and Ctrl+A all. A list
    of more than OUTPUT_ROWS scrolls."""

    def __init__(self, names: dict[int, str], built: dict[int, bool]) -> None:
        super().__init__()
        self.setStyleSheet(LIST_STYLE)
        self.setSelectionMode(QListWidget.ExtendedSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setUniformItemSizes(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setToolTip(strings.BUILD_OUTPUTS_TIP)
        for node_id, name in names.items():
            item = QListWidgetItem(name)
            item.setData(Qt.UserRole, node_id)
            self.addItem(item)
            item.setSelected(built[node_id])
        self.setFixedHeight(max(1, min(len(names), OUTPUT_ROWS)) * GRID + 4)  # the border and padding

    def items(self) -> list[QListWidgetItem]:
        return [self.item(row) for row in range(self.count())]

    def chosen(self) -> dict[int, bool]:
        """By Output node id, whether it's selected to be built."""
        return {item.data(Qt.UserRole): item.isSelected() for item in self.items()}


class BuildDialog(QDialog):
    """Chooses the folder, the Outputs to build (an OutputList of them, in build order, as build.output_names names
    them), and the format; each format's options sit below it, indented by a grid cell (see docs/design.md). Build
    is the default, and is greyed out until an Output is chosen and the folder exists."""

    def __init__(self, parent, graph: Graph, name: str, folder: str, export: formats.Export,
                 browse: Callable[[QWidget, str], str]) -> None:
        """`browse(parent, start)` asks for a folder, starting at `start`; "" if cancelled."""
        super().__init__(parent)
        self.setWindowTitle(strings.BUILD_TITLE.format(name=name))
        self.export = formats.Export(export.format, dict(export.options))
        self.rate = RATES[graph.setting("rate")]
        self.browse_folder = browse

        layout = QVBoxLayout(self)
        layout.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        layout.setSpacing(0)
        layout.setSizeConstraint(QLayout.SetFixedSize)  # grows and shrinks as options show and hide

        # The folder, its box taking the room its caption and Browse leave.
        folder_row = QHBoxLayout()
        folder_row.setContentsMargins(0, 0, 0, 0)
        folder_row.setSpacing(FOLDER_GAP)
        self.folder = QLineEdit(folder)
        self._style(self.folder)
        self.folder.setMinimumWidth(FOLDER_WIDTH)
        self.folder.textChanged.connect(self._update_build)
        self.browse_button = QPushButton(strings.BUILD_BROWSE)
        self.browse_button.setAutoDefault(False)
        self.browse_button.clicked.connect(self._browse)
        standard = self.browse_button.sizeHint().width()
        self.browse_button.setFixedWidth(
            self.browse_button.fontMetrics().horizontalAdvance(strings.BUILD_BROWSE) + 2 * BROWSE_PAD)
        self.folder.setMinimumWidth(FOLDER_WIDTH + standard - self.browse_button.width())  # the room Browse gave up
        folder_row.addWidget(QLabel(strings.BUILD_FOLDER_CAPTION))
        folder_row.addWidget(self.folder, 1)
        folder_row.addWidget(self.browse_button)
        layout.addLayout(folder_row)
        layout.addSpacing(SECTION_GAP)

        layout.addWidget(QLabel(strings.BUILD_OUTPUTS_HEADING))
        layout.addSpacing(HEADING_GAP)
        names = build.output_names(graph)
        self.outputs = OutputList({node_id: name.strip() for node_id, name in names.items()},
                                  {node_id: graph.nodes[node_id].builds for node_id in names})
        self.outputs.itemSelectionChanged.connect(self._update_build)
        layout.addWidget(self.outputs)
        layout.addSpacing(SECTION_GAP)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(CAPTION_GAP)
        grid.setVerticalSpacing(OPTION_GAP)
        grid.setColumnStretch(1, 1)
        self.format_field = choice_field("format", formats.FORMAT_CHOICES, self.export.format)
        self._style(self.format_field)
        self.format_field.currentIndexChanged.connect(self._format_chosen)
        grid.addWidget(QLabel(strings.BUILD_FORMAT_CAPTION), 0, 0)
        grid.addWidget(self.format_field, 0, 1, Qt.AlignLeft)

        # Every format's options, each on a row of its own, shown while its format (and choices) call for it.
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
        layout.addLayout(grid)

        self.note = QLabel()
        self.note.setStyleSheet(f"color: {MENU_HEADING};")
        self.note.setWordWrap(True)
        layout.addSpacing(8)
        layout.addWidget(self.note)

        layout.addSpacing(MARGIN + 8)
        self.buttons = QDialogButtonBox()
        self.build_button = self.buttons.addButton(strings.BUILD_OK, QDialogButtonBox.AcceptRole)
        self.build_button.setDefault(True)
        self.build_button.clicked.connect(self.accept)
        self.cancel_button = self.buttons.addButton(QDialogButtonBox.Cancel)
        self.cancel_button.setAutoDefault(False)
        self.cancel_button.clicked.connect(self.reject)
        layout.addWidget(self.buttons)

        self._show_options()
        self._update_build()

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
            self.note.setText(strings.BUILD_RESAMPLED.format(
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
