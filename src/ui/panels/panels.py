"""What the Start, About, Project Settings and Settings panels share.

All four are panels floating over the middle of the main window, not separate windows: Esc or a click anywhere else in
the main window closes them, and Tab cycles through their own controls only.
"""

import html
import re
from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, QObject, QRect, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QFrame, QGraphicsDropShadowEffect, QLabel, QPushButton, QWidget

from theme import (
    DISABLED_TEXT,
    FIELD_BACKGROUND,
    FIELD_BORDER,
    FIELD_BORDER_ACTIVE,
    MENU_BACKGROUND,
    MENU_HEADING,
    MENU_HOVER,
    MENU_SEPARATOR,
    PORT,
    TEXT,
)

LOCKUP = Path(__file__).parents[3] / "assets" / "lockup.svg"

PANEL_MARGIN = 24
PANEL_RADIUS = 8
LOCKUP_WIDTH = 200
LOCKUP_GAP = 14  # between the lockup and the version
BUTTON_HEIGHT = 32
ROW_PADDING = 12  # left/right inset of button and recent-row contents, like menu items
SMALL = 0.9  # size of secondary text (version, folders, credits), relative to the normal font
SCROLL_BAR_WIDTH = 8

STYLE = f"""
QFrame#panel {{ background: {MENU_BACKGROUND}; border-radius: {PANEL_RADIUS}px; }}
QLabel {{ color: {TEXT.name()}; background: transparent; }}
QLabel#muted {{ color: {MENU_HEADING}; }}
QLabel#heading {{ color: {MENU_HEADING}; padding: 0 {ROW_PADDING}px; }}
QPushButton#row {{
    background: transparent; border: 1px solid transparent; border-radius: 4px; padding: 0; outline: none;
}}
QPushButton#row:hover {{ background: {MENU_HOVER}; }}
QPushButton#row:focus {{ border-color: {FIELD_BORDER_ACTIVE}; }}
QPushButton#ok {{
    background: {FIELD_BACKGROUND}; color: {TEXT.name()};
    border: 1px solid {FIELD_BORDER}; border-radius: 4px; padding: 4px 20px; outline: none;
}}
QPushButton#ok:hover, QPushButton#ok:focus {{ border-color: {FIELD_BORDER_ACTIVE}; }}
QPushButton#ok:disabled {{ color: {DISABLED_TEXT}; }}
QListWidget {{ background: transparent; border: none; outline: none; }}
QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: {SCROLL_BAR_WIDTH}px; margin: 0; }}
QScrollBar::handle:vertical {{
    background: {MENU_SEPARATOR}; border-radius: {SCROLL_BAR_WIDTH // 2}px; min-height: 24px;
}}
QScrollBar::handle:vertical:hover, QScrollBar::handle:vertical:pressed {{ background: {FIELD_BORDER_ACTIVE}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; border: none; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
"""


def small_font(widget: QWidget) -> QFont:
    font = QFont(widget.font())
    font.setPointSizeF(font.pointSizeF() * SMALL)
    return font


def link(url: str) -> str:
    return f'<a href="{html.escape(url)}" style="color: {PORT.name()}; text-decoration: none;">'


def lockup_label(dpr: float) -> QLabel:
    """The logo and name, without the background and margins the SVG file has for social previews."""
    svg = LOCKUP.read_text()
    svg = re.sub(r'<path fill="#191919" d="M-48-48[^"]*"/>', "", svg)  # the background
    svg = svg.replace('viewBox="-48 -48 613.404 192"', 'viewBox="0 0 517.404 96"')  # the margins
    renderer = QSvgRenderer(QByteArray(svg.encode()))
    size = renderer.defaultSize().scaled(round(LOCKUP_WIDTH * dpr), 10_000, Qt.KeepAspectRatio)
    pixmap = QPixmap(size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    renderer.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(dpr)
    label = QLabel()
    label.setPixmap(pixmap)
    return label


def fit_height(label: QLabel, width: int) -> None:
    """Fix a wrapping label's height to what its text needs at `width`; layouts otherwise leave extra space."""
    label.setFixedSize(width, label.heightForWidth(width))


class LinkLabel(QLabel):
    """Wrapping rich text whose links open in the browser, and which Tab moves through link by link."""

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.setTextFormat(Qt.RichText)
        self.setWordWrap(True)
        self.setTextInteractionFlags(Qt.LinksAccessibleByMouse | Qt.LinksAccessibleByKeyboard)
        self.setFocusPolicy(Qt.TabFocus)
        self.linkActivated.connect(lambda url: QDesktopServices.openUrl(QUrl(url)))

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        # Qt only picks a link on the next Tab; pick the first (or, going backwards, the last) right away, so
        # one Tab reaches it and Enter opens it.
        if event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason):
            super().focusNextPrevChild(event.reason() == Qt.TabFocusReason)


