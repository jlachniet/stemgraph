"""The start window shown at launch (New, Open…, recent projects), the About window, the Project Settings window and
the Settings window (new projects' settings and the MVSEP API key).

All four are panels floating over the middle of the main window, not separate windows: Esc or a click anywhere else in
the main window closes them, and Tab cycles through their own controls only.
"""

import html
import os
import re
from pathlib import Path

from PySide6.QtCore import QByteArray, QDir, QEvent, QObject, QRect, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontMetrics, QKeySequence, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QDialogButtonBox,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QStyle,
    QStyledItemDelegate,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

import credentials
import mvsep
import strings
from editor import (
    FIELD_BACKGROUND,
    FIELD_BORDER,
    FIELD_BORDER_ACTIVE,
    FIELD_STYLE,
    GRID,
    ICON_SIZE,
    MENU_BACKGROUND,
    MENU_HEADING,
    MENU_HOVER,
    MENU_SEPARATOR,
    PORT,
    TEXT,
    cache_limit,
    choice_field,
    load_icon,
    new_project_setting,
    set_cache_limit,
    set_new_project_setting,
)
from graph import SETTINGS
from remote import gigabytes
from separations import DEFAULT_LIMIT, GB, LIMITS
from tasks import Task

LOCKUP = Path(__file__).parent.parent / "assets" / "lockup.svg"
GITHUB_URL = "https://github.com/jlachniet/stemgraph"
LICENSE_URL = GITHUB_URL + "/blob/main/LICENSE"
# Links in strings.THIRD_PARTY, by field name, in the order they're shown
THIRD_PARTY_URLS = {
    "keyring": "https://github.com/jaraco/keyring",
    "jaraco": "https://github.com/jaraco",
    "more_itertools": "https://github.com/more-itertools/more-itertools",
    "pywin32_ctypes": "https://github.com/enthought/pywin32-ctypes",
    "numpy": "https://numpy.org/",
    "soundfile": "https://github.com/bastibe/python-soundfile",
    "libsndfile": "https://libsndfile.github.io/libsndfile/",
    "flac": "https://xiph.org/flac/",
    "lame": "https://lame.sourceforge.io/",
    "mpg123": "https://mpg123.org/",
    "vorbis": "https://xiph.org/vorbis/",
    "opus": "https://opus-codec.org/",
    "soxr": "https://github.com/dofuuz/python-soxr",
    "libsoxr": "https://sourceforge.net/projects/soxr/",
    "pffft": "https://bitbucket.org/jpommier/pffft",
    "qt": "https://doc.qt.io/qtforpython-6/",
    "radix_icons": "https://github.com/radix-ui/icons",
    "radix_colors": "https://www.radix-ui.com/colors",
    "breiman_cutler": "https://doi.org/10.1007/BF01581266",
    "donohue_hannemann_dietz": "https://doi.org/10.1016/j.sigpro.2007.01.013",
    "fischler_bolles": "https://doi.org/10.1145/358669.358692",
    "jin_wong_luo": "https://doi.org/10.1109/78.376843",
    "knapp_carter": "https://doi.org/10.1109/TASSP.1976.1162830",
    "paulus_torcoli": "https://arxiv.org/abs/2206.02125",
    "schmalenstroeer": "https://doi.org/10.1109/MMSP.2017.8122278",
    "wang_doclo": "https://doi.org/10.1109/TASLP.2016.2517326",
}

PANEL_MARGIN = 24
PANEL_RADIUS = 8
COLUMN_GAP = 24
LEFT_WIDTH = 240
RIGHT_WIDTH = 320
ABOUT_WIDTH = 400
ABOUT_MAX_HEIGHT = ABOUT_WIDTH  # never taller than wide, however tall the window; the credits scroll instead
SETTINGS_WIDTH = 400
SETTINGS_CAPTION_GAP = 16  # between a project setting's caption and its dropdown, roomier than a node field's
SETTINGS_INDENT = 16  # of a Settings section's items, under its heading
LOCKUP_WIDTH = 200
LOCKUP_GAP = 14  # between the lockup and the version
BUTTON_HEIGHT = 32
ROW_PADDING = 12  # left/right inset of button and recent-row contents, like menu items
ROW_GAP = 2  # between a recent project's name and its folder
SMALL = 0.9  # size of secondary text (version, folders, credits), relative to the normal font
SCROLL_BAR_WIDTH = 8
SCROLL_BAR_GAP = 8  # between scrolling text and its scroll bar, which sits in the panel's right margin
MIN_SCROLL_HEIGHT = 64  # the About credits never shrink below this, however short the window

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


