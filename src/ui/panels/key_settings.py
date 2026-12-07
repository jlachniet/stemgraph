"""For SettingsPanel: logging in to MVSEP with an API key, and the account the saved key belongs to."""

import html

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from document.graph import GRID
from mvsep.api import credentials, mvsep, web
from strings import mvsep_text, settings_text
from tasks import Task
from theme import FIELD_STYLE
from ui.panels.panels import fit_height, link, muted_label
from ui.panels.project_settings import CONTENT_WIDTH, SETTINGS_INDENT

NOTES_WIDTH = CONTENT_WIDTH - SETTINGS_INDENT
INLINE_BUTTON_STYLE = "QPushButton#ok { padding: 0 12px; }"  # less padding than a panel button, to fit a row of fields


class KeySettings:
    """For SettingsPanel: the MVSEP API key, a box for the API key with a button beside it. Log In checks the key
    with MVSEP before saving it in the system's password store (see mvsep/api/credentials.py). Then the box is
    locked, showing only the key's last few characters, the button says Log Out, which forgets the key, and the
    account's name, credits and whether Premium is on are shown below."""

    def _add_key_rows(self) -> None:
        self.saved = False
        self.key_field = QLineEdit()
        self.key_field.setEchoMode(QLineEdit.Password)
        self.key_field.setStyleSheet(FIELD_STYLE)
        self.key_field.setFixedHeight(GRID)
        self.key_field.textChanged.connect(self._update_account_button)
        self.key_field.returnPressed.connect(self.log_in)
        self.account_button = self._button(settings_text.MVSEP_LOG_IN, self._account_button_clicked)
        self.account_button.setStyleSheet(INLINE_BUTTON_STYLE)
        widths = []
        for text in (settings_text.MVSEP_LOG_OUT, settings_text.MVSEP_LOG_IN):
            self.account_button.setText(text)
            widths.append(self.account_button.sizeHint().width())
        self.account_button.setFixedSize(max(widths), GRID)  # so the box keeps its width when the text changes
        key_row = QHBoxLayout()
        key_row.setSpacing(8)
        key_row.addWidget(self.key_field, 1)
        key_row.addWidget(self.account_button)
        key_caption = QLabel(settings_text.API_KEY_CAPTION)
        key_caption.setContentsMargins(SETTINGS_INDENT, 0, 0, 0)
        self.grid.addWidget(key_caption, self.row, 0)
        self.grid.addLayout(key_row, self.row, 1)
        self.row += 1
        self._add_gap(8)
        self._add_full_width(self._notes())

    def _notes(self) -> QWidget:
        """Where to get a key, shown while logged out, and the account, or what the last check or Log Out found."""
        notes = QWidget()
        layout = QVBoxLayout(notes)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)  # a hidden label leaves no gap
        help_text = html.escape(settings_text.API_KEY_HELP, quote=False)
        self.help = muted_label(help_text.format(link=link(web.KEY_URL), end="</a>"), rich=True)
        fit_height(self.help, NOTES_WIDTH)
        self.status = muted_label("")
        self.status.setWordWrap(True)
        self.status.setFixedWidth(NOTES_WIDTH)
        self.status.hide()  # until there's something to say
        layout.addWidget(self.help)
        layout.addWidget(self.status)
        return notes

    def _load_key(self) -> None:
        """Show the saved key's account, if a key is saved, and check it."""
        try:
            key = credentials.get_key()
        except credentials.KeyStoreError as error:
            key = None
            self._show_status(str(error))
        self._show_logged_in(key)
        if key:
            self._check(key, save=False)

    def _show_logged_in(self, key: str | None) -> None:
        """Lock the box on `key`, showing only its last few characters, or with no key, open it to enter one."""
        self.saved = bool(key)
        if key:
            hint = credentials.hint(key)
            self.key_field.setPlaceholderText(settings_text.API_KEY_SAVED_PLACEHOLDER.format(hint=hint))
        else:
            self.key_field.setPlaceholderText(settings_text.API_KEY_PLACEHOLDER)
        self.key_field.setReadOnly(self.saved)
        self.key_field.setFocusPolicy(Qt.NoFocus if self.saved else Qt.StrongFocus)
        self.key_field.setCursor(Qt.ArrowCursor if self.saved else Qt.IBeamCursor)
        self.account_button.setText(settings_text.MVSEP_LOG_OUT if self.saved else settings_text.MVSEP_LOG_IN)
        self.help.setVisible(not self.saved)
        self._update_account_button()
        # The locked box takes no focus; left on it, Tab would start over from the top.
        if self.saved and QApplication.focusWidget() is self.key_field:
            self.account_button.setFocus(Qt.TabFocusReason)
        self._refit()

    def _update_account_button(self) -> None:
        self.account_button.setEnabled(self.saved or (bool(self.key_field.text().strip()) and self.task is None))

    def _account_button_clicked(self) -> None:
        if self.saved:
            self.log_out()
        else:
            self.log_in()

    def _show_status(self, text: str) -> None:
        self.status.setText(text)
        self.status.setVisible(bool(text))
        self.status.setFixedHeight(self.status.heightForWidth(self.status.width()))
        self._refit()

    def _refit(self) -> None:
        """Fit the panel's height to what's shown, once it's open."""
        if self.isVisible():
            # A nested layout passes a change in its size up only when it next runs, so the panel's size hint
            # would still be the old one
            self.status.parentWidget().layout().activate()
            self.layout().activate()
            self.setFixedSize(self.width(), self.sizeHint().height())
            self.place()

    def log_in(self) -> None:
        key = self.key_field.text().strip()
        if key and self.task is None:
            self._check(key, save=True)

    def _check(self, key: str, save: bool) -> None:
        """Check a key with MVSEP, and show its account; if `save`, save it unless MVSEP turns it down."""
        self._show_status(settings_text.API_KEY_CHECKING)
        task = Task(lambda: mvsep.account(key))
        self.task = task
        task.finished.connect(lambda account, error: self._checked(task, key, save, account, error))
        task.start()
        self._update_account_button()

    def _checked(self, task: Task, key: str, save: bool, account, error) -> None:
        if task is not self.task:
            return  # logged out since
        self.task = None
        self._update_account_button()
        if isinstance(error, web.AuthError):
            self._show_status(settings_text.API_KEY_INVALID)
            return
        if save:
            try:
                credentials.set_key(key)
            except credentials.KeyStoreError as store_error:
                self._show_status(str(store_error))
                return
            self.key_field.clear()
            self._show_logged_in(key)
        if error is not None:
            self._show_status(str(error) if isinstance(error, web.MvsepError) else mvsep_text.MVSEP_UNREACHABLE)
            return
        premium = settings_text.PREMIUM_ON if account.premium else settings_text.PREMIUM_OFF
        template = settings_text.ACCOUNT_DETAILS if account.name else settings_text.ACCOUNT_DETAILS_NO_NAME
        self._show_status(template.format(name=account.name, credits=f"{account.credits:,}", premium=premium))

    def log_out(self) -> None:
        """Forget the saved API key, as MVSEP's site calls logging out."""
        try:
            credentials.delete_key()
        except credentials.KeyStoreError as error:
            self._show_status(str(error))
            return
        self.task = None
        self._show_logged_in(None)
        self._show_status(settings_text.MVSEP_LOGGED_OUT)
