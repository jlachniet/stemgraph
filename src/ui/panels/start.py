"""The Start panel: new and open buttons, and recent projects."""

from pathlib import Path

from PySide6.QtCore import QDir, QEvent, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QKeySequence, QPainter
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QStyledItemDelegate,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from strings import app_text
from theme import ICON_SIZE, MENU_HEADING, MENU_HOVER, TEXT, load_icon
from ui.panels.about import credits_html
from ui.panels.panels import (
    BUTTON_HEIGHT,
    LOCKUP_GAP,
    PANEL_MARGIN,
    ROW_PADDING,
    Panel,
    PanelButton,
    fit_height,
    lockup_label,
    muted_label,
    small_font,
)

COLUMN_GAP = 24
LEFT_WIDTH = 240
RIGHT_WIDTH = 320


ROW_GAP = 2  # between a recent project's name and its folder


class RecentDelegate(QStyledItemDelegate):
    """Draws a recent project as its name over its folder, highlighted like a menu item. The folder is shortened in
    the middle when it doesn't fit, and then shown in full as a tooltip."""

    PATH_ROLE = Qt.UserRole

    def __init__(self, view: QListWidget) -> None:
        super().__init__(view)
        self.font = QFont(view.font())
        self.small = small_font(view)

    def row_height(self) -> int:
        return 2 * 6 + QFontMetrics(self.font).height() + ROW_GAP + QFontMetrics(self.small).height()

    def sizeHint(self, option, index) -> QSize:
        return QSize(option.rect.width(), self.row_height())

    def _folder(self, index) -> str:
        return QDir.toNativeSeparators(str(Path(index.data(self.PATH_ROLE)).parent))

    def _elided_folder(self, index, width: int) -> str:
        return QFontMetrics(self.small).elidedText(self._folder(index), Qt.ElideMiddle, width - 2 * ROW_PADDING)

    def paint(self, painter: QPainter, option, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        rect = option.rect
        if option.state & (QStyle.State_MouseOver | QStyle.State_HasFocus):
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(MENU_HOVER))
            painter.drawRoundedRect(rect, 4, 4)
        name_metrics, small_metrics = QFontMetrics(self.font), QFontMetrics(self.small)
        x, width = rect.left() + ROW_PADDING, rect.width() - 2 * ROW_PADDING
        y = rect.top() + 6
        painter.setPen(TEXT)
        painter.setFont(self.font)
        name = name_metrics.elidedText(index.data(Qt.DisplayRole), Qt.ElideRight, width)
        painter.drawText(QRect(x, y, width, name_metrics.height()), Qt.AlignLeft | Qt.AlignVCenter, name)
        y += name_metrics.height() + ROW_GAP
        painter.setPen(QColor(MENU_HEADING))
        painter.setFont(self.small)
        folder = self._elided_folder(index, rect.width())
        painter.drawText(QRect(x, y, width, small_metrics.height()), Qt.AlignLeft | Qt.AlignVCenter, folder)
        painter.restore()

    def helpEvent(self, event, view, option, index) -> bool:
        if event.type() == QEvent.ToolTip and index.isValid():
            if self._elided_folder(index, option.rect.width()) != self._folder(index):
                QToolTip.showText(event.globalPos(), self._folder(index), view)
            else:
                QToolTip.hideText()
            return True
        return super().helpEvent(event, view, option, index)


class RecentList(QListWidget):
    opened = Signal(str)  # a project's path

    def __init__(self) -> None:
        super().__init__()
        self.delegate = RecentDelegate(self)
        self.setItemDelegate(self.delegate)
        self.setMouseTracking(True)  # hover highlight
        self.setSelectionMode(QListWidget.NoSelection)  # the delegate highlights the current row itself
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.TabFocus)
        self.itemClicked.connect(lambda item: self.opened.emit(item.data(RecentDelegate.PATH_ROLE)))

    def set_paths(self, paths: list[str]) -> None:
        self.clear()
        for path in paths:
            item = QListWidgetItem(Path(path).stem)
            item.setData(RecentDelegate.PATH_ROLE, path)
            self.addItem(item)

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        if self.currentRow() < 0 and self.count():
            self.setCurrentRow(self.count() - 1 if event.reason() == Qt.BacktabFocusReason else 0)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            item = self.currentItem()
            if item:
                self.opened.emit(item.data(RecentDelegate.PATH_ROLE))
        else:
            super().keyPressEvent(event)