def _small_font(widget: QWidget) -> QFont:
    font = QFont(widget.font())
    font.setPointSizeF(font.pointSizeF() * SMALL)
    return font


def _link(url: str) -> str:
    return f'<a href="{html.escape(url)}" style="color: {PORT.name()}; text-decoration: none;">'


def credits_html() -> str:
    license = _link(LICENSE_URL) + html.escape(strings.LICENSE_NAME) + "</a>"
    return html.escape(strings.CREDITS, quote=False).format(license=license, github=_link(GITHUB_URL), end="</a>")


def third_party_html(text: str) -> str:
    links = {key: _link(url) for key, url in THIRD_PARTY_URLS.items()}
    return html.escape(text, quote=False).format(end="</a>", **links)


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
    label.setFont(_small_font(label))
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


# --- Start window ---


class RecentDelegate(QStyledItemDelegate):
    """Draws a recent project as its name over its folder, highlighted like a menu item. The folder is shortened in
    the middle when it doesn't fit, and then shown in full as a tooltip."""

    PATH_ROLE = Qt.UserRole

    def __init__(self, view: QListWidget) -> None:
        super().__init__(view)
        self.font = QFont(view.font())
        self.small = _small_font(view)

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
        self.new_button = self._button("file-plus", strings.START_NEW, "Ctrl+N", window.new)
        self.open_button = self._button("file", strings.START_OPEN, "Ctrl+O", window.open)
        self.credits = muted_label(credits_html(), rich=True)

        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(0)
        left.addWidget(lockup_label(window.devicePixelRatioF()))
        left.addSpacing(LOCKUP_GAP)
        version = muted_label(strings.VERSION_LABEL.format(version=strings.VERSION))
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
        self.no_recent = muted_label(strings.NO_RECENT)
        self.no_recent.setContentsMargins(ROW_PADDING, 0, 0, 0)
        heading = QLabel(strings.START_RECENT_HEADING)
        heading.setObjectName("heading")
        heading.setFont(_small_font(heading))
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


# --- About ---


