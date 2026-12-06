"""The Build dialog's list of Outputs, the ones selected to be built highlighted."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QListWidget, QListWidgetItem

from document.graph import GRID
from strings import build_text
from theme import FIELD_BACKGROUND, FIELD_BORDER, FIELD_BORDER_ACTIVE, HOVER_BACKGROUND, TEXT

ROW_PAD = 6  # from the Output list's border to a row's text
SELECTED_BACKGROUND = "#205d9e"  # blue-7: an Output that will be built
OUTPUT_ROWS = 10  # a longer list of Outputs scrolls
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
        self.setToolTip(build_text.BUILD_OUTPUTS_TIP)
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
