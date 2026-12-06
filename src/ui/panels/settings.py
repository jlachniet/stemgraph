"""The Settings panel: what new projects start with, the MVSEP API key and the saved separations."""

import html

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from document.graph import GRID
from preferences import new_project_setting, set_new_project_setting
from separation.mvsep import credentials, mvsep, web
from strings import mvsep_text, settings_text
from tasks import Task
from theme import FIELD_STYLE
from ui.panels.cache_settings import CacheSettings
from ui.panels.panels import PANEL_MARGIN, Panel, PanelButton, fit_height, link, muted_label
from ui.panels.project_settings import CONTENT_WIDTH, SETTINGS_INDENT, SETTINGS_WIDTH, add_settings, settings_grid


class SettingsPanel(CacheSettings, Panel):
    """Settings that aren't the open project's, in sections, each a heading with its items indented below: the
    project-wide settings new projects start with (kept in the settings file, see preferences.new_project_setting), the
    saved MVSEP results (see separation/store), and MVSEP's, the API key, kept in the system's password store (see
    separation/mvsep/credentials.py). Saving a key checks it with MVSEP first, and shows the account's balance. A new
    project's settings and the size limit apply as soon as they're chosen; the key has its own Save, so its section
    is last, next to the buttons."""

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
        self._add_cache_section()
        self._add_gap(24)
        self._add_key_section()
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

    def _add_key_section(self) -> None:
        """The MVSEP API key, with where to get one, and the account it belongs to."""
        self._add_full_width(QLabel(settings_text.MVSEP_SETTINGS_HEADING), indent=0)
        self._add_gap(8)
        self.key_field = QLineEdit()
        self.key_field.setEchoMode(QLineEdit.Password)
        self.key_field.setStyleSheet(FIELD_STYLE)
        self.key_field.setFixedHeight(GRID)
        self.key_field.textChanged.connect(self._update_buttons)
        self.key_field.returnPressed.connect(self.save_key)
        key_caption = QLabel(settings_text.API_KEY_CAPTION)
        key_caption.setContentsMargins(SETTINGS_INDENT, 0, 0, 0)
        self.grid.addWidget(key_caption, self.row, 0)
        self.grid.addWidget(self.key_field, self.row, 1)
        self.row += 1
        self._add_gap(8)
        help_text = html.escape(settings_text.API_KEY_HELP, quote=False)
        help_text = help_text.format(link=link(web.KEY_URL), end="</a>")
        self.help = muted_label(help_text, rich=True)
        self._add_full_width(self.help)
        fit_height(self.help, CONTENT_WIDTH)
        self._add_gap(8)
        self.status = muted_label("")
        self.status.setWordWrap(True)
        self.status.setFixedWidth(CONTENT_WIDTH)
        self._add_full_width(self.status)

    def _buttons(self) -> QHBoxLayout:
        """The Remove, Save and Close buttons below the settings."""
        buttons = QHBoxLayout()
        self.remove_button = self._button(settings_text.API_KEY_REMOVE, self.remove_key)
        self.save_button = self._button(settings_text.API_KEY_SAVE, self.save_key)
        self.close_button = self._button(settings_text.SETTINGS_CLOSE, self.dismiss)
        buttons.addWidget(self.remove_button)
        buttons.addStretch()
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.close_button)
        return buttons

    def _load_key(self) -> None:
        """Show the saved API key, if any, and check it."""
        try:
            key = credentials.get_key()
        except credentials.KeyStoreError as error:
            key = None
            self._show_status(str(error))
        self._show_saved(key)
        if key:
            self._check(key, save=False)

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

    def _show_saved(self, key: str | None) -> None:
        """Show whether a key is saved: only as "Saved (ends in abcd)" in the empty box, never the key itself."""
        self.saved = bool(key)
        if key:
            hint = credentials.hint(key)
            self.key_field.setPlaceholderText(settings_text.API_KEY_SAVED_PLACEHOLDER.format(hint=hint) if hint
                                              else settings_text.API_KEY_SAVED_PLACEHOLDER_SHORT)
        else:
            self.key_field.setPlaceholderText(settings_text.API_KEY_PLACEHOLDER)
        self._update_buttons()

    def _update_buttons(self) -> None:
        busy = self.task is not None
        self.save_button.setEnabled(bool(self.key_field.text().strip()) and not busy)
        self.remove_button.setEnabled(self.saved and not busy)

    def _show_status(self, text: str) -> None:
        self.status.setText(text)
        self.status.setFixedHeight(self.status.heightForWidth(self.status.width()))
        if self.isVisible():
            self.setFixedSize(self.width(), self.sizeHint().height())
            self.place()

    def save_key(self) -> None:
        key = self.key_field.text().strip()
        if key and self.task is None:
            self._check(key, save=True)

    def _check(self, key: str, save: bool) -> None:
        """Check a key with MVSEP, and show its account; if `save`, save it unless MVSEP turns it down."""
        self._show_status(settings_text.API_KEY_CHECKING)
        self.task = Task(lambda: mvsep.account(key))
        self.task.finished.connect(lambda account, error: self._checked(key, save, account, error))
        self.task.start()
        self._update_buttons()

    def _checked(self, key: str, save: bool, account, error) -> None:
        self.task = None
        if isinstance(error, web.AuthError):
            self._show_status(str(error))
            self._update_buttons()
            return
        if save:
            try:
                credentials.set_key(key)
            except credentials.KeyStoreError as store_error:
                self._show_status(str(store_error))
                self._update_buttons()
                return
            self.key_field.clear()
            self._show_saved(key)
        if error is not None:
            reason = error if isinstance(error, web.MvsepError) else mvsep_text.MVSEP_BAD_REPLY
            self._show_status(settings_text.API_KEY_SAVED_UNCHECKED.format(reason=reason))
        else:
            premium = settings_text.PREMIUM_ON if account.premium else settings_text.PREMIUM_OFF
            template = settings_text.API_KEY_ACCOUNT if account.name else settings_text.API_KEY_ACCOUNT_NO_NAME
            self._show_status(template.format(name=account.name, credits=account.credits, premium=premium))
        self._update_buttons()

    def remove_key(self) -> None:
        try:
            credentials.delete_key()
        except credentials.KeyStoreError as error:
            self._show_status(str(error))
            return
        self._show_saved(None)
        self._show_status(settings_text.API_KEY_REMOVED)

    def tab_order(self) -> list[QWidget]:
        return [*self.fields.values(), self.limit_field, self.open_folder_button, self.clear_button, self.key_field,
                self.help, self.remove_button, self.save_button, self.close_button]

    def open(self) -> None:
        super().open()
        next(iter(self.fields.values())).setFocus(Qt.OtherFocusReason)
