"""For SettingsPanel: the saved MVSEP results, their size limit, and moving them to the Recycle Bin."""

import os

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QHBoxLayout, QLabel

from canvas.node.fields import choice_field
from document.graph import GRID
from preferences import cache_limit, set_cache_limit
from separation.remote.jobs import gigabytes
from separation.store.eviction import GB
from separation.store.store import DEFAULT_LIMIT, LIMITS
from strings import settings_text
from tasks import Task
from theme import FIELD_STYLE
from ui import dialogs
from ui.panels.panels import fit_height, muted_label
from ui.panels.project_settings import CONTENT_WIDTH, SETTINGS_INDENT


def cache_limit_choices() -> tuple:
    """The size limits of saved MVSEP results, as choice_field takes them: the default stored as ""."""
    def label(limit: int) -> str:
        return settings_text.CACHE_LIMIT_CHOICE.format(size=limit // GB) if limit else settings_text.CACHE_NO_LIMIT
    return tuple(("" if limit == DEFAULT_LIMIT else str(limit), label(limit), "") for limit in LIMITS)


class CacheSettings:
    """For SettingsPanel: the saved MVSEP results, their size limit, and moving them to the Recycle Bin."""

    def _add_cache_section(self) -> None:
        """The saved MVSEP results: their size limit, what they take, and buttons to open or clear them."""
        self._add_full_width(QLabel(settings_text.CACHE_SETTINGS_HEADING), indent=0)
        self._add_gap(8)
        limit = cache_limit()
        self.limit_field = choice_field("cache_limit", cache_limit_choices(),
                                        "" if limit == DEFAULT_LIMIT else str(limit), mark_default=True)
        self.limit_field.setStyleSheet(FIELD_STYLE)
        self.limit_field.setFixedHeight(GRID)
        self.limit_field.setFocusPolicy(Qt.StrongFocus)
        self.limit_field.currentIndexChanged.connect(self._limit_chosen)
        limit_caption = QLabel(settings_text.CACHE_LIMIT_CAPTION)
        limit_caption.setContentsMargins(SETTINGS_INDENT, 0, 0, 0)
        self.grid.addWidget(limit_caption, self.row, 0)
        self.grid.addWidget(self.limit_field, self.row, 1)
        self.row += 1
        self._add_gap(8)
        cache_help = muted_label(settings_text.CACHE_HELP)
        cache_help.setWordWrap(True)
        self._add_full_width(cache_help)
        fit_height(cache_help, CONTENT_WIDTH - SETTINGS_INDENT)
        self._add_gap(8)
        self.usage = muted_label(settings_text.CACHE_USAGE_COUNTING)
        self.usage.setWordWrap(True)
        self.usage.setFixedWidth(CONTENT_WIDTH - SETTINGS_INDENT)
        self._add_full_width(self.usage)
        self._add_gap(8)
        cache_buttons = QHBoxLayout()
        cache_buttons.setContentsMargins(SETTINGS_INDENT, 0, 0, 0)
        self.open_folder_button = self._button(settings_text.CACHE_OPEN_FOLDER, self.open_cache_folder)
        self.clear_button = self._button(settings_text.CACHE_CLEAR, self.clear_cache)
        self.clear_button.setEnabled(False)  # until the results are counted
        cache_buttons.addWidget(self.open_folder_button)
        cache_buttons.addWidget(self.clear_button)
        cache_buttons.addStretch()
        self.grid.addLayout(cache_buttons, self.row, 0, 1, 2)
        self.row += 1

    # Saved MVSEP results.

    def _count(self) -> None:
        """Count what the store holds, in the background, and show it."""
        self.clear_button.setEnabled(False)
        task = Task(self.store.usage)
        task.finished.connect(self._counted)
        task.start()

    def _counted(self, usage, error) -> None:
        if error is not None:
            return
        self.counted = usage
        if not usage.count:
            text = settings_text.CACHE_USAGE_NONE
        else:
            template = settings_text.CACHE_USAGE_ONE if usage.count == 1 else settings_text.CACHE_USAGE
            text = template.format(count=usage.count, size=gigabytes(usage.size))
            if usage.credits:
                text += settings_text.CACHE_USAGE_CREDITS.format(credits=usage.credits)
        self._show_usage(text)
        self.clear_button.setEnabled(usage.count > 0)

    def _show_usage(self, text: str) -> None:
        self.usage.setText(text)
        self.usage.setFixedHeight(self.usage.heightForWidth(self.usage.width()))
        if self.isVisible():
            self.setFixedSize(self.width(), self.sizeHint().height())
            self.place()

    def _limit_chosen(self, index: int) -> None:
        """Apply a new size limit, after asking, if it moves saved results to the Recycle Bin."""
        value = self.limit_field.itemData(index)
        limit = int(value) if value else DEFAULT_LIMIT
        would = self.store.would_evict(limit)
        if would.count:
            template = settings_text.CACHE_LIMIT_CONFIRM_ONE if would.count == 1 else settings_text.CACHE_LIMIT_CONFIRM
            text = template.format(count=would.count, size=gigabytes(would.size))
            if not dialogs.ask_to_move_to_trash(self.window_, text, settings_text.CACHE_LIMIT_BUTTON):
                previous = self.store.limit
                self.limit_field.blockSignals(True)
                self.limit_field.setCurrentIndex(
                    max(self.limit_field.findData("" if previous == DEFAULT_LIMIT else str(previous)), 0))
                self.limit_field.blockSignals(False)
                return
        set_cache_limit(limit)
        self.store.limit = limit
        self._evicted(self.store.enforce())

    def _evicted(self, evicted) -> None:
        if evicted.failed:
            dialogs.show_error(self.window_, settings_text.CACHE_EVICT_FAILED.format(count=evicted.failed))
        if evicted.count or evicted.failed:
            self._count()

    def open_cache_folder(self) -> None:
        os.makedirs(self.store.folder, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.store.folder))

    def clear_cache(self) -> None:
        usage = self.counted
        if not usage or not usage.count:
            return
        text = settings_text.CACHE_CLEAR_CONFIRM.format(count=usage.count, size=gigabytes(usage.size))
        if usage.credits:
            text += settings_text.CACHE_CLEAR_CONFIRM_CREDITS.format(credits=usage.credits)
        if dialogs.ask_to_move_to_trash(self.window_, text, settings_text.CACHE_CLEAR_BUTTON):
            self._evicted(self.store.clear())
            self._count()
