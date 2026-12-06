"""The Preferences panel: what new projects start with, the MVSEP account and the MVSEP cache."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from preferences import new_project_setting, set_new_project_setting
from strings import settings_text
from tasks import Task
from ui.panels.cache_settings import CacheSettings
from ui.panels.key_settings import KeySettings
from ui.panels.panels import PANEL_MARGIN, Panel, PanelButton
from ui.panels.project_settings import SETTINGS_INDENT, SETTINGS_WIDTH, add_settings, settings_grid


class SettingsPanel(KeySettings, CacheSettings, Panel):
    """Settings that aren't the open project's, in sections, each a heading with its items indented below: the
    project-wide settings new projects start with (kept in the settings file, see preferences.new_project_setting),
    and MVSEP: the account (see KeySettings) and the cache of its results (see CacheSettings and mvsep/store). A
    new project's settings and the cache's size limit apply as soon as they're chosen; the account has its own Log
    In and Log Out."""

    def __init__(self, window) -> None:
        super().__init__(window)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(PANEL_MARGIN, PANEL_MARGIN, PANEL_MARGIN, PANEL_MARGIN)
        layout.setSpacing(0)
        layout.addWidget(QLabel(settings_text.SETTINGS_HEADING))
        layout.addSpacing(16)

        # One grid for every section, so that all their fields line up: a heading spans it, and its items are
        # indented below it.
        self.grid = settings_grid()
        self.row = 0
        self.store = window.store
        self._add_new_project_section()
        self._add_gap(24)
        self._add_mvsep_section()
        layout.addLayout(self.grid)
        layout.addSpacing(24)
        layout.addLayout(self._buttons())
        self.setFixedWidth(SETTINGS_WIDTH)

        self.task: Task | None = None
        self._load_key()
        self.counted = None  # what the store held when last counted
        self._count()

    def _add_new_project_section(self) -> None:
        """The settings new projects start with."""
        self._add_full_width(QLabel(settings_text.NEW_PROJECT_SETTINGS_HEADING), indent=0)
        self._add_gap(8)
        self.fields, self.row = add_settings(
            self.grid, self.row, new_project_setting, set_new_project_setting, SETTINGS_INDENT)

    def _add_mvsep_section(self) -> None:
        """The MVSEP account, and the cache of its results."""
        self._add_full_width(QLabel(settings_text.MVSEP_SETTINGS_HEADING), indent=0)
        self._add_gap(8)
        self._add_key_rows()
        self._add_gap(16)  # more than between a field's notes and the next field, as the cache is a topic of its own
        self._add_cache_rows()

    def _buttons(self) -> QHBoxLayout:
        """The Close button below the settings."""
        buttons = QHBoxLayout()
        self.close_button = self._button(settings_text.SETTINGS_CLOSE, self.dismiss)
        buttons.addStretch()
        buttons.addWidget(self.close_button)
        return buttons

    def _add_full_width(self, widget: QWidget, indent: int = SETTINGS_INDENT) -> None:
        """Add a row to the grid of `widget` across both columns, indented by `indent`."""
        widget.setContentsMargins(indent, 0, 0, 0)
        self.grid.addWidget(widget, self.row, 0, 1, 2)
        self.row += 1

    def _add_gap(self, height: int) -> None:
        self.grid.setRowMinimumHeight(self.row, height)
        self.row += 1

    @staticmethod
    def _button(text: str, slot) -> PanelButton:
        button = PanelButton(text)
        button.setObjectName("ok")
        button.setFocusPolicy(Qt.TabFocus)
        button.clicked.connect(slot)
        return button

    def tab_order(self) -> list[QWidget]:
        return [*self.fields.values(), self.key_field, self.account_button, self.help,
                self.limit_field, self.open_folder_button, self.clear_button, self.close_button]

    def open(self) -> None:
        super().open()
        next(iter(self.fields.values())).setFocus(Qt.OtherFocusReason)