def muted_label(text: str, rich: bool = False) -> QLabel:
    label = LinkLabel(text) if rich else QLabel(text)
    label.setObjectName("muted")
    label.setFont(small_font(label))
    if not rich:
        label.setTextFormat(Qt.PlainText)
    return label


class PanelButton(QPushButton):
    """A button that Enter also clicks, and that leaves Up/Down to the panel."""

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.click()
        elif event.key() in (Qt.Key_Up, Qt.Key_Down):
            event.ignore()
        else:
            super().keyPressEvent(event)


class Panel(QFrame):
    """A panel floating over the middle of the main window. Closed by Esc or a click elsewhere in the window."""

    closed = Signal()

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self.window_ = window
        self.setObjectName("panel")
        self.setStyleSheet(STYLE)
        self.setFocusPolicy(Qt.ClickFocus)  # holds focus when nothing in it is chosen, but isn't a Tab stop
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(32)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(0, 0, 0, 160))
        self.setGraphicsEffect(shadow)
        self._watcher = _Watcher(self)
        window.installEventFilter(self._watcher)
        QApplication.instance().installEventFilter(self._watcher)

    def tab_order(self) -> list[QWidget]:
        """The controls Tab moves through, in order."""
        raise NotImplementedError

    def open(self) -> None:
        self.adjustSize()  # respects the height that wrapped text needs at the panel's width
        self.setFixedSize(self.size())
        self.place()
        self.show()
        self.raise_()
        self.setFocus(Qt.OtherFocusReason)

    def place(self) -> None:
        """Center over the main window's canvas."""
        area = self.window_.centralWidget().geometry()
        rect = QRect(0, 0, self.width(), self.height())
        rect.moveCenter(area.center())
        self.move(rect.topLeft())

    def dismiss(self) -> None:
        if not self.isVisible():
            return
        app = QApplication.instance()
        app.removeEventFilter(self._watcher)
        self.window_.removeEventFilter(self._watcher)
        had_focus = self.isAncestorOf(app.focusWidget()) or app.focusWidget() is self
        self.hide()
        self.deleteLater()
        if had_focus:
            self.window_.centralWidget().setFocus(Qt.OtherFocusReason)
        self.closed.emit()

    def focusNextPrevChild(self, next: bool) -> bool:
        chain = [w for w in self.tab_order() if w.isVisible() and w.isEnabled()]
        if not chain:
            return True
        current = QApplication.focusWidget()
        if current in chain:
            i = chain.index(current) + (1 if next else -1)
        else:
            i = 0 if next else -1
        chain[i % len(chain)].setFocus(Qt.TabFocusReason if next else Qt.BacktabFocusReason)
        return True

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self.dismiss()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        event.accept()  # a click on the panel's background mustn't reach the window and count as outside it


class _Watcher(QObject):
    """Closes a panel on a click elsewhere in its window, and keeps it centered as the window resizes."""

    def __init__(self, panel: Panel) -> None:
        super().__init__(panel)
        self.panel = panel

    def eventFilter(self, obj, event) -> bool:
        if obj is self.panel.window_ and event.type() == QEvent.Resize:
            self.panel.place()
        elif (
            event.type() == QEvent.MouseButtonPress
            and isinstance(obj, QWidget)
            and obj.window() is self.panel.window_
            and obj is not self.panel
            and not self.panel.isAncestorOf(obj)
        ):
            self.panel.dismiss()  # and let the click through
        return False