class StartPanel(Panel):
    """New, Open… and the recent projects, with the logo, version and credits. Shown when stemgraph starts.

    `window` is the MainWindow: it provides new(), open(), open_recent(path), recent_files() and recent_changed,
    and closes the panel when a project is opened or started.
    """

    def __init__(self, window, max_recent: int) -> None:
        super().__init__(window)
        self.new_button = self._button("file-plus", app_text.START_NEW, "Ctrl+N", window.new)
        self.open_button = self._button("file", app_text.START_OPEN, "Ctrl+O", window.open)
        self.credits = muted_label(credits_html(), rich=True)

        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(0)
        left.addWidget(lockup_label(window.devicePixelRatioF()))
        left.addSpacing(LOCKUP_GAP)
        version = muted_label(app_text.VERSION_LABEL.format(version=app_text.VERSION))
        left.addWidget(version)
        left.addSpacing(14)
        left.addWidget(self.new_button)
        left.addSpacing(2)
        left.addWidget(self.open_button)
        left.addStretch()
        left.addSpacing(24)
        fit_height(self.credits, LEFT_WIDTH)
        left.addWidget(self.credits)

        self.recent = RecentList()
        self.recent.opened.connect(window.open_recent)
        self.recent.setFixedHeight(max_recent * self.recent.delegate.row_height())
        self.no_recent = muted_label(app_text.NO_RECENT)
        self.no_recent.setContentsMargins(ROW_PADDING, 0, 0, 0)
        heading = QLabel(app_text.START_RECENT_HEADING)
        heading.setObjectName("heading")
        heading.setFont(small_font(heading))
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(6)
        right.addWidget(heading)
        right.addWidget(self.recent)
        right.addWidget(self.no_recent)
        right.addStretch()

        layout = QHBoxLayout(self)
        layout.setContentsMargins(PANEL_MARGIN, PANEL_MARGIN, PANEL_MARGIN, PANEL_MARGIN)
        layout.setSpacing(COLUMN_GAP)
        for column, width in [(left, LEFT_WIDTH), (right, RIGHT_WIDTH)]:
            holder = QWidget()
            holder.setFixedWidth(width)
            holder.setLayout(column)
            layout.addWidget(holder)

        window.recent_changed.connect(self._show_recent)
        self._show_recent()

    def _button(self, icon: str, text: str, keys: str, slot) -> PanelButton:
        """A full-width button: icon, text, and its shortcut on the right."""
        button = PanelButton()
        button.setObjectName("row")
        button.setFixedHeight(BUTTON_HEIGHT)
        button.setFocusPolicy(Qt.TabFocus)
        button.setAccessibleName(text)
        button.clicked.connect(slot)
        layout = QHBoxLayout(button)
        layout.setContentsMargins(ROW_PADDING - 2, 0, ROW_PADDING, 0)  # the icon's 15px box has a little margin
        layout.setSpacing(8)
        icon_label = QLabel()
        icon_label.setPixmap(load_icon(icon, ICON_SIZE).pixmap(ICON_SIZE, ICON_SIZE))
        shortcut = muted_label(QKeySequence(keys).toString(QKeySequence.NativeText))
        for label in (icon_label, QLabel(text), shortcut):
            label.setAttribute(Qt.WA_TransparentForMouseEvents)
            layout.addWidget(label)
        layout.insertStretch(2)
        return button

    def _show_recent(self) -> None:
        had_focus = self.recent.hasFocus()
        paths = self.window_.recent_files()
        self.recent.set_paths(paths)
        self.recent.setVisible(bool(paths))
        self.no_recent.setVisible(not paths)
        if had_focus and not paths:
            self.setFocus(Qt.OtherFocusReason)

    def tab_order(self) -> list[QWidget]:
        return [self.new_button, self.open_button, self.recent, self.credits]

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Up, Qt.Key_Down) and self.recent.isVisible() and not self.recent.hasFocus():
            reason = Qt.BacktabFocusReason if event.key() == Qt.Key_Up else Qt.TabFocusReason
            self.recent.setFocus(reason)
        else:
            super().keyPressEvent(event)