class AboutPanel(Panel):
    """The logo, version, credits and third-party credits, with an OK button.

    The panel is at most ABOUT_MAX_HEIGHT tall, and shorter in a short window; the credits scroll when they don't
    fit, while the logo, version and OK button stay put. The scroll bar sits in the panel's right margin, so the text
    keeps its width either way.
    """

    def __init__(self, window) -> None:
        super().__init__(window)
        width = ABOUT_WIDTH - 2 * PANEL_MARGIN
        bar_room = SCROLL_BAR_GAP + SCROLL_BAR_WIDTH
        layout = QVBoxLayout(self)
        layout.setContentsMargins(PANEL_MARGIN, PANEL_MARGIN, PANEL_MARGIN - bar_room, PANEL_MARGIN)
        layout.setSpacing(0)
        layout.addWidget(lockup_label(window.devicePixelRatioF()))
        layout.addSpacing(LOCKUP_GAP)
        layout.addWidget(muted_label(strings.VERSION_LABEL.format(version=strings.VERSION)))
        layout.addSpacing(16)

        content = QWidget()
        column = QVBoxLayout(content)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.links = [muted_label(credits_html(), rich=True)]
        fit_height(self.links[0], width)
        column.addWidget(self.links[0])
        column.addSpacing(16)
        column.addWidget(QLabel(strings.ABOUT_THIRD_PARTY_HEADING))
        for text in strings.THIRD_PARTY:
            column.addSpacing(6)
            label = muted_label(third_party_html(text), rich=True)
            fit_height(label, width)
            self.links.append(label)
            column.addWidget(label)
        self.content_height = content.sizeHint().height()
        self.scroll = QScrollArea()
        self.scroll.setWidget(content)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFocusPolicy(Qt.NoFocus)  # the links inside are the Tab stops
        self.scroll.setFixedSize(width + bar_room, self.content_height)
        layout.addWidget(self.scroll)

        layout.addSpacing(24)
        self.ok = PanelButton(strings.ABOUT_OK)
        self.ok.setObjectName("ok")
        self.ok.setFocusPolicy(Qt.TabFocus)
        self.ok.clicked.connect(self.dismiss)
        ok_row = QHBoxLayout()
        ok_row.setContentsMargins(0, 0, bar_room, 0)
        ok_row.addStretch()
        ok_row.addWidget(self.ok)
        layout.addLayout(ok_row)
        self.setFixedWidth(ABOUT_WIDTH)
        self.frame_height = self.sizeHint().height() - self.content_height  # everything but the credits

    def place(self) -> None:
        """Fit the window, leaving a margin above and below, up to ABOUT_MAX_HEIGHT, then center."""
        tallest = min(self.window_.centralWidget().height() - 2 * PANEL_MARGIN, ABOUT_MAX_HEIGHT)
        room = tallest - self.frame_height
        self.scroll.setFixedHeight(max(MIN_SCROLL_HEIGHT, min(self.content_height, room)))
        self.setFixedSize(ABOUT_WIDTH, self.frame_height + self.scroll.height())
        super().place()

    def tab_order(self) -> list[QWidget]:
        return [*self.links, self.ok]

    def focusNextPrevChild(self, next: bool) -> bool:
        result = super().focusNextPrevChild(next)
        if QApplication.focusWidget() in self.links:
            self.scroll.ensureWidgetVisible(QApplication.focusWidget(), 0, 0)
        return result

    def open(self) -> None:
        super().open()
        self.ok.setFocus(Qt.OtherFocusReason)


# --- Project settings ---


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
    captions = {"rate": strings.RATE_CAPTION, "resampling": strings.RESAMPLING_CAPTION}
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
        layout.addWidget(QLabel(strings.PROJECT_SETTINGS_HEADING))
        layout.addSpacing(16)

        grid = settings_grid()
        self.fields, _ = add_settings(grid, 0, self.scene.graph.setting, self.scene.set_setting)
        layout.addLayout(grid)

        layout.addSpacing(24)
        self.close_button = PanelButton(strings.PROJECT_SETTINGS_CLOSE)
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


# --- Settings ---


