"""The Project Settings panel, and the rows of settings it shares with Settings."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from canvas.node.fields import choice_field
from document.field_values import SETTINGS
from document.graph import GRID
from strings import settings_text
from theme import FIELD_STYLE
from ui.panels.panels import PANEL_MARGIN, Panel, PanelButton

SETTINGS_WIDTH = 400
SETTINGS_INDENT = 16  # of a Settings section's items, under its heading
CONTENT_WIDTH = SETTINGS_WIDTH - 2 * PANEL_MARGIN
SETTINGS_CAPTION_GAP = 16  # between a project setting's caption and its dropdown, roomier than a node field's


def settings_grid() -> QGridLayout:
    """A grid of a caption column and a column of fields."""
    grid = QGridLayout()
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setSpacing(0)
    grid.setHorizontalSpacing(SETTINGS_CAPTION_GAP)
    grid.setColumnStretch(1, 1)
    return grid


def add_settings(grid: QGridLayout, row: int, value, changed, indent: int = 0) -> tuple[dict[str, QWidget], int]:
    """Add a row to a settings_grid for each project-wide setting (see graph.SETTINGS) from `row` down: its caption,
    indented by `indent`, and a dropdown showing `value(name)` that calls `changed(name, value)` when another choice
    is made. Returns the dropdowns by setting name, and the row below the last."""
    fields = {}
    captions = {"rate": settings_text.RATE_CAPTION, "resampling": settings_text.RESAMPLING_CAPTION}
    for i, (name, caption) in enumerate(captions.items()):
        field = choice_field(name, SETTINGS[name], value(name), mark_default=True)
        field.setStyleSheet(FIELD_STYLE)
        field.setFixedHeight(GRID)
        field.setFocusPolicy(Qt.StrongFocus)
        field.currentIndexChanged.connect(lambda index, name=name, field=field: changed(name, field.itemData(index)))
        fields[name] = field
        if i:
            grid.setRowMinimumHeight(row, 8)
            row += 1
        label = QLabel(caption)
        label.setContentsMargins(indent, 0, 0, 0)
        grid.addWidget(label, row, 0)
        grid.addWidget(field, row, 1)
        row += 1
    return fields, row


class ProjectSettingsPanel(Panel):
    """The open project's project-wide settings (see graph.SETTINGS), each a dropdown, with a Close button.

    `window` is the MainWindow. A change is an edit to the project like any other: one undo step, which marks it
    modified. The dropdowns follow the project while the panel is open, so undoing a change shows here too.
    """

    def __init__(self, window) -> None:
        super().__init__(window)
        self.scene = window.view.scene()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(PANEL_MARGIN, PANEL_MARGIN, PANEL_MARGIN, PANEL_MARGIN)
        layout.setSpacing(0)
        layout.addWidget(QLabel(settings_text.PROJECT_SETTINGS_HEADING))
        layout.addSpacing(16)

        grid = settings_grid()
        self.fields, _ = add_settings(grid, 0, self.scene.graph.setting, self.scene.set_setting)
        layout.addLayout(grid)

        layout.addSpacing(24)
        self.close_button = PanelButton(settings_text.PROJECT_SETTINGS_CLOSE)
        self.close_button.setObjectName("ok")
        self.close_button.setFocusPolicy(Qt.TabFocus)
        self.close_button.clicked.connect(self.dismiss)
        close_row = QHBoxLayout()
        close_row.addStretch()
        close_row.addWidget(self.close_button)
        layout.addLayout(close_row)
        self.setFixedWidth(SETTINGS_WIDTH)
        self.scene.edited.connect(self._show_settings)

    def _show_settings(self) -> None:
        """Show the project's settings as they are now, as after an undo."""
        for name, field in self.fields.items():
            index = max(field.findData(self.scene.graph.setting(name)), 0)
            if index != field.currentIndex():
                field.blockSignals(True)
                field.setCurrentIndex(index)
                field.blockSignals(False)

    def tab_order(self) -> list[QWidget]:
        return [*self.fields.values(), self.close_button]

    def open(self) -> None:
        super().open()
        next(iter(self.fields.values())).setFocus(Qt.OtherFocusReason)