def cache_limit_choices() -> tuple:
    """The size limits of saved MVSEP results, as choice_field takes them: the default stored as ""."""
    def label(limit: int) -> str:
        return strings.CACHE_LIMIT_CHOICE.format(size=limit // GB) if limit else strings.CACHE_NO_LIMIT
    return tuple(("" if limit == DEFAULT_LIMIT else str(limit), label(limit), "") for limit in LIMITS)


class SettingsPanel(Panel):
    """Settings that aren't the open project's, in sections, each a heading with its items indented below: the
    project-wide settings new projects start with (kept in the settings file, see editor.new_project_setting), the
    saved MVSEP results (see separations.py), and MVSEP's, the API key, kept in the system's password store (see
    credentials.py). Saving a key checks it with MVSEP first, and shows the account's balance. A new project's
    settings and the size limit apply as soon as they're chosen; the key has its own Save, so its section is last,
    next to the buttons."""

    def __init__(self, window) -> None:
        super().__init__(window)
        width = SETTINGS_WIDTH - 2 * PANEL_MARGIN
        layout = QVBoxLayout(self)
        layout.setContentsMargins(PANEL_MARGIN, PANEL_MARGIN, PANEL_MARGIN, PANEL_MARGIN)
        layout.setSpacing(0)
        layout.addWidget(QLabel(strings.SETTINGS_HEADING))
        layout.addSpacing(16)

        # One grid for every section, so that all their fields line up: a heading spans it, and its items are
        # indented below it.
        self.grid = settings_grid()
        self.row = 0
        self._add_full_width(QLabel(strings.NEW_PROJECT_SETTINGS_HEADING), indent=0)
        self._add_gap(8)
        self.fields, self.row = add_settings(
            self.grid, self.row, new_project_setting, set_new_project_setting, SETTINGS_INDENT)
        self._add_gap(24)

        self.store = window.store
        self._add_full_width(QLabel(strings.CACHE_SETTINGS_HEADING), indent=0)
        self._add_gap(8)
        limit = cache_limit()
        self.limit_field = choice_field("cache_limit", cache_limit_choices(),
                                        "" if limit == DEFAULT_LIMIT else str(limit), mark_default=True)
        self.limit_field.setStyleSheet(FIELD_STYLE)
        self.limit_field.setFixedHeight(GRID)
        self.limit_field.setFocusPolicy(Qt.StrongFocus)
        self.limit_field.currentIndexChanged.connect(self._limit_chosen)
        limit_caption = QLabel(strings.CACHE_LIMIT_CAPTION)
        limit_caption.setContentsMargins(SETTINGS_INDENT, 0, 0, 0)
        self.grid.addWidget(limit_caption, self.row, 0)
        self.grid.addWidget(self.limit_field, self.row, 1)
        self.row += 1
        self._add_gap(8)
        cache_help = muted_label(strings.CACHE_HELP)
        cache_help.setWordWrap(True)
        self._add_full_width(cache_help)
        fit_height(cache_help, width - SETTINGS_INDENT)
        self._add_gap(8)
        self.usage = muted_label(strings.CACHE_USAGE_COUNTING)
        self.usage.setWordWrap(True)
        self.usage.setFixedWidth(width - SETTINGS_INDENT)
        self._add_full_width(self.usage)
        self._add_gap(8)
        cache_buttons = QHBoxLayout()
        cache_buttons.setContentsMargins(SETTINGS_INDENT, 0, 0, 0)
        self.open_folder_button = self._button(strings.CACHE_OPEN_FOLDER, self.open_cache_folder)
        self.clear_button = self._button(strings.CACHE_CLEAR, self.clear_cache)
        self.clear_button.setEnabled(False)  # until the results are counted
        cache_buttons.addWidget(self.open_folder_button)
        cache_buttons.addWidget(self.clear_button)
        cache_buttons.addStretch()
        self.grid.addLayout(cache_buttons, self.row, 0, 1, 2)
        self.row += 1
        self._add_gap(24)

        self._add_full_width(QLabel(strings.MVSEP_SETTINGS_HEADING), indent=0)
        self._add_gap(8)
        self.key_field = QLineEdit()
        self.key_field.setEchoMode(QLineEdit.Password)
        self.key_field.setStyleSheet(FIELD_STYLE)
        self.key_field.setFixedHeight(GRID)
        self.key_field.textChanged.connect(self._update_buttons)
        self.key_field.returnPressed.connect(self.save_key)
        key_caption = QLabel(strings.API_KEY_CAPTION)
        key_caption.setContentsMargins(SETTINGS_INDENT, 0, 0, 0)
        self.grid.addWidget(key_caption, self.row, 0)
        self.grid.addWidget(self.key_field, self.row, 1)
        self.row += 1
        self._add_gap(8)
        help_text = html.escape(strings.API_KEY_HELP, quote=False).format(link=_link(mvsep.KEY_URL), end="</a>")
        self.help = muted_label(help_text, rich=True)
        self._add_full_width(self.help)
        fit_height(self.help, width)
        self._add_gap(8)
        self.status = muted_label("")
        self.status.setWordWrap(True)
        self.status.setFixedWidth(width)
        self._add_full_width(self.status)
        layout.addLayout(self.grid)

        layout.addSpacing(24)
        buttons = QHBoxLayout()
        self.remove_button = self._button(strings.API_KEY_REMOVE, self.remove_key)
        self.save_button = self._button(strings.API_KEY_SAVE, self.save_key)
        self.close_button = self._button(strings.SETTINGS_CLOSE, self.dismiss)
        buttons.addWidget(self.remove_button)
        buttons.addStretch()
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)
        self.setFixedWidth(SETTINGS_WIDTH)

        self.task: Task | None = None
        try:
            key = credentials.get_key()
        except credentials.KeyStoreError as error:
            key = None
            self._show_status(str(error))
        self._show_saved(key)
        if key:
            self._check(key, save=False)
        self.counted = None  # what the store held when last counted
        self._count()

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
            self.key_field.setPlaceholderText(strings.API_KEY_SAVED_PLACEHOLDER.format(hint=hint) if hint
                                              else strings.API_KEY_SAVED_PLACEHOLDER_SHORT)
        else:
            self.key_field.setPlaceholderText(strings.API_KEY_PLACEHOLDER)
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
        self._show_status(strings.API_KEY_CHECKING)
        self.task = Task(lambda: mvsep.account(key))
        self.task.finished.connect(lambda account, error: self._checked(key, save, account, error))
        self.task.start()
        self._update_buttons()

    def _checked(self, key: str, save: bool, account, error) -> None:
        self.task = None
        if isinstance(error, mvsep.AuthError):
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
            reason = error if isinstance(error, mvsep.MvsepError) else strings.MVSEP_BAD_REPLY
            self._show_status(strings.API_KEY_SAVED_UNCHECKED.format(reason=reason))
        else:
            premium = strings.PREMIUM_ON if account.premium else strings.PREMIUM_OFF
            template = strings.API_KEY_ACCOUNT if account.name else strings.API_KEY_ACCOUNT_NO_NAME
            self._show_status(template.format(name=account.name, credits=account.credits, premium=premium))
        self._update_buttons()

    def remove_key(self) -> None:
        try:
            credentials.delete_key()
        except credentials.KeyStoreError as error:
            self._show_status(str(error))
            return
        self._show_saved(None)
        self._show_status(strings.API_KEY_REMOVED)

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
            text = strings.CACHE_USAGE_NONE
        else:
            template = strings.CACHE_USAGE_ONE if usage.count == 1 else strings.CACHE_USAGE
            text = template.format(count=usage.count, size=gigabytes(usage.size))
            if usage.credits:
                text += strings.CACHE_USAGE_CREDITS.format(credits=usage.credits)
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
            template = strings.CACHE_LIMIT_CONFIRM_ONE if would.count == 1 else strings.CACHE_LIMIT_CONFIRM
            text = template.format(count=would.count, size=gigabytes(would.size))
            if not _ask_to_move_to_trash(self.window_, text, strings.CACHE_LIMIT_BUTTON):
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
            _show_error(self.window_, strings.CACHE_EVICT_FAILED.format(count=evicted.failed))
        if evicted.count or evicted.failed:
            self._count()

    def open_cache_folder(self) -> None:
        os.makedirs(self.store.folder, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.store.folder))

    def clear_cache(self) -> None:
        usage = self.counted
        if not usage or not usage.count:
            return
        text = strings.CACHE_CLEAR_CONFIRM.format(count=usage.count, size=gigabytes(usage.size))
        if usage.credits:
            text += strings.CACHE_CLEAR_CONFIRM_CREDITS.format(credits=usage.credits)
        if _ask_to_move_to_trash(self.window_, text, strings.CACHE_CLEAR_BUTTON):
            self._evicted(self.store.clear())
            self._count()

    def tab_order(self) -> list[QWidget]:
        return [*self.fields.values(), self.limit_field, self.open_folder_button, self.clear_button, self.key_field,
                self.help, self.remove_button, self.save_button, self.close_button]

    def open(self) -> None:
        super().open()
        next(iter(self.fields.values())).setFocus(Qt.OtherFocusReason)


def _ask_to_move_to_trash(parent, text: str, button: str) -> bool:
    """Ask before moving saved MVSEP results to the Recycle Bin. True means go ahead."""
    from window import message  # (window imports this module)
    labels = {QDialogButtonBox.Yes: button}
    choice = message(parent, text, QDialogButtonBox.Yes | QDialogButtonBox.Cancel, QDialogButtonBox.Cancel, labels)
    return choice == QDialogButtonBox.Yes


def _show_error(parent, text: str) -> None:
    from window import show_error  # (window imports this module)
    show_error(parent, text)
