"""Qt view of the node graph: canvas, nodes, ports and wires."""

import json
import math
import os
import re
import uuid
from pathlib import Path

from PySide6.QtCore import (
    QByteArray,
    QEasingCurve,
    QEvent,
    QLineF,
    QMimeData,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSettings,
    QSize,
    Qt,
    QTimer,
    QUrl,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QDesktopServices,
    QFontMetricsF,
    QIcon,
    QImage,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
    QPixmap,
    QTransform,
    QValidator,
    QWheelEvent,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsProxyWidget,
    QGraphicsScene,
    QGraphicsSceneWheelEvent,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSlider,
    QSpinBox,
    QStyle,
    QStyleOptionComboBox,
    QStylePainter,
    QToolTip,
    QWidget,
)

import build
import mvsep
import strings
from catalog import catalog
from graph import (
    AUTO,
    AUTO_CHOICE,
    AUTO_HIDES,
    CHOICES,
    DEFAULT_NOT_FIRST,
    FREE_FIELDS,
    GRID,
    HIDDEN_FIELDS,
    LEVEL_DECIMALS,
    LEVELS,
    NODE_TYPES,
    OFF,
    PAN_RANGE,
    PANS,
    SEPARATE_OPTIONS,
    SETTINGS,
    SHOWN_ON,
    TOGGLES,
    Connection,
    Graph,
    Node,
    is_suboption,
    level_value,
    load_fragment,
    pan_value,
    parse_level,
    parse_pan,
    snap,
)
from project import ViewState
from separations import DEFAULT_LIMIT, LIMITS

NODE_WIDTH = 8 * GRID  # most nodes'; see NodeType.width
PORT_RADIUS = 6
OPEN_PORT_WIDTH = 2  # the ring of a growing node's empty input
TARGET_PORT_SCALE = 1.25  # while a wire is dragged, the ports it can connect to grow by this much
TARGET_PORT_MS = 100  # how long they take to grow (and change colour) or go back
DIMMED_OPACITY = 0.35  # and the nodes it can't connect to fade to this
CAPTION_GAP = 8  # space between a caption and its text box
HELP_GAP = 4  # between an MVSEP node's model list and the button beside it that opens the model's page
ZOOM_LEVELS = (0.25, 0.33, 0.5, 0.67, 0.75, 0.9, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0)
WHEEL_NOTCH = 120  # angleDelta of one mouse-wheel notch
ICON_DIR = Path(__file__).parent.parent / "assets" / "icons"  # Radix Icons, MIT (see docs/design.md)
ICON_SIZE = 15  # Radix Icons are drawn on a 15px grid; render them 1:1 so they stay crisp
# Height of the corner controls, and width of their icon buttons. Odd on purpose: inside the 1px border
# that leaves 27px, so icons whose ink is an odd number of pixels across (most of them) center exactly.
CONTROL_SIZE = 29
BUILD_SIZE = 37  # height of the Build button, bigger than the other corner controls; odd for the same reason
BUILD_FONT_SCALE = 1.15  # the Build button's text, relative to the app font
CONTROL_RADIUS = 5  # corner rounding of the corner controls (node text boxes use 3px)
KEEP_VISIBLE = 2 * GRID  # screen px of the graph that panning always leaves on screen
FIT_MARGIN = GRID  # screen px "Zoom to Fit" leaves between the nodes and the window edges
CONTROLS_MARGIN = 12  # gap between the corner controls and the window edge
CONTROL_GROUP_GAP = 8  # extra space between the mode buttons and the zoom buttons

# Cursor modes
EDIT = "edit"  # click, move, connect and type
DRAG = "drag"  # left-drag pans the canvas; nothing in the scene can be clicked

# Edit commands: shortcuts, used by the main window's Edit menu and shown in the right-click menus.
EDIT_SHORTCUTS = {
    "undo": ("Ctrl+Z",),
    "redo": ("Ctrl+Y",),
    "cut": ("Ctrl+X",),
    "copy": ("Ctrl+C",),
    "paste": ("Ctrl+V",),
    "duplicate": ("Ctrl+D",),
    "delete": ("Del", "Backspace"),
    "select_all": ("Ctrl+A",),
}
CLIPBOARD_FORMAT = "application/x-stemgraph-nodes"  # MIME type of copied nodes: Graph.fragment as UTF-8 JSON
BAND_FILL_ALPHA = 38  # selection box fill: the selection colour at about 15% opacity
BAND_SCROLL_MARGIN = GRID  # screen px from the window edge where dragging a selection box starts scrolling
BAND_SCROLL_MAX = 40  # fastest selection-box scrolling, in screen px per tick
BAND_SCROLL_INTERVAL = 16  # ms between selection-box scrolling ticks

# Right-click "add node" menu, with a divider between groups. Input and Output come first; keep every other
# group sorted alphabetically by node title (what the menu shows), not by type key, when adding a node type.
MENU_GROUPS = [
    ["input", "output"],
    ["align", "gain", "invert", "map_channels", "match", "mix", "mvsep", "pan", "split_mid_side", "subtract"],
]

# Radix Colors dark scales (see docs/design.md)
BACKGROUND = QColor("#191919")   # gray-2
GRID_LINE = QColor("#222222")    # gray-3
NODE_BODY = QColor("#2a2a2a")    # gray-4
NODE_TITLE = QColor("#313131")   # gray-5
NODE_BORDER = QColor("#484848")  # gray-7
WIRE = QColor("#6e6e6e")         # gray-9
TEXT = QColor("#eeeeec")         # sand-12
PLACEHOLDER_TEXT = QColor("#b4b4b4")  # gray-11, low-contrast text
PORT = QColor("#70b8ff")         # blue-11
TARGET_PORT = QColor("#c2e6ff")  # blue-12, a port a wire being dragged can connect to
BUILD_BACKGROUND = "#3e7949"     # grass-8, the Build button: the one green control, so it stands out
BUILD_HOVER = "#429050"          # halfway from grass-8 to grass-9, not a Radix color (see docs/design.md)
BUILD_TEXT = QColor("#ffffff")   # its text and play icon (white on grass-8 is about 5:1)
SELECTED = QColor("#eeeeee")     # gray-12
PAID = QColor("#ffca16")         # amber-11: what costs money
FIELD_BACKGROUND = "#191919"     # gray-2
FIELD_BORDER = "#3a3a3a"         # gray-6
FIELD_BORDER_ACTIVE = "#606060"  # gray-8
DISABLED_TEXT = "#606060"        # gray-8
ACTIVE_BACKGROUND = "#3a3a3a"    # gray-6, the current cursor mode's button
HOVER_BACKGROUND = "#2a2a2a"     # gray-4

# Each node type's category, shown as a coloured strip along the top of its title bar (see docs/design.md).
# Every node type needs one.
CATEGORY_COLORS = {
    "input": QColor("#0090ff"),     # blue-9
    "output": QColor("#46a758"),    # grass-9, like the Build button that builds it
    "separate": QColor("#8e4ec6"),  # purple-9
    "line_up": QColor("#f76b15"),   # orange-9
    "mix": QColor("#a84885"),       # pink-8: pink-9 is too bright beside the others
}
NODE_CATEGORIES = {
    "input": "input",
    "output": "output",
    "mvsep": "separate", "split_mid_side": "separate", "subtract": "separate",
    "align": "line_up", "match": "line_up",
    "mix": "mix", "gain": "mix", "pan": "mix", "invert": "mix", "map_channels": "mix",
}
CATEGORY_STRIP = 2  # px tall
OUTLINE_WIDTH = 2  # a node's border, half of it inside the node

MENU_BAR_BACKGROUND = "#222222"  # gray-3
MENU_BAR_HOVER = "#313131"       # gray-5
MENU_BACKGROUND = "#313131"      # gray-5, lifted off both the canvas and the menu bar
MENU_HOVER = "#3a3a3a"           # gray-6
MENU_SEPARATOR = "#484848"       # gray-7
MENU_HEADING = "#b4b4b4"         # gray-11, muted text

FIELD_STYLE = f"""
QLineEdit, QPushButton, QComboBox, QAbstractSpinBox {{
    background: {FIELD_BACKGROUND}; color: {TEXT.name()};
    border: 1px solid {FIELD_BORDER}; border-radius: 3px;
    padding: 0 4px; text-align: left;
}}
/* ChoiceField draws its own chevron in the drop-down area. */
QComboBox::drop-down {{ border: none; width: {ICON_SIZE + 4}px; }}
QComboBox::down-arrow {{ image: none; }}
QComboBox QAbstractItemView {{
    background: {MENU_BACKGROUND}; color: {TEXT.name()}; border: none; padding: 4px 0; outline: none;
    selection-background-color: {MENU_HOVER}; selection-color: {TEXT.name()};
}}
/* The scroll bar of a long opened list (see ChoiceField._shorten_list) */
QComboBox QAbstractItemView QScrollBar:vertical {{ background: {MENU_BACKGROUND}; width: 10px; margin: 0 2px 0 0; }}
QComboBox QAbstractItemView QScrollBar::handle:vertical {{
    background: {FIELD_BORDER_ACTIVE}; border-radius: 4px; min-height: 24px;
}}
QComboBox QAbstractItemView QScrollBar::handle:vertical:hover {{ background: {WIRE.name()}; }}
QComboBox QAbstractItemView QScrollBar::add-line, QComboBox QAbstractItemView QScrollBar::sub-line {{ height: 0; }}
QComboBox QAbstractItemView QScrollBar::add-page, QComboBox QAbstractItemView QScrollBar::sub-page {{
    background: none;
}}
/* QLineEdit adds its own ~3px text margin; the padding lines its text up with buttons */
QLineEdit {{ padding: 0 1px; placeholder-text-color: {PLACEHOLDER_TEXT.name()}; }}
QLineEdit:focus, QPushButton:hover, QComboBox:hover, QComboBox:focus {{ border-color: {FIELD_BORDER_ACTIVE}; }}
QAbstractSpinBox:hover, QAbstractSpinBox:focus {{ border-color: {FIELD_BORDER_ACTIVE}; }}
/* A number box's text is a QLineEdit of its own, inside the box's border */
QAbstractSpinBox QLineEdit, QAbstractSpinBox QLineEdit:focus {{ border: none; background: transparent; padding: 0; }}
/* Number boxes have no arrow buttons. Without this, the style sheet leaves the box's text 1px wide. */
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ width: 0; border: none; subcontrol-origin: border; }}
/* A level's or pan's slider (see SliderField): a thin track and a round knob */
QSlider::groove:horizontal {{ height: 4px; background: {FIELD_BORDER}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    width: 12px; margin: -4px 0; border-radius: 6px; background: {PLACEHOLDER_TEXT.name()};
}}
QSlider::handle:horizontal:hover, QSlider::handle:horizontal:pressed {{ background: {TEXT.name()}; }}
"""

CONTROLS_STYLE = FIELD_STYLE + f"""
QPushButton {{ text-align: center; padding: 0; border-radius: {CONTROL_RADIUS}px; }}
QPushButton:checked {{ background: {ACTIVE_BACKGROUND}; border-color: {FIELD_BORDER_ACTIVE}; }}
QPushButton:disabled {{ color: {DISABLED_TEXT}; }}

/* Segmented control: the middle segment has no side borders, so neighbours share one divider line.
   Hover tints the background instead of the border, which would otherwise light up only partly. */
QPushButton#segment_first {{ border-top-right-radius: 0; border-bottom-right-radius: 0; }}
QPushButton#segment_middle {{ border-radius: 0; border-left: none; border-right: none; }}
QPushButton#segment_last {{ border-top-left-radius: 0; border-bottom-left-radius: 0; }}
QPushButton#segment_first:hover, QPushButton#segment_middle:hover, QPushButton#segment_last:hover {{
    border-color: {FIELD_BORDER}; background: {HOVER_BACKGROUND};
}}
QPushButton#build {{
    padding: 0 14px 0 10px; font-weight: 600;
    background: {BUILD_BACKGROUND}; color: {BUILD_TEXT.name()}; border-color: {BUILD_BACKGROUND};
}}
QPushButton#build:hover {{ background: {BUILD_HOVER}; border-color: {BUILD_HOVER}; }}
/* While a build runs: the plain look of the other controls, greyed out */
QPushButton#build:disabled {{ background: {FIELD_BACKGROUND}; border-color: {FIELD_BORDER}; color: {DISABLED_TEXT}; }}
"""

# Menu bar and all menus (File menu, "add node" menu, text box menus). Applied app-wide in main.py.
# Compact rows (about one grid cell) instead of the platform style's tall ones. Windows 11 rounds menu corners
# itself (made small in main.py).
MENU_STYLE = f"""
QMenuBar {{
    background: {MENU_BAR_BACKGROUND}; color: {TEXT.name()};
    border-bottom: 1px solid {FIELD_BORDER}; padding: 2px;
}}
QMenuBar::item {{ background: transparent; padding: 3px 8px; border-radius: 3px; }}
QMenuBar::item:selected, QMenuBar::item:pressed {{ background: {MENU_BAR_HOVER}; }}

QMenu {{
    background: {MENU_BACKGROUND}; color: {TEXT.name()};
    border: none; padding: 4px 0;
}}
QMenu::item {{ background: transparent; margin: 0 6px; padding: 4px 24px 4px 12px; border-radius: 4px; }}
QMenu::item:selected {{ background: {MENU_HOVER}; }}
QMenu::item:disabled {{ color: {DISABLED_TEXT}; }}
QMenu::separator {{ height: 1px; background: {MENU_SEPARATOR}; margin: 4px 6px; }}  /* same width as item highlights */
QMenu::right-arrow {{ width: 8px; height: 8px; right: 14px; }}
"""

FIELD_SCROLL_MARGIN = 2 * GRID  # Tab scrolls a field at least this far inside the view

LAST_AUDIO_DIR_KEY = "last_audio_dir"  # QSettings key: folder the file picker last chose from
NEW_PROJECT_KEY = "new_project/{name}"  # QSettings key: a project-wide setting new projects start with
CACHE_LIMIT_KEY = "separation_cache_limit"  # QSettings key: the size limit of saved MVSEP results, in bytes
# Common formats that soundfile (libsndfile) can read, alphabetical; it has no M4A/AAC support.
AUDIO_EXTENSIONS = ("aif", "aiff", "flac", "mp3", "ogg", "opus", "wav")
INPUT_SPACING = (len(NODE_TYPES["input"].fields) + 3) * GRID  # between added Inputs: their height and a cell
AUDIO_FILTER = ";;".join([
    strings.AUDIO_FILES_FILTER.format(patterns=" ".join(f"*.{e}" for e in AUDIO_EXTENSIONS)),
    strings.ALL_FILES_FILTER,
])


def _natural_key(path: str) -> tuple:
    """Sorts file names the way people count: "2 Bass" before "10 Vox"."""
    parts = re.split(r"(\d+)", Path(path).name.casefold())
    return tuple((0, int(part), "") if part.isdigit() else (1, 0, part) for part in parts), path


def is_audio_file(path: str) -> bool:
    return Path(path).suffix.lower().lstrip(".") in AUDIO_EXTENSIONS and os.path.isfile(path)


def audio_files(paths: list[str]) -> list[str]:
    """The audio files among `paths`, each folder standing for the audio files directly inside it (not in its
    subfolders), in natural name order. Anything else is left out."""
    found = []
    for path in paths:
        if os.path.isdir(path):
            try:
                entries = [os.path.join(path, name) for name in os.listdir(path)]
            except OSError:
                continue
            found += [entry for entry in entries if is_audio_file(entry)]
        elif is_audio_file(path):
            found.append(path)
    unique = {os.path.normcase(os.path.abspath(path)): path for path in found}
    return sorted(unique.values(), key=_natural_key)


def dropped_paths(mime: QMimeData | None) -> list[str]:
    """The local files and folders being dragged, in natural name order."""
    if mime is None or not mime.hasUrls():
        return []
    return sorted((url.toLocalFile() for url in mime.urls() if url.isLocalFile()), key=_natural_key)


def app_settings() -> QSettings:
    """Per-user settings, kept in an INI file rather than the registry.

    On Windows: %APPDATA%\\stemgraph\\stemgraph.ini
    """
    return QSettings(QSettings.IniFormat, QSettings.UserScope, "stemgraph", "stemgraph")


def new_project_setting(name: str) -> str:
    """The value of the project-wide setting `name` (see graph.SETTINGS) that new projects start with, chosen in
    Settings: "" for its default, as is anything in the settings file that isn't one of its choices."""
    value = app_settings().value(NEW_PROJECT_KEY.format(name=name), "")
    return value if value in (choice[0] for choice in SETTINGS[name]) else ""


def set_new_project_setting(name: str, value: str) -> None:
    """Choose the value new projects start with; the default ("") is kept by leaving it out of the file."""
    if value:
        app_settings().setValue(NEW_PROJECT_KEY.format(name=name), value)
    else:
        app_settings().remove(NEW_PROJECT_KEY.format(name=name))


def cache_limit() -> int:
    """The size limit of the saved MVSEP results, chosen in Settings (see separations.LIMITS): 0 for none."""
    value = app_settings().value(CACHE_LIMIT_KEY, "")
    try:
        limit = int(value)
    except (TypeError, ValueError):
        return DEFAULT_LIMIT
    return limit if limit in LIMITS else DEFAULT_LIMIT


def set_cache_limit(limit: int) -> None:
    if limit == DEFAULT_LIMIT:
        app_settings().remove(CACHE_LIMIT_KEY)
    else:
        app_settings().setValue(CACHE_LIMIT_KEY, str(limit))


def new_graph() -> Graph:
    """An empty project, with the project-wide settings chosen for new projects in Settings."""
    graph = Graph()
    for name in SETTINGS:
        if value := new_project_setting(name):
            graph.set_setting(name, value)
    return graph


def load_icon(name: str, box: int, color: QColor = TEXT) -> QIcon:
    """An icon from assets/icons on a `box`-sized canvas, in `color` (the SVGs draw in currentColor), or greyed
    out when disabled.

    The glyph is drawn at its native ICON_SIZE so it stays crisp, then shifted by whole pixels so its
    visible ink (not its nominal 15px box, which some glyphs don't fill evenly) is centered on the canvas.
    """
    svg = (ICON_DIR / f"{name}.svg").read_text()
    icon = QIcon()
    for mode, ink in [(QIcon.Normal, color.name()), (QIcon.Disabled, DISABLED_TEXT)]:
        renderer = QSvgRenderer(QByteArray(svg.replace("currentColor", ink).encode()))
        for scale in (1, 2):  # 2x for high-DPI screens
            glyph = QImage(ICON_SIZE * scale, ICON_SIZE * scale, QImage.Format_ARGB32_Premultiplied)
            glyph.fill(Qt.transparent)
            painter = QPainter(glyph)
            renderer.render(painter)
            painter.end()

            ink = _ink_rect(glyph)
            canvas = box * scale
            x = round((canvas - ink.width()) / 2) - ink.left()
            y = round((canvas - ink.height()) / 2) - ink.top()
            pixmap = QPixmap(canvas, canvas)
            pixmap.fill(Qt.transparent)
            painter = QPainter(pixmap)
            painter.drawImage(x, y, glyph)
            painter.end()
            pixmap.setDevicePixelRatio(scale)
            icon.addPixmap(pixmap, mode)
    return icon


def _ink_rect(image: QImage) -> QRect:
    """The bounding box of the clearly visible (not faint anti-aliased) pixels in an image."""
    visible = [
        (x, y)
        for y in range(image.height())
        for x in range(image.width())
        if image.pixelColor(x, y).alpha() > 96
    ]
    xs, ys = [x for x, _ in visible], [y for _, y in visible]
    return QRect(QPoint(min(xs), min(ys)), QPoint(max(xs), max(ys)))


def clipboard_fragment() -> tuple[Graph, str] | None:
    """The copied nodes on the clipboard and the id of that copy, or None if it holds no stemgraph nodes."""
    mime = QApplication.clipboard().mimeData()
    if mime is None or not mime.hasFormat(CLIPBOARD_FORMAT):
        return None
    try:
        data = json.loads(bytes(mime.data(CLIPBOARD_FORMAT)).decode("utf-8"))
    except ValueError:  # includes UnicodeDecodeError
        return None
    piece = load_fragment(data)
    return (piece, str(data.get("copy", ""))) if piece else None


class ShiftSelects:
    """For selectable items: Shift+click adds the item to the selection. Qt itself makes a plain click select
    just the item (or, on an already selected item, keep the selection so it can all be dragged) and Ctrl+click
    toggle it."""

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and event.modifiers() & Qt.ShiftModifier:
            self.setSelected(True)
            event.setModifiers(event.modifiers() | Qt.ControlModifier)  # so Qt leaves the rest selected
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        shift = event.button() == Qt.LeftButton and bool(event.modifiers() & Qt.ShiftModifier)
        if shift:
            event.setModifiers(event.modifiers() | Qt.ControlModifier)
        super().mouseReleaseEvent(event)
        if shift:
            self.setSelected(True)  # a Ctrl+click without dragging toggled it off again


def wire_path(start: QPointF, end: QPointF) -> QPainterPath:
    """A horizontal S-curve from an output (start) to an input (end)."""
    bend = max(abs(end.x() - start.x()) / 2, 2 * GRID)
    path = QPainterPath(start)
    path.cubicTo(start + QPointF(bend, 0), end - QPointF(bend, 0), end)
    return path


class PortItem(QGraphicsEllipseItem):
    def __init__(self, node_item: "NodeItem", is_output: bool, index: int) -> None:
        r = PORT_RADIUS
        super().__init__(-r, -r, 2 * r, 2 * r, node_item)
        self.node_item = node_item
        self.is_output = is_output
        self.index = index
        self.place()
        self.is_target = False  # a wire being dragged can connect here
        self._lit = 0.0  # how far it's drawn as a target, 0 to 1, while it changes
        self._lighting: QVariantAnimation | None = None  # made the first time it's needed
        self.set_open(False)
        self.setCursor(Qt.CrossCursor)
        # While dragging from this port: a dashed wire from each port being connected (several when dragging
        # the output of one of several selected nodes) to the mouse.
        self._drag_wires: list[tuple[PortItem, QGraphicsPathItem]] = []

    def place(self) -> None:
        """Put the port in its row, below the node's shown fields: an input's index, an output's row (see
        NodeItem.output_rows)."""
        row = self.node_item.output_rows[self.index] if self.is_output else self.index
        self.setPos(self.node_item.width if self.is_output else 0, GRID * (self.node_item.first_port_row + row + 0.5))

    def set_open(self, open: bool) -> None:
        """Draw the port as a filled dot, or, for the empty input a growing node keeps for adding more, a ring."""
        self.is_open = open
        self._show_target(self._lit)

    def set_target(self, target: bool) -> None:
        """While a wire being dragged can connect to the port, smoothly enlarge it and turn it TARGET_PORT, or
        take it back."""
        if target == self.is_target:
            return
        self.is_target = target
        if self._lighting is None:
            self._lighting = QVariantAnimation()
            self._lighting.setDuration(TARGET_PORT_MS)
            self._lighting.setEasingCurve(QEasingCurve.OutCubic)
            self._lighting.valueChanged.connect(self._show_target)
        self._lighting.stop()
        self._lighting.setStartValue(self._lit)  # from wherever it is, if it was still on its way
        self._lighting.setEndValue(1.0 if target else 0.0)
        self._lighting.start()

    def _show_target(self, lit: float) -> None:
        """Draw the port `lit` of the way (0 to 1) from normal to a connection target."""
        self._lit = lit
        self.setScale(1 + (TARGET_PORT_SCALE - 1) * lit)
        color = QColor.fromRgbF(*(a + (b - a) * lit for a, b in zip(PORT.getRgbF(), TARGET_PORT.getRgbF(),
                                                                       strict=True)))
        if self.is_open:
            self.setBrush(NODE_BODY)
            self.setPen(QPen(color, OPEN_PORT_WIDTH))
        else:
            self.setBrush(color)
            self.setPen(QPen(NODE_BORDER, 1))

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.LeftButton:
            event.ignore()
            return
        ports = self.scene().dragged_ports(self)
        for port in ports:
            wire = QGraphicsPathItem()
            wire.setPen(QPen(WIRE, 2, Qt.DashLine))
            self.scene().addItem(wire)
            self._drag_wires.append((port, wire))
        self.scene().show_targets(ports)

    def mouseMoveEvent(self, event) -> None:
        for port, wire in self._drag_wires:
            start, end = port.scenePos(), event.scenePos()
            if not self.is_output:
                start, end = end, start
            wire.setPath(wire_path(start, end))

    def mouseReleaseEvent(self, event) -> None:
        if not self._drag_wires:
            return
        scene = self.scene()
        ports = [port for port, _ in self._drag_wires]
        for _, wire in self._drag_wires:
            scene.removeItem(wire)
        self._drag_wires = []
        scene.show_targets([])
        for item in scene.items(event.scenePos()):
            if isinstance(item, PortItem):
                if len(ports) == 1:
                    scene.connect_ports(self, item)
                else:
                    scene.connect_many(ports, item)
                break


FIELD_CAPTIONS = {
    "name": strings.NAME_CAPTION,
    "algorithm": strings.ALGORITHM_CAPTION,
    "channels": strings.CHANNELS_CAPTION,
    "left": strings.LEFT_CAPTION,
    "right": strings.RIGHT_CAPTION,
    "gain": strings.GAIN_CAPTION,
    "pan": strings.PAN_CAPTION,
    "alignment": strings.ALGORITHM_CAPTION,
    "precision": strings.PRECISION_CAPTION,
    "drift": strings.DRIFT_CAPTION,
    "polarity": strings.POLARITY_CAPTION,
}
TOGGLE_LABELS = {  # checkbox fields: label, hover text
    "align": (strings.ALIGN_FIRST, strings.ALIGN_FIRST_TIP),
    "whiten": (strings.WHITEN, strings.WHITEN_TIP),
    "match": (strings.MATCH_LEVEL, strings.MATCH_LEVEL_TIP),
}
CAPTION_MAX = 0.45  # of a node's width past the indent: longer captions (an MVSEP option's) are cut short
SUBOPTION_INDENT = GRID  # how far a suboption (one another field shows or hides) sits right of the others
# An MVSEP node is as wide as its model's rows need, in whole grid cells, from its type's width up to this; past it,
# long choices and captions are cut short.
SEPARATE_MAX_WIDTH = 18
# A dropdown's width besides its text: its border, its padding (FIELD_STYLE) and the chevron (ChoiceField.paintEvent).
CHOICE_CHROME = 2 + 8 + (GRID - 4)
CHECK_BOX_SIZE = GRID - 8
OPEN_POPUP_Z = 10  # stacking level of a node with an open dropdown, and of that dropdown's field


MAX_LIST_ROWS = 12  # an opened dropdown list longer than this scrolls


class ChoiceField(QComboBox):
    """A dropdown node field. The platform style's arrow is hidden (see FIELD_STYLE); this draws a Radix chevron.

    An item can have a shorter label for the closed box (SHORT_LABEL_ROLE), so the opened list can say more:
    "Auto (Paulus–Torcoli)" in the list, "Auto" on the node.
    """

    SHORT_LABEL_ROLE = Qt.UserRole + 1
    _chevrons: dict[int, QIcon] = {}  # by box size, shared by every dropdown

    # Qt embeds the opened list in the scene as a child of the field, so ports and other nodes would draw over it.
    # While it's open, lift the field above its node's ports and the node above other nodes.
    def showPopup(self) -> None:
        self._lift(OPEN_POPUP_Z)
        super().showPopup()
        if self.count() > MAX_LIST_ROWS:
            self._shorten_list()
        else:
            # The whole list fits, but Qt may scroll it towards the current item anyway, out of reach of a list with
            # no scroll bar (see choice_field).
            self.view().scrollToTop()

    def _shorten_list(self) -> None:
        """Make the opened list MAX_LIST_ROWS rows tall, with a scroll bar: in the scene Qt makes it as tall as all its
        rows, which can run far off the window. Keep the current choice over the box, as Qt places it."""
        view = self.view()
        container = view.window()
        for scroller in container.findChildren(QWidget):  # Qt's arrow strips, for a list with no scroll bar
            if scroller.metaObject().className() == "QComboBoxPrivateScroller":
                scroller.setMaximumHeight(0)
        rows = [view.sizeHintForRow(row) for row in range(self.count())]
        container.resize(container.width(), container.height() - sum(rows) + sum(rows[:MAX_LIST_ROWS]))
        view.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        view.scrollTo(view.currentIndex(), QAbstractItemView.PositionAtCenter)
        current = view.visualRect(view.currentIndex()).top() + view.viewport().mapTo(container, QPoint(0, 0)).y()
        container.move(container.x(), self.mapToGlobal(QPoint(0, 0)).y() - current)

    def hidePopup(self) -> None:
        super().hidePopup()
        self._lift(0)

    def _lift(self, z: float) -> None:
        field = self.graphicsProxyWidget()
        if field:
            field.setZValue(z)
            if field.parentItem():
                field.parentItem().setZValue(z)

    def paintEvent(self, event) -> None:
        painter = QStylePainter(self)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        short = self.currentData(self.SHORT_LABEL_ROLE)
        if short:
            option.currentText = short
        painter.drawComplexControl(QStyle.CC_ComboBox, option)
        painter.drawControl(QStyle.CE_ComboBoxLabel, option)
        box = self.height()
        if box not in self._chevrons:
            self._chevrons[box] = load_icon("chevron-down", box)
        mode = QIcon.Normal if self.isEnabled() else QIcon.Disabled
        self._chevrons[box].paint(painter, QRect(self.width() - box, 0, box, box), Qt.AlignCenter, mode)
        painter.end()


def choice_field(name: str, choices: tuple, value: str, mark_default: bool = False) -> ChoiceField:
    """A dropdown of `choices` ((value, label, tip), as in graph.CHOICES and graph.SETTINGS) for the field or
    setting `name`, showing `value` (the first choice if it isn't one). With `mark_default`, the default (stored as
    "") is labelled as such in the opened list, though not in the closed box."""
    field = ChoiceField()
    labels = {choice: label for choice, label, _ in choices}
    settings = name in AUTO_HIDES  # Auto hides the settings below
    for choice, label, tip in choices:
        if choice == AUTO and name in AUTO_CHOICE:
            text = strings.AUTO_SETTINGS_LIST_LABEL if settings else strings.AUTO_LIST_LABEL
            field.addItem(text.format(choice=labels[AUTO_CHOICE[name]]), choice)
            tip = strings.AUTO_SETTINGS_TIP if settings else tip
        elif choice == "" and mark_default:
            field.addItem(strings.DEFAULT_LIST_LABEL.format(choice=label), choice)
        else:
            field.addItem(label, choice)
        if field.itemText(field.count() - 1) != label:
            field.setItemData(field.count() - 1, label, ChoiceField.SHORT_LABEL_ROLE)
        field.setItemData(field.count() - 1, tip, Qt.ToolTipRole)
        if choice == AUTO and settings:
            field.insertSeparator(field.count())
            # Qt sizes a list with a separator a pixel short of its rows, which shows a needless scroll bar.
            field.view().setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    # The opened list may be wider than the box, so longer list labels aren't cut off.
    field.view().setMinimumWidth(field.view().sizeHintForColumn(0) + GRID // 2)
    field.setCurrentIndex(max(field.findData(value), 0))
    return field


class TextField(QLineEdit):
    """A text node field that shows its whole text on hover when the box is too narrow for it, or while it's
    empty, its greyed-out placeholder."""

    def event(self, event) -> bool:
        if event.type() == QEvent.ToolTip:
            text = self.text() or self.placeholderText()
            # The border, the style sheet's padding and QLineEdit's own text margin take ~5px each side.
            if self.fontMetrics().horizontalAdvance(text) > self.width() - 10:
                QToolTip.showText(event.globalPos(), text, self)
            else:
                QToolTip.hideText()
                event.ignore()
            return True
        return super().event(event)


class CheckField(QCheckBox):
    """A checkbox node field, drawn to match the text boxes: a box with a Radix check in it, then the label, which
    starts where other fields' captions do. Clicking anywhere on the row toggles it."""

    _check: QIcon | None = None  # shared by every checkbox

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.setAttribute(Qt.WA_Hover)  # repaint the border on hover

    def hitButton(self, pos) -> bool:
        return self.rect().contains(pos)

    def paintEvent(self, event) -> None:
        if CheckField._check is None:
            CheckField._check = load_icon("check", CHECK_BOX_SIZE)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        box = QRect(0, (self.height() - CHECK_BOX_SIZE) // 2, CHECK_BOX_SIZE, CHECK_BOX_SIZE)
        lit = self.underMouse() or self.hasFocus()
        painter.setPen(QPen(QColor(FIELD_BORDER_ACTIVE if lit else FIELD_BORDER), 1))
        painter.setBrush(QColor(FIELD_BACKGROUND))
        painter.drawRoundedRect(QRectF(box).adjusted(0.5, 0.5, -0.5, -0.5), 3, 3)
        if self.isChecked():
            CheckField._check.paint(painter, box, Qt.AlignCenter)
        painter.setPen(TEXT)
        label = QRect(CHECK_BOX_SIZE + CAPTION_GAP, 0, self.width(), self.height())
        painter.drawText(label, Qt.AlignLeft | Qt.AlignVCenter, self.text())
        painter.end()


class SliderField(QWidget):
    """A node field set with a slider and a number box, kept in step. The number box may take a wider range than the
    slider, which then rests at its end. Tab goes to the number box, as the slider takes no keyboard focus. Subclasses
    give the box and convert between the box's number and the value as stored."""

    # The value as stored, and whether that ends an undo step: dragging the slider is one step, ended when it's let
    # go, and the number box makes one when Enter is pressed or it's left.
    changed = Signal(str, bool)
    SCALE = 1  # slider positions per unit of the box's number
    BOX_GAP = 6  # between the slider and the number box

    def __init__(self, name: str, value: str, box: QAbstractSpinBox, low: float, high: float, page: float) -> None:
        """`low` and `high` are the slider's ends and `page` how far a click beside its knob moves it, in the box's
        units."""
        super().__init__()
        self.name = name
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(self.BOX_GAP)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(round(low * self.SCALE), round(high * self.SCALE))
        self.slider.setPageStep(round(page * self.SCALE))
        self.slider.setFocusPolicy(Qt.NoFocus)
        self.box = box
        box.setButtonSymbols(QAbstractSpinBox.NoButtons)
        box.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        box.setKeyboardTracking(False)  # a value each time Enter is pressed or the box is left, not per key
        metrics = box.fontMetrics()
        widest = max(metrics.horizontalAdvance(box.textFromValue(end) + box.suffix())
                     for end in (box.minimum(), box.maximum()))
        box.setFixedWidth(widest + 16)
        layout.addWidget(self.slider, 1)
        layout.addWidget(box)
        self.setFocusProxy(box)
        self.show_value(value)
        self.slider.valueChanged.connect(self._slid)
        self.slider.sliderReleased.connect(lambda: self.changed.emit(self.value(), True))
        box.valueChanged.connect(self._typed)

    def stored(self, number: float) -> str:
        """The box's number as stored."""
        raise NotImplementedError

    def parsed(self, value: str) -> float:
        """A stored value as the box's number."""
        raise NotImplementedError

    def from_slider(self, position: int) -> float:
        """A slider position as the box's number."""
        return position / self.SCALE

    def value(self) -> str:
        return self.stored(self.box.value())

    def show_value(self, value: str) -> None:
        number = self.parsed(value)
        for widget in (self.slider, self.box):
            widget.blockSignals(True)
        self.slider.setValue(round(number * self.SCALE))
        self.box.setValue(number)
        for widget in (self.slider, self.box):
            widget.blockSignals(False)

    def _slid(self, position: int) -> None:
        self.box.blockSignals(True)
        self.box.setValue(self.from_slider(position))
        self.box.blockSignals(False)
        self.changed.emit(self.value(), not self.slider.isSliderDown())

    def _typed(self, number: float) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(round(number * self.SCALE))
        self.slider.blockSignals(False)
        self.changed.emit(self.value(), True)


class LevelField(SliderField):
    """A level field in dB (see graph.LEVELS)."""

    SCALE = 10 ** LEVEL_DECIMALS

    def __init__(self, name: str, value: str) -> None:
        (low, high), (box_low, box_high) = LEVELS[name]
        box = QDoubleSpinBox()
        box.setRange(box_low, box_high)
        box.setDecimals(LEVEL_DECIMALS)
        box.setSingleStep(0.5)
        box.setSuffix(strings.DB_SUFFIX)
        super().__init__(name, value, box, low, high, page=1)

    def stored(self, number: float) -> str:
        return level_value(number)

    def parsed(self, value: str) -> float:
        return parse_level(self.name, value)


class PanBox(QSpinBox):
    """A pan position's number box, in percent: "30L", "C", "30R". It also takes "L30", "R30", or a number,
    negative to the left."""

    def textFromValue(self, percent: int) -> str:
        if percent == 0:
            return strings.PAN_CENTER_LETTER
        letter = strings.PAN_LEFT_LETTER if percent < 0 else strings.PAN_RIGHT_LETTER
        return f"{abs(percent)}{letter}"

    def valueFromText(self, text: str) -> int:
        percent = self._read(text)
        return self.value() if percent is None else percent

    def validate(self, text: str, pos: int):
        percent = self._read(text)
        if percent is not None and abs(percent) <= PAN_RANGE:
            state = QValidator.Acceptable
        elif percent is not None or self._partial(text):
            state = QValidator.Intermediate
        else:
            state = QValidator.Invalid
        return state, text, pos

    @staticmethod
    def _letters() -> tuple[str, str, str]:
        return strings.PAN_LEFT_LETTER.upper(), strings.PAN_RIGHT_LETTER.upper(), strings.PAN_CENTER_LETTER.upper()

    @classmethod
    def _read(cls, text: str) -> int | None:
        """The position typed, in percent, if it's complete (it may be out of range)."""
        left, right, center = cls._letters()
        text = "".join(text.split()).upper()
        if text == center:
            return 0
        if match := re.fullmatch(r"[-+]?\d{1,3}", text):
            return int(match[0])
        for letter, sign in ((left, -1), (right, 1)):
            if match := re.fullmatch(rf"{re.escape(letter)}(\d{{1,3}})|(\d{{1,3}}){re.escape(letter)}", text):
                return sign * int(match[1] or match[2])
        return None

    @classmethod
    def _partial(cls, text: str) -> bool:
        """Whether `text` could become a position by typing more."""
        left, right, _ = cls._letters()
        text = "".join(text.split()).upper()
        return text in ("", "-", "+", left, right)


class PanField(SliderField):
    """A pan position field (see graph.PANS), in percent."""

    def __init__(self, name: str, value: str) -> None:
        box = PanBox()
        box.setRange(-PAN_RANGE, PAN_RANGE)
        box.setSingleStep(5)
        super().__init__(name, value, box, -PAN_RANGE, PAN_RANGE, page=10)
        self.setToolTip(strings.PAN_TIP)

    def from_slider(self, position: int) -> int:
        return position

    def stored(self, number: float) -> str:
        return pan_value(int(number))

    def parsed(self, value: str) -> float:
        return parse_pan(value)


class NodeItem(ShiftSelects, QGraphicsItem):
    def __init__(self, node: Node, input_count: int, output_labels: tuple[str, ...], output_rows: list[int]) -> None:
        super().__init__()
        self.node = node
        self.rect = QRectF()
        self.setFlags(
            QGraphicsItem.ItemIsMovable
            | QGraphicsItem.ItemIsSelectable
            | QGraphicsItem.ItemSendsGeometryChanges
        )
        self.setPos(node.x, node.y)
        self.drop_target = False
        self.width = node.type.width * GRID
        self.field_items: dict[str, QGraphicsProxyWidget] = {}  # every field, shown or not
        self.captions: dict[str, str] = dict(FIELD_CAPTIONS)  # a Separate node's come from its model
        self.separate_rows: list[str] = []  # a Separate node's fields, top to bottom
        self._separate_widgets: list[tuple[str, QWidget]] = []  # them, as made, before the node's width is known
        self._help_url: str | None = None  # the model row's help button's page, if it has one ("": greyed out)
        self.suboptions: set[str] = set()  # the fields indented under the one that shows or hides them
        if node.type_key == "mvsep":
            self._add_separate_fields()
            self.setToolTip(strings.PAID_TIP)
        else:
            for name in node.type.fields:
                if name in HIDDEN_FIELDS:
                    continue
                if is_suboption(node.type.fields, name):
                    self.suboptions.add(name)
                self._add_field(name)
        self._place_fields()
        self.inputs: list[PortItem] = []
        self.outputs: list[PortItem] = []
        self.output_labels: tuple[str, ...] = ()
        self.output_rows: list[int] = []  # the port row of each output
        self.set_ports(input_count, output_labels, output_rows)

    def _shown(self) -> tuple[str, ...]:
        """The fields shown, top to bottom."""
        return tuple(self.separate_rows) if self.node.type_key == "mvsep" else self.node.shown_fields()

    def _place_fields(self) -> None:
        """Rows, one grid cell each: title, then one per shown field (see Node.shown_fields), then the ports."""
        shown = self._shown()
        self.fields: list[QGraphicsProxyWidget] = []  # the shown ones, top to bottom
        for name, proxy in self.field_items.items():
            proxy.setVisible(name in shown)
            if name in shown:
                proxy.setPos(proxy.x(), GRID * (1 + shown.index(name)) + 2)
                self.fields.append(proxy)
        self.first_port_row = 1 + len(shown)

    def show_values(self) -> None:
        """Show the dropdowns' and checkboxes' values as stored, after the graph changed some (see AUTO_HIDES)."""
        for name, proxy in self.field_items.items():
            widget = proxy.widget()
            if self.node.type_key != "mvsep" and (name in CHOICES or name in TOGGLES):
                widget.blockSignals(True)
                if name in CHOICES:
                    widget.setCurrentIndex(max(widget.findData(self.node.values.get(name, "")), 0))
                else:
                    widget.setChecked(self.node.values.get(name, "") != OFF)
                widget.blockSignals(False)

    def update_layout(self) -> None:
        """Show the fields that should be shown now, moving the ports below them and resizing the node."""
        self._place_fields()
        for item in [*self.inputs, *self.outputs]:
            item.place()
        self.set_ports(len(self.inputs), self.output_labels, self.output_rows)

    def set_ports(self, count: int, output_labels: tuple[str, ...], output_rows: list[int]) -> None:
        """Show `count` inputs, and outputs with these labels on these rows (they change for growing nodes: see
        Graph.input_count, output_labels and output_row)."""
        moved = list(output_rows) != self.output_rows
        self.output_labels, self.output_rows = tuple(output_labels), list(output_rows)
        while len(self.outputs) > len(output_labels):
            self._remove_child(self.outputs.pop())
        if moved:
            for port in self.outputs:
                port.place()
        self.outputs += [PortItem(self, True, i) for i in range(len(self.outputs), len(output_labels))]
        while len(self.inputs) > count:
            self._remove_child(self.inputs.pop())
        self.inputs += [PortItem(self, False, i) for i in range(len(self.inputs), count)]
        for i, port in enumerate(self.inputs):
            port.set_open(self.node.type.growing and i == count - 1)
        rows = max(count, max(self.output_rows, default=-1) + 1)
        rect = QRectF(0, 0, self.width, GRID * (self.first_port_row + rows))
        if rect != self.rect:
            self.prepareGeometryChange()
            self.rect = rect
        self.update()

    def _remove_child(self, item: QGraphicsItem) -> None:
        if item.scene():
            item.scene().removeItem(item)
        else:
            item.setParentItem(None)

    def _add_field(self, name: str) -> None:
        if name == "name":
            widget = self._name_field()
        elif name in CHOICES:
            widget = self._choice_field(name)
        elif name in TOGGLES:
            widget = self._check_field(name)
        elif name in LEVELS:
            widget = self._slider_field(LevelField(name, self.node.values.get(name, "")))
        elif name in PANS:
            widget = self._slider_field(PanField(name, self.node.values.get(name, "")))
        else:
            widget = self._file_field()
        self._add_widget(name, widget)

    def _add_widget(self, name: str, widget: QWidget) -> None:
        # Captioned fields sit to the right of their caption ("Name:"). A checkbox starts where captions do.
        caption = self.captions.get(name)
        indent = self._indent(name)
        left = self._box_left(name) if caption else indent + 8 if name in TOGGLES else indent + 6
        widget.setStyleSheet(FIELD_STYLE)
        # Embedded widgets are drawn over their window background colour; without this, the square behind the
        # rounded corners shows as dark specks against the node body.
        widget.setAttribute(Qt.WA_TranslucentBackground)
        widget.setFixedSize(self.width - left - 6, GRID - 4)
        proxy = QGraphicsProxyWidget(self)
        proxy.setWidget(widget)
        proxy.setPos(left, 0)  # _place_fields puts it in its row
        self.field_items[name] = proxy

    def _indent(self, name: str) -> int:
        return SUBOPTION_INDENT if name in self.suboptions else 0

    def _box_left(self, name: str) -> int:
        """Where a captioned field's box starts: after its caption, which starts 8px in, past any indent."""
        indent = self._indent(name)
        width = self._text_width(self.captions[name])
        return indent + 8 + min(width, round((self.width - indent) * CAPTION_MAX)) + CAPTION_GAP

    @staticmethod
    def _text_width(text: str) -> int:
        # Rounded up: a caption given its width rounded down is a fraction of a pixel short, and gets cut short.
        return math.ceil(QFontMetricsF(QApplication.font()).horizontalAdvance(text))

    # An MVSEP node's fields come from MVSEP's list of models (see catalog.py): its category and model, then the
    # options that apply to that model. The node is rebuilt whenever they change (EditorScene.rebuild_item). It's as
    # wide as they need (see _separate_width), so they're all made before any is placed.

    def _add_separate_fields(self) -> None:
        self._make_separate_fields()
        self.width = self._separate_width()
        for name, widget in self._separate_widgets:
            if name == "note":
                self._place_note(widget)
            else:
                self._add_widget(name, widget)
            self.separate_rows.append(name)
        if self._help_url is not None:
            self._add_help_button(self._help_url)

    def _separate_width(self) -> int:
        """Wide enough for each row's caption in full and its dropdown's longest choice, in whole grid cells, from
        the type's width up to SEPARATE_MAX_WIDTH. It only changes with the model, not as options are chosen."""
        need = 0
        for name, widget in self._separate_widgets:
            if isinstance(widget, ChoiceField):
                box = max(self._text_width(widget.itemText(i)) for i in range(widget.count())) + CHOICE_CHROME
                if name == "model" and self._help_url is not None:
                    box += GRID - 4 + HELP_GAP
                need = max(need, self._indent(name) + 8 + self._text_width(self.captions[name]) + CAPTION_GAP + box + 6)
            else:
                need = max(need, 8 + self._text_width(widget.text()) + 6)
        return min(max(math.ceil(need / GRID), self.node.type.width), SEPARATE_MAX_WIDTH) * GRID

    def _make_separate_fields(self) -> None:
        models = catalog()
        model_id = self.node.values.get("model", "")
        model = models.model(model_id)
        if models.models is None:  # not known yet, or couldn't be fetched
            if model_id:
                self._add_fixed_model(removed=False)
            text = strings.MVSEP_MODELS_UNAVAILABLE if models.failed else strings.MVSEP_MODELS_LOADING
            self._add_note(text)
            return
        if model_id and model is None:
            self._add_fixed_model(removed=True)
            return
        node_id = self.node.id
        self.captions["category"] = strings.CATEGORY_CAPTION
        self.captions["model"] = strings.MODEL_CAPTION
        category = ChoiceField()
        if model is None:
            category.addItem(strings.CHOOSE_CATEGORY, "")
        for group, _ in models.groups():
            category.addItem(group, group)
        category.setCurrentIndex(max(category.findData(model.group if model else ""), 0))
        category.currentIndexChanged.connect(
            lambda index: self._later(lambda scene: scene.choose_category(node_id, category.itemData(index))))
        self._add_separate_row("category", category)
        chooser = ChoiceField()
        if model is None:
            chooser.addItem(strings.CHOOSE_MODEL, "")
            chooser.setEnabled(False)
        else:
            for other in dict(models.groups())[model.group]:
                chooser.addItem(other.name, other.id)
                chooser.setItemData(chooser.count() - 1, other.description, Qt.ToolTipRole)
            chooser.setCurrentIndex(max(chooser.findData(model.id), 0))
            chooser.setToolTip(model.description)
        chooser.currentIndexChanged.connect(
            lambda index: self._later(lambda scene: scene.choose_model(node_id, chooser.itemData(index))))
        self._add_separate_row("model", chooser)
        self._help_url = model.help_url if model else ""
        if model is None:
            return
        current = mvsep.values(model, self.node.values)
        for option_field in mvsep.visible_fields(model, self.node.values):
            self.captions[option_field.name] = strings.OPTION_CAPTION.format(label=option_field.label)
            self.suboptions.add(option_field.name)  # it's the chosen model's, so under Model
            field = ChoiceField()
            for key, label in option_field.options:
                field.addItem(label, key)
            field.view().setMinimumWidth(field.view().sizeHintForColumn(0) + GRID // 2)
            field.setCurrentIndex(max(field.findData(current[option_field.name]), 0))
            field.setToolTip(option_field.label)
            name = option_field.name
            field.currentIndexChanged.connect(
                lambda index, name=name, field=field: self._later(
                    lambda scene: scene.set_option(node_id, name, field.itemData(index))))
            self._add_separate_row(name, field)

    def _add_separate_row(self, name: str, widget: QWidget) -> None:
        if isinstance(widget, ChoiceField):
            widget.view().setMinimumWidth(max(widget.view().minimumWidth(),
                                              widget.view().sizeHintForColumn(0) + GRID // 2))
        self._separate_widgets.append((name, widget))

    def _add_fixed_model(self, removed: bool) -> None:
        """The node's model, as saved, when it can't be looked up: shown, but not changeable."""
        self.captions["model"] = strings.MODEL_CAPTION
        name = self.node.values.get("model_name") or self.node.values.get("model", "")
        field = ChoiceField()
        field.addItem(strings.MODEL_REMOVED.format(name=name) if removed else name, "")
        field.setEnabled(False)
        field.setToolTip(strings.MODEL_REMOVED_TIP if removed else name)
        self._add_separate_row("model", field)
        self._help_url = ""

    def _add_help_button(self, url: str) -> None:
        """A button at the end of the model row that opens MVSEP's page about the model in the browser, greyed out
        when there's none (or the model isn't known). It's a child of the row, so it shows and moves with it."""
        row = self.field_items["model"]
        size = GRID - 4
        row.widget().setFixedWidth(row.widget().width() - size - HELP_GAP)
        button = QPushButton()
        # The icon fills the button, centered on it by load_icon (FIELD_STYLE puts a button's content at its left).
        button.setStyleSheet(FIELD_STYLE + "QPushButton { padding: 0; text-align: center; }")
        button.setAttribute(Qt.WA_TranslucentBackground)
        button.setIcon(load_icon("info-circled", size))
        button.setIconSize(QSize(size, size))
        button.setFixedSize(size, size)
        button.setEnabled(bool(url))
        button.setToolTip(strings.MODEL_HELP_TIP if url else strings.MODEL_NO_HELP_TIP)
        button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(url)))
        proxy = QGraphicsProxyWidget(row)
        proxy.setWidget(button)
        proxy.setPos(row.widget().width() + HELP_GAP, 0)
        self.help_button = button

    def _add_note(self, text: str) -> None:
        label = QLabel(text)
        label.setStyleSheet(f"color: {PLACEHOLDER_TEXT.name()}; background: transparent;")
        label.setAttribute(Qt.WA_TranslucentBackground)
        self._separate_widgets.append(("note", label))

    def _place_note(self, label: QLabel) -> None:
        label.setFixedSize(self.width - 14, GRID - 4)
        proxy = QGraphicsProxyWidget(self)
        proxy.setWidget(label)
        proxy.setPos(8, 0)
        self.field_items["note"] = proxy

    def _later(self, action) -> None:
        """Run `action(scene)` once the field that asked has finished emitting: it may rebuild this node."""
        QTimer.singleShot(0, lambda: self.scene() and action(self.scene()))

    def _name_field(self) -> QWidget:
        field = TextField(self.node.values.get("name", ""))
        field.textChanged.connect(lambda text: self.scene().set_value(self.node.id, "name", text))
        field.editingFinished.connect(lambda: self.scene() and self.scene().commit())  # typing is one undo step
        self.name_field = field
        return field

    def show_default_name(self, name: str) -> None:
        """Show `name` greyed out in the empty Name box: what the node is called while the box is blank."""
        self.name_field.setPlaceholderText(name)

    def _choice_field(self, name: str) -> QWidget:
        field = choice_field(name, CHOICES[name], self.node.values.get(name, ""), name in DEFAULT_NOT_FIRST)
        field.currentIndexChanged.connect(
            lambda index: self.scene().set_value(self.node.id, name, field.itemData(index))
        )
        return field

    def _check_field(self, name: str) -> QWidget:
        label, tip = TOGGLE_LABELS[name]
        field = CheckField(label)
        field.setToolTip(tip)
        field.setChecked(self.node.values.get(name, "") != OFF)  # as stored, even while hidden
        field.toggled.connect(lambda checked: self.scene().set_value(self.node.id, name, "" if checked else OFF))
        return field

    def _slider_field(self, field: SliderField) -> QWidget:
        field.changed.connect(lambda value, done: self.scene().set_value(self.node.id, field.name, value, commit=done))
        return field

    def _file_field(self) -> QWidget:
        button = QPushButton()
        self._show_file(button, self.node.values.get("file"))
        button.clicked.connect(lambda: self._choose_file(button))
        self.file_button = button
        return button

    def show_file(self, path: str) -> None:
        self._show_file(self.file_button, path)

    def set_drop_target(self, target: bool) -> None:
        """Light up the outline while a file dragged over the node would become its file."""
        if target != self.drop_target:
            self.drop_target = target
            self.update()

    def _choose_file(self, button: QPushButton) -> None:
        window = self.scene().views()[0]
        settings = app_settings()
        start_dir = settings.value(LAST_AUDIO_DIR_KEY, "")
        path, _ = QFileDialog.getOpenFileName(window, strings.CHOOSE_AUDIO_TITLE, start_dir, AUDIO_FILTER)
        if path:
            settings.setValue(LAST_AUDIO_DIR_KEY, str(Path(path).parent))
            self.scene().set_value(self.node.id, "file", path)
            self._show_file(button, path)

    @staticmethod
    def _show_file(button: QPushButton, path: str | None) -> None:
        if path:
            width = NODE_TYPES["input"].width * GRID - 24
            text = button.fontMetrics().elidedText(Path(path).name, Qt.ElideMiddle, width)
            button.setText(text)
            button.setToolTip(path)
        else:
            button.setText(strings.CHOOSE_FILE)

    def boundingRect(self) -> QRectF:
        return self.rect.adjusted(-1, -1, 1, 1)

    def paint(self, painter: QPainter, option, widget=None) -> None:
        title = QRectF(0, 0, self.width, GRID)

        painter.setPen(Qt.NoPen)
        painter.setBrush(NODE_BODY)
        painter.drawRoundedRect(self.rect, 4, 4)
        painter.save()
        painter.setClipRect(title)
        painter.setBrush(NODE_TITLE)
        painter.drawRoundedRect(self.rect, 4, 4)
        painter.restore()

        outline = PORT if self.drop_target else SELECTED if self.isSelected() else NODE_BORDER
        if outline == NODE_BORDER:  # the strip covers the inner half of the plain border
            self._paint_outline(painter, outline)
            self._paint_strip(painter, 0)
        else:  # but sits just inside a highlighted one, so neither hides the other
            self._paint_outline(painter, outline)
            self._paint_strip(painter, OUTLINE_WIDTH / 2)

        painter.setPen(TEXT)
        painter.drawText(title.adjusted(8, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, self.node.type.title)
        if self.node.type_key == "mvsep":  # running it costs money
            painter.setPen(PAID)
            painter.drawText(title.adjusted(0, 0, -8, 0), Qt.AlignRight | Qt.AlignVCenter, strings.PAID_TAG)
            painter.setPen(TEXT)
        metrics = painter.fontMetrics()
        for row, name in enumerate(self._shown(), start=1):
            if name in self.captions:
                left = self._indent(name) + 8
                caption = QRectF(left, GRID * row, self._box_left(name) - left - CAPTION_GAP, GRID)
                text = metrics.elidedText(self.captions[name], Qt.ElideRight, int(caption.width()))
                painter.drawText(caption, Qt.AlignLeft | Qt.AlignVCenter, text)
        half = self.width / 2 - 10
        top = self.first_port_row
        for i, port in enumerate(self.inputs):
            name = self.node.type.inputs[min(i, len(self.node.type.inputs) - 1)]  # past the fixed, the growing one
            label = QRectF(10, GRID * (top + i), half, GRID)
            if port.is_open:  # greyed out, like a blank Name box's default: what connecting here does
                painter.setPen(PLACEHOLDER_TEXT)
                painter.drawText(label, Qt.AlignLeft | Qt.AlignVCenter, strings.ADD_INPUT)
                painter.setPen(TEXT)
            else:
                painter.drawText(label, Qt.AlignLeft | Qt.AlignVCenter, name)
        for name, row in zip(self.output_labels, self.output_rows, strict=True):
            # Where no input shares the row, a long output name can take the whole width.
            left = self.width / 2 if row < len(self.inputs) else 10
            label = QRectF(left, GRID * (top + row), self.width - 10 - left, GRID)
            text = metrics.elidedText(name, Qt.ElideRight, int(label.width()))
            painter.drawText(label, Qt.AlignRight | Qt.AlignVCenter, text)

    def _paint_outline(self, painter: QPainter, color: QColor) -> None:
        painter.setPen(QPen(color, OUTLINE_WIDTH))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(self.rect, 4, 4)

    def _paint_strip(self, painter: QPainter, top: float) -> None:
        """The node's category colour along the top of its title bar, `top` px down, following its rounded
        corners."""
        painter.save()
        painter.setPen(Qt.NoPen)
        painter.setBrush(CATEGORY_COLORS[NODE_CATEGORIES[self.node.type_key]])
        painter.setClipRect(QRectF(0, top, self.width, CATEGORY_STRIP))
        painter.drawRoundedRect(self.rect, 4, 4)
        painter.restore()

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemPositionChange:
            return QPointF(snap(value.x()), snap(value.y()))
        if change == QGraphicsItem.ItemPositionHasChanged and self.scene():
            self.scene().node_moved(self)
        return super().itemChange(change, value)


class WireItem(ShiftSelects, QGraphicsPathItem):
    def __init__(self, connection: Connection, src: PortItem, dst: PortItem) -> None:
        super().__init__()
        self.connection = connection
        self.src = src
        self.dst = dst
        self.setFlag(QGraphicsItem.ItemIsSelectable)
        self.setZValue(-1)
        self.update_path()

    def update_path(self) -> None:
        self.setPath(wire_path(self.src.scenePos(), self.dst.scenePos()))

    def shape(self) -> QPainterPath:
        stroker = QPainterPathStroker()
        stroker.setWidth(10)
        return stroker.createStroke(self.path())

    def boundingRect(self) -> QRectF:
        return self.shape().boundingRect()

    def paint(self, painter: QPainter, option, widget=None) -> None:
        painter.setPen(QPen(SELECTED if self.isSelected() else WIRE, 2))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(self.path())


class EditorScene(QGraphicsScene):
    """The graph's items, and the edits made to them: undo history, clipboard and right-click menus.

    Each finished edit calls `commit`, which records everything changed since the previous commit as one undo step.
    """

    nodes_changed = Signal()  # a node was added, moved or removed
    edited = Signal()  # the user changed the graph (it may have changed back to how it was)
    history_changed = Signal()  # an undo step was added, undone or redone
    reveal = Signal(QRectF)  # undo or redo changed this area; show it if it's off-screen
    files_chosen = Signal(list, QPointF)  # Add Inputs… chose these files, to add at this scene point

    # The clipboard copy pasted last and how many times, so each paste of it lands one grid cell further on.
    _pasted: tuple[str, int] = ("", 0)

    def __init__(self, graph: Graph) -> None:
        super().__init__()
        self.graph = graph
        self.node_items: dict[int, NodeItem] = {}
        self.wire_items: dict[Connection, WireItem] = {}
        self._undo: list[tuple] = []  # graph states, oldest first
        self._redo: list[tuple] = []  # graph states, the next to redo last
        self._committed = graph.state()  # the state at the last commit
        for node in graph.nodes.values():
            self._add_item(node)
        self.sync_wires()
        self.edited.connect(self.update_default_names)
        self.update_default_names()
        catalog().changed.connect(self._catalog_changed)

    def update_default_names(self) -> None:
        """Refresh what blank Name boxes show. An Input's depends on its file; an Output's on its wiring, the
        names upstream, and the other Outputs."""
        for node in self.graph.nodes.values():
            if node.type_key == "input":
                self.node_items[node.id].show_default_name(build.input_name(node))
        for node_id, name in build.output_names(self.graph).items():
            self.node_items[node_id].show_default_name(name)

    def nodes_rect(self) -> QRectF:
        """The area covered by all nodes, or the origin if there are none."""
        rect = QRectF(0, 0, 0, 0)
        for i, item in enumerate(self.node_items.values()):
            rect = item.sceneBoundingRect() if i == 0 else rect.united(item.sceneBoundingRect())
        return rect

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:
        painter.fillRect(rect, BACKGROUND)
        painter.setPen(QPen(GRID_LINE, 0))
        left = int(rect.left()) - int(rect.left()) % GRID
        top = int(rect.top()) - int(rect.top()) % GRID
        lines = [QLineF(x, rect.top(), x, rect.bottom()) for x in range(left, int(rect.right()) + 1, GRID)]
        lines += [QLineF(rect.left(), y, rect.right(), y) for y in range(top, int(rect.bottom()) + 1, GRID)]
        painter.drawLines(lines)

    def contextMenuEvent(self, event) -> None:
        pos = event.scenePos()
        item = self.itemAt(pos, QTransform())
        if isinstance(item, QGraphicsProxyWidget):
            super().contextMenuEvent(event)  # a text box's own copy/paste menu
            return
        if item is None:
            menu = self.canvas_menu(pos)
            chosen = menu.exec(event.screenPos())  # also returns what was chosen in the Add Node submenu
            if chosen and chosen.data():
                self.add_node(chosen.data(), pos)
            return
        menu = QMenu()
        clicked = item.topLevelItem()  # a port belongs to its node
        if not clicked.isSelected():
            self.clearSelection()
            clicked.setSelected(True)
        nodes = self.has_selected_nodes()
        self._menu_action(menu, strings.MENU_CUT, "cut", self.cut, nodes)
        self._menu_action(menu, strings.MENU_COPY, "copy", self.copy, nodes)
        self._menu_action(menu, strings.MENU_DUPLICATE, "duplicate", self.duplicate, nodes)
        self._menu_action(menu, strings.MENU_DELETE, "delete", self.delete_selected, True)
        menu.exec(event.screenPos())

    def canvas_menu(self, pos: QPointF) -> QMenu:
        """The right-click menu for empty canvas at scene point `pos`. Its Add Node submenu's actions hold the node
        type to add as their data."""
        menu = QMenu()
        menu.addAction(strings.MENU_ADD_INPUTS).triggered.connect(lambda: self._choose_inputs(pos))
        nodes = menu.addMenu(strings.MENU_ADD_NODE)
        for i, group in enumerate(MENU_GROUPS):
            if i:
                nodes.addSeparator()
            for key in group:
                nodes.addAction(NODE_TYPES[key].title).setData(key)
        menu.addSeparator()
        self._menu_action(menu, strings.MENU_PASTE, "paste", lambda: self.paste(pos), self.can_paste())
        return menu

    @staticmethod
    def _menu_action(menu: QMenu, text: str, command: str, slot, enabled: bool) -> None:
        action = QAction(text, menu)
        action.setShortcut(QKeySequence(EDIT_SHORTCUTS[command][0]))  # for show: the Edit menu's actions do the work
        action.setShortcutContext(Qt.WidgetShortcut)
        action.setEnabled(enabled)
        action.triggered.connect(slot)
        menu.addAction(action)

    def fields_in_order(self) -> list[QGraphicsProxyWidget]:
        """Every node's fields in reading order: nodes top to bottom then left to right, fields top to bottom."""
        items = sorted(self.node_items.values(), key=lambda item: (item.y(), item.x(), item.node.id))
        return [field for item in items for field in item.fields]

    def focus_next_field(self, next: bool) -> bool:
        """Move focus to the next (or previous) field in reading order, wrapping around, and scroll it into view.
        From outside the fields, start at the first (or last). Returns False if there are no fields."""
        fields = self.fields_in_order()
        if not fields:
            return False
        current = self.focusItem()
        if current in fields:
            index = (fields.index(current) + (1 if next else -1)) % len(fields)
        else:
            index = 0 if next else len(fields) - 1
        field = fields[index]
        field.setFocus(Qt.TabFocusReason if next else Qt.BacktabFocusReason)
        for view in self.views():
            view.ensureVisible(field, FIELD_SCROLL_MARGIN, FIELD_SCROLL_MARGIN)
        return True

    def focusNextPrevChild(self, next: bool) -> bool:
        return self.focus_next_field(next)

    def typing(self) -> bool:
        return isinstance(self.focusItem(), QGraphicsProxyWidget)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape and not self.typing():
            self.clearSelection()
        else:
            super().keyPressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        if not self.typing():
            self.commit()  # the end of dragging nodes

    def add_node(self, type_key: str, pos: QPointF) -> None:
        self._add_item(self.graph.add_node(type_key, pos.x(), pos.y()))
        self.nodes_changed.emit()
        self.edited.emit()
        self.commit()

    def _choose_inputs(self, pos: QPointF) -> None:
        settings = app_settings()
        window = self.views()[0]
        paths, _ = QFileDialog.getOpenFileNames(
            window, strings.CHOOSE_AUDIO_FILES_TITLE, settings.value(LAST_AUDIO_DIR_KEY, ""), AUDIO_FILTER)
        if paths:
            settings.setValue(LAST_AUDIO_DIR_KEY, str(Path(paths[0]).parent))
            self.files_chosen.emit(paths, pos)

    def add_inputs(self, paths: list[str], pos: QPointF) -> None:
        """Add an Input for each file, in a column with its top-left corner at `pos`, and select them. One undo
        step."""
        self.clearSelection()
        for i, path in enumerate(paths):
            node = self.graph.add_node("input", pos.x(), pos.y() + i * INPUT_SPACING)
            self.graph.set_value(node.id, "file", path)
            self._add_item(node)
            self.node_items[node.id].setSelected(True)
        self.nodes_changed.emit()
        self.edited.emit()
        self.commit()

    def input_at(self, pos: QPointF) -> int | None:
        """The id of the Input node at a scene point, if there is one."""
        for item in self.items(pos):
            node_item = item.topLevelItem()
            if isinstance(node_item, NodeItem):
                return node_item.node.id if node_item.node.type_key == "input" else None
        return None

    def set_input_file(self, node_id: int, path: str) -> None:
        self.set_value(node_id, "file", path)
        self.node_items[node_id].show_file(path)

    def show_drop_target(self, node_id: int | None) -> None:
        """Light up the Input a dragged file would go into (or none)."""
        for item in self.node_items.values():
            item.set_drop_target(item.node.id == node_id)

    def _add_item(self, node: Node) -> None:
        item = NodeItem(node, *self._ports(node.id))
        self.addItem(item)
        self.node_items[node.id] = item

    def _ports(self, node_id: int) -> tuple[int, tuple[str, ...], list[int]]:
        """A node's input count, output labels and output rows, as NodeItem.set_ports takes them."""
        labels = self.graph.output_labels(node_id)
        return (self.graph.input_count(node_id), labels,
                [self.graph.output_row(node_id, i) for i in range(len(labels))])

    def set_value(self, node_id: int, name: str, value: str, commit: bool = True) -> None:
        """Change a node's field. A change made in steps (typing a name, dragging a slider) passes `commit` False
        until the last, so that it's one undo step."""
        self.graph.set_value(node_id, name, value)
        if name in TOGGLES or name in AUTO_HIDES or name in SHOWN_ON:  # it may show or hide other fields
            self.node_items[node_id].show_values()
            self.node_items[node_id].update_layout()
            self._update_wires(node_id)
            self.nodes_changed.emit()
        self.edited.emit()
        if commit and name != "name":  # typing a name is committed when the box is left
            self.commit()

    def set_values(self, changes: list[tuple[int, str, str]]) -> None:
        """Change fields that no node shows (see graph.HIDDEN_FIELDS), as (node id, field, value), as one undo
        step; nothing if none of them changes."""
        changes = [(node_id, name, value) for node_id, name, value in changes
                   if node_id in self.graph.nodes and self.graph.nodes[node_id].values.get(name, "") != value]
        if not changes:
            return
        for node_id, name, value in changes:
            self.graph.set_value(node_id, name, value)
        self.edited.emit()
        self.commit()

    # --- Separate nodes ---

    def choose_category(self, node_id: int, group: str) -> None:
        """Choose the first of an MVSEP group's models for a Separate node, unless its model is already in it."""
        node = self.graph.nodes.get(node_id)
        models = dict(catalog().groups()).get(group)
        current = catalog().model(node.values.get("model", "")) if node else None
        if models and not (current and current.group == group):
            self.choose_model(node_id, models[0].id)

    def choose_model(self, node_id: int, model_id: str) -> None:
        """Choose a Separate node's model, with its default options. One undo step."""
        self._set_separation(node_id, catalog().model(model_id), {})

    def set_option(self, node_id: int, name: str, key: str) -> None:
        """Choose one of a Separate node's options. One undo step."""
        node = self.graph.nodes.get(node_id)
        if node is None:
            return
        chosen = {option: node.values.get(option, "") for option in SEPARATE_OPTIONS}
        chosen[name] = key
        self._set_separation(node_id, catalog().model(node.values.get("model", "")), chosen)

    def _set_separation(self, node_id: int, model: mvsep.Model | None, chosen: dict[str, str]) -> None:
        """Set a Separate node's model and every option of it (the defaults where not chosen), and its outputs to
        what that makes: wires stay on outputs that remain."""
        if node_id not in self.graph.nodes or model is None:
            return
        current = mvsep.values(model, chosen)
        values = {"model": model.id, "model_name": model.name, **current}
        for name in sorted(FREE_FIELDS):
            self.graph.set_value(node_id, name, values.get(name, ""))
        self.graph.set_outputs(node_id, catalog().outputs(model, current))
        self.rebuild_item(node_id)
        self.nodes_changed.emit()
        self.edited.emit()
        self.commit()

    def use_returned_outputs(self, node_id: int, returned: list[tuple[str, str]]) -> None:
        """Give an MVSEP node the outputs its separation really returned, where they differ from those it lists:
        wires stay on outputs that remain. One undo step."""
        node = self.graph.nodes.get(node_id)
        if node is None:
            return
        outputs = mvsep.merge_outputs(list(node.outputs), returned)
        if tuple(outputs) == tuple(node.outputs):
            return
        self.graph.set_outputs(node_id, outputs)
        self.rebuild_item(node_id)
        self.nodes_changed.emit()
        self.edited.emit()
        self.commit()

    def rebuild_item(self, node_id: int) -> None:
        """Replace a node's item with a new one, as when its fields or outputs change, keeping it selected."""
        old = self.node_items.pop(node_id)
        selected = old.isSelected()
        for connection in [c for c in self.wire_items if node_id in (c.src, c.dst)]:
            self.removeItem(self.wire_items.pop(connection))
        self.removeItem(old)
        self._add_item(self.graph.nodes[node_id])
        self.node_items[node_id].setSelected(selected)
        self.sync_wires()

    def _catalog_changed(self) -> None:
        """MVSEP's list of models is known, or changed: show Separate nodes' models and options as they now are.
        The graph itself is left alone."""
        for node_id, node in self.graph.nodes.items():
            if node.type_key == "mvsep":
                self.rebuild_item(node_id)
        self.nodes_changed.emit()

    def set_setting(self, name: str, value: str) -> None:
        """Change a project-wide setting (see graph.SETTINGS), as one undo step."""
        if value == self.graph.setting(name):
            return
        self.graph.set_setting(name, value)
        self.edited.emit()
        self.commit()

    def node_moved(self, item: NodeItem) -> None:
        node_id = item.node.id
        self.graph.move_node(node_id, item.x(), item.y())
        self._update_wires(node_id)
        self.nodes_changed.emit()

    def _update_wires(self, node_id: int) -> None:
        """Redraw the wires to and from a node, after it moved or its ports did."""
        for wire in self.wire_items.values():
            if node_id in (wire.connection.src, wire.connection.dst):
                wire.update_path()
        self.edited.emit()

    def dragged_ports(self, port: PortItem) -> list[PortItem]:
        """The ports a wire dragged from `port` connects: dragging an output of one of several selected nodes
        drags that output of each of them, top to bottom; otherwise just `port`."""
        item = port.node_item
        if not (port.is_output and item.isSelected()):
            return [port]
        items = [i for i in self.selectedItems() if isinstance(i, NodeItem) and port.index < len(i.outputs)]
        items.sort(key=lambda i: (i.node.y, i.node.x, i.node.id))
        return [i.outputs[port.index] for i in items] if len(items) > 1 else [port]

    def show_targets(self, ports: list[PortItem]) -> None:
        """While wires are dragged from `ports`: enlarge the ports they can connect to, and dim the nodes they
        can't (other than the ones being dragged from). With no ports, put everything back."""
        sources = {port.node_item for port in ports}
        for item in self.node_items.values():
            ends = (item.outputs if not ports[0].is_output else item.inputs) if ports else []
            targets = [end for end in ends if self._can_join(ports, end)]
            for port in item.inputs + item.outputs:
                port.set_target(port in targets)
            item.setOpacity(1 if not ports or targets or item in sources else DIMMED_OPACITY)

    def _can_join(self, ports: list[PortItem], end: PortItem) -> bool:
        """Whether wires dragged from `ports` can be dropped on `end`: see connect_ports and connect_many."""
        if len(ports) > 1:
            node_id = end.node_item.node.id
            return any(self.graph.can_add_source(p.node_item.node.id, p.index, node_id) for p in ports)
        out, inp = (ports[0], end) if ports[0].is_output else (end, ports[0])
        return self.graph.can_connect(out.node_item.node.id, out.index, inp.node_item.node.id, inp.index)

    def connect_many(self, outputs: list[PortItem], target: PortItem) -> None:
        """Connect several outputs to a node whose inputs grow, as new inputs in order. Outputs already wired
        into it are skipped. Onto any other port, nothing is connected."""
        node = target.node_item.node
        if target.is_output or not node.type.growing:
            return
        for port in outputs:
            self.graph.add_source(port.node_item.node.id, port.index, node.id)
        self.sync_wires()
        self.edited.emit()
        self.commit()

    def connect_ports(self, a: PortItem, b: PortItem) -> None:
        if a.is_output == b.is_output:
            return
        out, inp = (a, b) if a.is_output else (b, a)
        self.graph.connect(out.node_item.node.id, out.index, inp.node_item.node.id, inp.index)
        self.sync_wires()
        self.edited.emit()
        self.commit()

    def delete_selected(self) -> None:
        for item in self.selectedItems():
            if isinstance(item, WireItem):
                self.graph.disconnect(item.connection)
            elif isinstance(item, NodeItem):
                self.graph.remove_node(item.node.id)
                del self.node_items[item.node.id]
                self.removeItem(item)
        self.sync_wires()
        self.nodes_changed.emit()
        self.edited.emit()
        self.commit()

    def select_all(self) -> None:
        for item in [*self.node_items.values(), *self.wire_items.values()]:
            item.setSelected(True)

    def has_selected_nodes(self) -> bool:
        return any(isinstance(item, NodeItem) for item in self.selectedItems())

    def _selected_ids(self) -> list[int]:
        return [item.node.id for item in self.selectedItems() if isinstance(item, NodeItem)]

    # --- Clipboard ---

    def copy(self) -> None:
        """Put the selected nodes, and the wires between them, on the clipboard."""
        ids = self._selected_ids()
        if not ids:
            return
        data = self.graph.fragment(ids)
        data["copy"] = uuid.uuid4().hex
        mime = QMimeData()
        mime.setData(CLIPBOARD_FORMAT, QByteArray(json.dumps(data, ensure_ascii=False).encode("utf-8")))
        QApplication.clipboard().setMimeData(mime)

    def cut(self) -> None:
        if self.has_selected_nodes():
            self.copy()
            self.delete_selected()

    def can_paste(self) -> bool:
        return clipboard_fragment() is not None

    def paste(self, pos: QPointF | None = None) -> None:
        """Paste the copied nodes with their top-left corner at `pos`. With no `pos`, one grid cell further on from
        where they were copied than the last paste of them."""
        found = clipboard_fragment()
        if not found:
            return
        piece, copy_id = found
        if pos is None:
            last_id, count = EditorScene._pasted
            count = count + 1 if last_id == copy_id else 1
            EditorScene._pasted = (copy_id, count)
            x, y = self._corner(piece)
            pos = QPointF(x + count * GRID, y + count * GRID)
        self._add_piece(piece, pos)

    def duplicate(self) -> None:
        """Copy the selected nodes, and the wires between them, one grid cell down and right of them."""
        ids = self._selected_ids()
        if ids:
            piece = load_fragment(self.graph.fragment(ids))
            x, y = self._corner(piece)
            self._add_piece(piece, QPointF(x + GRID, y + GRID))

    @staticmethod
    def _corner(piece: Graph) -> tuple[int, int]:
        """The top-left corner of a piece's nodes."""
        return min(n.x for n in piece.nodes.values()), min(n.y for n in piece.nodes.values())

    def _add_piece(self, piece: Graph, pos: QPointF) -> None:
        """Add copies of `piece`'s nodes and wires with their top-left corner at `pos`, and select them."""
        ids = set(self.graph.paste(piece, pos.x(), pos.y()))
        for node_id in ids:
            self._add_item(self.graph.nodes[node_id])
        self.sync_wires()
        self.clearSelection()
        for node_id in ids:
            self.node_items[node_id].setSelected(True)
        for connection, wire in self.wire_items.items():
            if connection.src in ids and connection.dst in ids:
                wire.setSelected(True)
        self.nodes_changed.emit()
        self.edited.emit()
        self.commit()

    # --- Undo ---

    def commit(self) -> None:
        """End the current undo step: everything changed since the last commit becomes one step."""
        state = self.graph.state()
        if state != self._committed:
            self._undo.append(self._committed)
            self._redo.clear()
            self._committed = state
            self.history_changed.emit()

    def can_undo(self) -> bool:
        return bool(self._undo) or self.graph.state() != self._committed

    def can_redo(self) -> bool:
        return bool(self._redo) and self.graph.state() == self._committed

    def undo(self) -> None:
        self.commit()
        if self._undo:
            self._redo.append(self._committed)
            self._go_to(self._undo.pop())

    def redo(self) -> None:
        self.commit()
        if self._redo:
            self._undo.append(self._committed)
            self._go_to(self._redo.pop())

    def _go_to(self, state: tuple) -> None:
        """Put the graph in an earlier or later state, then select and show what that changed."""
        before = self._committed
        self._committed = state
        self.graph.set_state(state)
        for item in [*self.node_items.values(), *self.wire_items.values()]:
            self.removeItem(item)
        self.node_items.clear()
        self.wire_items.clear()
        for node in self.graph.nodes.values():
            self._add_item(node)
        self.sync_wires()

        old_nodes, old_wires = set(before[0]), set(before[1])
        changed = [self.node_items[n[0]] for n in state[0] if n not in old_nodes]
        changed += [self.wire_items[Connection(*c)] for c in state[1] if c not in old_wires]
        for item in changed:
            item.setSelected(True)
        self.nodes_changed.emit()
        self.edited.emit()
        self.history_changed.emit()
        if changed:
            area = changed[0].sceneBoundingRect()
            for item in changed[1:]:
                area = area.united(item.sceneBoundingRect())
            self.reveal.emit(area)

    def sync_wires(self) -> None:
        """Make the wire items, and the ports of growing nodes, match the model's connections."""
        for connection in list(self.wire_items):
            if connection not in self.graph.connections:
                self.removeItem(self.wire_items.pop(connection))
        for node_id, item in self.node_items.items():
            if item.node.type.growing:
                item.set_ports(*self._ports(node_id))
        for connection in self.graph.connections:
            if connection not in self.wire_items:
                src = self.node_items[connection.src].outputs[connection.src_output]
                dst = self.node_items[connection.dst].inputs[connection.dst_input]
                wire = WireItem(connection, src, dst)
                self.addItem(wire)
                self.wire_items[connection] = wire


class CanvasControls(QWidget):
    """The "[Edit][Drag]  [−] 100% [+]" controls in the bottom-right corner of the canvas."""

    def __init__(self, view: "EditorView") -> None:
        super().__init__(view)
        self.edit_mode = self._button("cursor-arrow", strings.EDIT_MODE_TIP, lambda: view.set_mode(EDIT))
        self.drag_mode = self._button("hand", strings.DRAG_MODE_TIP, lambda: view.set_mode(DRAG))
        self.zoom_out = self._button("zoom-out", strings.ZOOM_OUT_TIP, view.zoom_out)
        self.reset = self._button(None, strings.RESET_ZOOM_TIP, view.reset_zoom, width=2 * CONTROL_SIZE)
        self.reset.setText(strings.ZOOM_PERCENT.format(percent=100))
        self.zoom_in = self._button("zoom-in", strings.ZOOM_IN_TIP, view.zoom_in)
        for button in (self.edit_mode, self.drag_mode):
            button.setCheckable(True)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self.edit_mode)
        layout.addWidget(self.drag_mode)
        layout.addSpacing(CONTROL_GROUP_GAP)

        # Zoom buttons form one segmented control: no gaps, single dividers, rounded outer corners only.
        zoom = QHBoxLayout()
        zoom.setSpacing(0)
        for button, segment in [(self.zoom_out, "first"), (self.reset, "middle"), (self.zoom_in, "last")]:
            button.setObjectName(f"segment_{segment}")
            zoom.addWidget(button)
        layout.addLayout(zoom)
        self.setStyleSheet(CONTROLS_STYLE)
        self.adjustSize()

    @staticmethod
    def _button(icon: str | None, tooltip: str, action, width: int = CONTROL_SIZE) -> QPushButton:
        button = QPushButton()
        if icon:
            box = CONTROL_SIZE - 2  # inside the 1px border
            button.setIcon(load_icon(icon, box))
            button.setIconSize(QSize(box, box))
        button.setToolTip(tooltip)
        button.setFixedSize(width, CONTROL_SIZE)
        button.setFocusPolicy(Qt.NoFocus)  # keep keyboard focus (e.g. Delete) on the canvas
        button.clicked.connect(action)
        return button

    def show_mode(self, mode: str) -> None:
        self.edit_mode.setChecked(mode == EDIT)
        self.drag_mode.setChecked(mode == DRAG)

    def show_zoom(self, index: int) -> None:
        self.reset.setText(strings.ZOOM_PERCENT.format(percent=round(ZOOM_LEVELS[index] * 100)))
        self.zoom_out.setEnabled(index > 0)
        self.zoom_in.setEnabled(index < len(ZOOM_LEVELS) - 1)


def build_button(view: "EditorView") -> QPushButton:
    """The "▶ Build" button in the bottom-left corner of the canvas."""
    button = QPushButton(strings.BUILD_BUTTON, view)
    button.setObjectName("build")
    font = button.font()
    font.setPointSizeF(font.pointSizeF() * BUILD_FONT_SCALE)
    button.setFont(font)
    box = ICON_SIZE + 4  # a little room between the icon and the text
    button.setIcon(load_icon("play-filled", box, BUILD_TEXT))
    button.setIconSize(QSize(box, box))
    button.setToolTip(strings.BUILD_TIP)
    button.setFixedHeight(BUILD_SIZE)
    button.setFocusPolicy(Qt.NoFocus)  # keep keyboard focus (e.g. Delete) on the canvas
    button.setStyleSheet(CONTROLS_STYLE)
    button.clicked.connect(view.build_requested)
    button.adjustSize()
    return button


class EditorView(QGraphicsView):
    """The canvas. Its keyboard shortcuts (zoom, V/H for the cursor modes) live on the main window's View menu."""

    scene_replaced = Signal()  # set_graph put a new EditorScene in the view
    zoom_changed = Signal(int)  # index into ZOOM_LEVELS
    mode_changed = Signal(str)  # the chosen cursor mode (EDIT or DRAG), not counting Space held down
    build_requested = Signal()  # the Build button was clicked
    # Files were dropped on the canvas or chosen with Add Inputs…: the paths, the scene point to add Inputs at,
    # and the Input a single dropped file landed on (or None).
    files_dropped = Signal(list, QPointF, object)

    def __init__(self, graph: Graph) -> None:
        scene = EditorScene(graph)
        super().__init__(scene)
        self._scene = scene  # keep a Python reference so the scene isn't garbage-collected
        self.setRenderHint(QPainter.Antialiasing)
        self.setFrameShape(QGraphicsView.NoFrame)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setTransformationAnchor(QGraphicsView.NoAnchor)  # _set_zoom keeps its own anchor point fixed

        # The scene point in the middle of the view, kept unrounded. Scroll positions are whole pixels, so
        # re-reading the center after every resize would drift by half a pixel each time on odd sizes.
        self._center = QPointF(0, 0)
        self._recentering = False  # True while the view moves for internal reasons (not a user pan)
        for bar in (self.horizontalScrollBar(), self.verticalScrollBar()):
            bar.valueChanged.connect(self._scrolled)
        self._watch_scene(scene)

        # Selection box, while one is being dragged: its corners in scene coordinates, how it changes the
        # selection, and the selection from before it.
        self._band_start: QPointF | None = None
        self._band_end = QPointF()
        self._band_mouse = QPointF()  # the mouse, in viewport coordinates
        self._band_mode = "replace"  # or "add" (Shift) or "toggle" (Ctrl)
        self._band_before: set[QGraphicsItem] = set()
        self._band_timer = QTimer(self)  # scrolls while the mouse is near or past the window edge
        self._band_timer.setInterval(BAND_SCROLL_INTERVAL)
        self._band_timer.timeout.connect(self._band_scroll)

        self._mode = EDIT
        self._space_held = False  # holding Space switches to Drag mode until released
        self._pan_from: QPointF | None = None
        self._pan_button = Qt.NoButton
        self._zoom_index = ZOOM_LEVELS.index(1.0)
        self._wheel_delta = 0  # touchpads scroll in small steps; add them up to whole notches

        self.controls = CanvasControls(self)
        self.controls.show_mode(EDIT)
        self.build_button = build_button(self)

    # --- Showing a different graph ---

    def set_graph(self, graph: Graph, view: ViewState) -> None:
        """Show `graph` in a fresh scene, at the given zoom and center."""
        self._leave_text_box()
        self._end_band()
        scene = EditorScene(graph)
        self._watch_scene(scene)
        self.setScene(scene)
        self._scene = scene
        self._center = QPointF(view.center_x, view.center_y)
        self._apply_zoom(min(range(len(ZOOM_LEVELS)), key=lambda i: abs(ZOOM_LEVELS[i] - view.zoom)))
        self.scene_replaced.emit()

    def _watch_scene(self, scene: EditorScene) -> None:
        scene.nodes_changed.connect(self.update_bounds)
        scene.reveal.connect(self._reveal)
        scene.files_chosen.connect(lambda paths, pos: self.files_dropped.emit(paths, pos, None))

    # --- Dropping files ---
    # Handled here rather than in the scene, which ignores drops while in drag mode.

    def _drop_target(self, paths: list[str], pos: QPoint) -> int | None:
        """The Input a drop at `pos` would set the file of: one is under it, and the drop is a single audio file."""
        if len(paths) != 1 or not is_audio_file(paths[0]):
            return None
        return self.scene().input_at(self.mapToScene(pos))

    def dragEnterEvent(self, event) -> None:
        if dropped_paths(event.mimeData()):
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        paths = dropped_paths(event.mimeData())
        if paths:
            self.scene().show_drop_target(self._drop_target(paths, event.position().toPoint()))
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self.scene().show_drop_target(None)

    def dropEvent(self, event) -> None:
        self.scene().show_drop_target(None)
        paths = dropped_paths(event.mimeData())
        if not paths:
            event.ignore()
            return
        event.setDropAction(Qt.CopyAction)
        event.accept()
        pos = event.position().toPoint()
        self.files_dropped.emit(paths, QPointF(self.mapToScene(pos)), self._drop_target(paths, pos))

    def _reveal(self, area: QRectF) -> None:
        """Center on `area` if none of it is on screen, without zooming."""
        visible = self.mapToScene(self.viewport().rect()).boundingRect()
        if not visible.intersects(area):
            self._recenter(area.center())

    def view_state(self) -> ViewState:
        return ViewState(ZOOM_LEVELS[self._zoom_index], self._center.x(), self._center.y())

    # --- View center and pan limits ---

    def _actual_center(self) -> QPointF:
        size = self.viewport().size()
        return self.viewportTransform().inverted()[0].map(QPointF(size.width() / 2, size.height() / 2))

    def _scrolled(self) -> None:
        if not self._recentering:
            self._center = self._actual_center()

    def _recenter(self, center: QPointF) -> None:
        """Put `center` in the middle of the view (as far as the pan limits allow) and remember it unrounded."""
        self._recentering = True
        try:
            super().centerOn(center)
        finally:
            self._recentering = False
        actual = self._actual_center()
        close = (actual - center).manhattanLength() * self.transform().m11() <= 1  # off only by rounding
        self._center = QPointF(center) if close else actual

    def update_bounds(self) -> None:
        """Limit panning so at least KEEP_VISIBLE screen px of the nodes' area always stays on screen (or of the
        origin, while there are no nodes)."""
        zoom = self.transform().m11()
        dx = (self.viewport().width() - KEEP_VISIBLE) / zoom
        dy = (self.viewport().height() - KEEP_VISIBLE) / zoom
        center = self._center
        self._recentering = True
        try:
            self.setSceneRect(self.scene().nodes_rect().adjusted(-dx, -dy, dx, dy))
        finally:
            self._recentering = False
        self._recenter(center)  # changing the scene rect would otherwise shift the view

    # --- Cursor modes ---

    def mode(self) -> str:
        return self._mode

    def set_mode(self, mode: str) -> None:
        self._mode = mode
        self._mode_changed()
        self.mode_changed.emit(mode)

    def _effective_mode(self) -> str:
        return DRAG if self._space_held else self._mode

    def _mode_changed(self) -> None:
        mode = self._effective_mode()
        if mode == DRAG:
            self._leave_text_box()
        self.controls.show_mode(mode)
        self._update_cursor()

    def _typing(self) -> bool:
        return isinstance(self.scene().focusItem(), QGraphicsProxyWidget)

    def _leave_text_box(self) -> None:
        if self._typing():
            self.scene().focusItem().clearFocus()

    def text_field(self) -> QLineEdit | None:
        """The Name box being typed in, if any."""
        item = self.scene().focusItem()
        if isinstance(item, QGraphicsProxyWidget) and isinstance(item.widget(), QLineEdit):
            return item.widget()
        return None

    def mouse_scene_pos(self) -> QPointF | None:
        """Where the mouse is on the canvas, or None if it isn't over the canvas (but e.g. over a menu)."""
        mouse = QCursor.pos()
        if QApplication.widgetAt(mouse) is not self.viewport():
            return None
        return self.mapToScene(self.viewport().mapFromGlobal(mouse))

    def _update_cursor(self) -> None:
        if self._pan_from is not None:
            self.viewport().setCursor(Qt.ClosedHandCursor)
        elif self._effective_mode() == DRAG:
            self.viewport().setCursor(Qt.OpenHandCursor)
        else:
            self.viewport().unsetCursor()

    def event(self, event) -> bool:
        # Tab and Shift+Tab move between node fields in reading order. The fields live in the scene, so the view
        # keeps keyboard focus and would otherwise use Qt's order: the order the nodes were added.
        if event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Tab, Qt.Key_Backtab):
            if not event.modifiers() & (Qt.ControlModifier | Qt.AltModifier):
                backwards = event.key() == Qt.Key_Backtab or event.modifiers() & Qt.ShiftModifier
                if self.scene().focus_next_field(not backwards):
                    return True
        return super().event(event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Space and not self._typing():
            if not event.isAutoRepeat():
                self._space_held = True
                self._mode_changed()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:
        if event.key() == Qt.Key_Space and self._space_held:
            if not event.isAutoRepeat():
                self._space_held = False
                self._mode_changed()
            return
        super().keyReleaseEvent(event)

    def focusOutEvent(self, event) -> None:
        if self._space_held:  # the Space release may go to another window
            self._space_held = False
            self._mode_changed()
        super().focusOutEvent(event)

    # --- Zoom ---

    def zoom_in(self) -> None:
        self._set_zoom(self._zoom_index + 1)

    def zoom_out(self) -> None:
        self._set_zoom(self._zoom_index - 1)

    def zoom_index(self) -> int:
        return self._zoom_index

    def zoom_to_fit(self) -> None:
        """Show all nodes, with FIT_MARGIN screen px around them, at the largest zoom step up to 100% that fits. With
        no nodes, show the origin at 100%."""
        rect = self.scene().nodes_rect()
        actual_size = ZOOM_LEVELS.index(1.0)
        index = actual_size
        if self.scene().node_items:
            width = self.viewport().width() - 2 * FIT_MARGIN
            height = self.viewport().height() - 2 * FIT_MARGIN
            while index > 0 and (rect.width() * ZOOM_LEVELS[index] > width
                                 or rect.height() * ZOOM_LEVELS[index] > height):
                index -= 1
        self._center = rect.center()
        self._apply_zoom(index)

    def reset_zoom(self) -> None:
        self._set_zoom(ZOOM_LEVELS.index(1.0))

    def _set_zoom(self, index: int, anchor: QPoint | None = None) -> None:
        """Zoom to ZOOM_LEVELS[index], keeping the scene point at `anchor` (default: view center) in place."""
        index = max(0, min(len(ZOOM_LEVELS) - 1, index))
        if index == self._zoom_index:
            return
        zoom = ZOOM_LEVELS[index]
        if anchor is not None:
            # Choose the new center so the scene point under `anchor` stays under it at the new zoom.
            size = self.viewport().size()
            offset = QPointF(anchor) - QPointF(size.width() / 2, size.height() / 2)  # screen px from the middle
            fixed_point = self._center + offset / self.transform().m11()
            self._center = fixed_point - offset / zoom
        self._apply_zoom(index)

    def _apply_zoom(self, index: int) -> None:
        """Set the zoom to ZOOM_LEVELS[index] around self._center."""
        self._zoom_index = index
        zoom = ZOOM_LEVELS[index]
        self._recentering = True
        try:
            self.setTransform(QTransform.fromScale(zoom, zoom))
        finally:
            self._recentering = False
        self.update_bounds()  # the limits depend on how much fits on screen; also recenters on self._center
        self.controls.show_zoom(index)
        self.zoom_changed.emit(index)

    def wheelEvent(self, event) -> None:
        if self._open_list_at(event.position().toPoint()):  # scroll the dropdown's opened list rather than zoom
            self._wheel_scene(event)
            event.accept()
            return
        self._wheel_delta += event.angleDelta().y()
        steps = int(self._wheel_delta / WHEEL_NOTCH)  # rounds toward zero, so partial notches carry over
        self._wheel_delta -= steps * WHEEL_NOTCH
        if steps:
            self._set_zoom(self._zoom_index + steps, anchor=event.position().toPoint())

    def _wheel_scene(self, event: QWheelEvent) -> None:
        """Hand a wheel event to the item under it, as QGraphicsView does, but never on to the view's own scroll bars
        when the item doesn't take it. The scene finds the opened list itself: a Python reference to the list can
        outlive it (PySide may hand back a deleted dropdown's list)."""
        delta = event.angleDelta()
        horizontal = abs(delta.x()) > abs(delta.y())
        scene_event = QGraphicsSceneWheelEvent(QEvent.GraphicsSceneWheel)
        scene_event.setScenePos(self.mapToScene(event.position().toPoint()))
        scene_event.setScreenPos(event.globalPosition().toPoint())
        scene_event.setButtons(event.buttons())
        scene_event.setModifiers(event.modifiers())
        scene_event.setDelta(delta.x() if horizontal else delta.y())
        scene_event.setPixelDelta(event.pixelDelta())
        scene_event.setPhase(event.phase())
        scene_event.setInverted(event.inverted())
        scene_event.setOrientation(Qt.Horizontal if horizontal else Qt.Vertical)
        scene_event.setAccepted(False)
        QApplication.sendEvent(self.scene(), scene_event)

    def _open_list_at(self, pos: QPoint) -> bool:
        """Whether viewport point `pos` is over an opened dropdown list. Qt embeds it in the scene as a popup window
        of its own."""
        for item in self.items(pos):
            widget = item.widget() if isinstance(item, QGraphicsProxyWidget) else None
            if widget is not None and widget.windowType() == Qt.Popup:
                return True
        return False

    def resizeEvent(self, event) -> None:
        self._recentering = True
        try:
            super().resizeEvent(event)
        finally:
            self._recentering = False
        self.update_bounds()  # also keeps the same spot in the middle while the window resizes
        self.controls.move(
            self.width() - self.controls.width() - CONTROLS_MARGIN,
            self.height() - self.controls.height() - CONTROLS_MARGIN,
        )
        self.build_button.move(CONTROLS_MARGIN, self.height() - self.build_button.height() - CONTROLS_MARGIN)

    # --- Mouse: middle-drag always pans; in Drag mode left-drag pans and nothing in the scene can be clicked. In
    # Edit mode, left-dragging from empty canvas draws a selection box. ---

    def mousePressEvent(self, event) -> None:
        dragging = self._effective_mode() == DRAG
        if event.button() == Qt.MiddleButton or (dragging and event.button() == Qt.LeftButton):
            self._pan_from = event.position()
            self._pan_button = event.button()
            self._update_cursor()
        elif self._on_empty_canvas(event):
            self._start_band(event)
        elif not dragging:
            super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if self._effective_mode() == DRAG or self._on_empty_canvas(event):
            self.mousePressEvent(event)  # a quick second click should start another pan or box, not edit anything
        else:
            super().mouseDoubleClickEvent(event)

    def _on_empty_canvas(self, event) -> bool:
        """True for a left click in Edit mode that isn't on a node or wire."""
        return (
            event.button() == Qt.LeftButton
            and self._effective_mode() == EDIT
            and self.itemAt(event.position().toPoint()) is None
        )

    def _start_band(self, event) -> None:
        self._leave_text_box()
        modifiers = event.modifiers()
        if modifiers & Qt.ShiftModifier:
            self._band_mode = "add"
        elif modifiers & Qt.ControlModifier:
            self._band_mode = "toggle"
        else:
            self._band_mode = "replace"
        self._band_before = set(self.scene().selectedItems())
        self._band_mouse = event.position()
        self._band_start = self.mapToScene(event.position().toPoint())
        self._update_band()
        self._band_timer.start()

    def _update_band(self) -> None:
        """Select what the box touches, combined with the selection from before it as the box's mode says."""
        self._band_end = self.mapToScene(self._band_mouse.toPoint())
        box = QRectF(self._band_start, self._band_end).normalized()
        scene = self.scene()
        hits = set()
        if box.width() or box.height():
            hits = {item.topLevelItem() for item in scene.items(box, Qt.IntersectsItemShape)}
        if self._band_mode == "add":
            chosen = self._band_before | hits
        elif self._band_mode == "toggle":
            chosen = self._band_before ^ hits
        else:
            chosen = hits
        for item in [*scene.node_items.values(), *scene.wire_items.values()]:
            item.setSelected(item in chosen)
        self.viewport().update()

    def _band_scroll(self) -> None:
        """While the mouse is near or past an edge of the window, scroll that way, faster the further out it is."""
        rect = self.viewport().rect()
        x, y = self._band_mouse.x(), self._band_mouse.y()

        def step(position: float, size: int) -> int:
            if position < BAND_SCROLL_MARGIN:
                distance = position - BAND_SCROLL_MARGIN
            elif position > size - BAND_SCROLL_MARGIN:
                distance = position - (size - BAND_SCROLL_MARGIN)
            else:
                return 0
            return max(-BAND_SCROLL_MAX, min(BAND_SCROLL_MAX, round(distance / 2)))

        moved = False
        for bar, delta in ((self.horizontalScrollBar(), step(x, rect.width())),
                           (self.verticalScrollBar(), step(y, rect.height()))):
            if delta:
                before = bar.value()
                bar.setValue(before + delta)
                moved |= bar.value() != before
        if moved:
            self._update_band()

    def _end_band(self) -> None:
        if self._band_start is not None:
            self._band_start = None
            self._band_before = set()
            self._band_timer.stop()
            self.viewport().update()

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        if not self.scene().node_items:
            # How to get started, floating in the middle of the view: it doesn't pan or zoom with the canvas.
            painter.save()
            painter.resetTransform()
            painter.setPen(PLACEHOLDER_TEXT)
            painter.setFont(QApplication.font())
            painter.drawText(self.viewport().rect(), Qt.AlignCenter, strings.EMPTY_HINT)
            painter.restore()
        if self._band_start is None:
            return
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, False)  # a crisp 1px line
        pen = QPen(SELECTED, 1)
        pen.setCosmetic(True)  # 1 screen px at any zoom
        fill = QColor(SELECTED)
        fill.setAlpha(BAND_FILL_ALPHA)
        painter.setPen(pen)
        painter.setBrush(fill)
        painter.drawRect(QRectF(self._band_start, self._band_end).normalized())
        painter.restore()

    def mouseMoveEvent(self, event) -> None:
        if self._band_start is not None:
            self._band_mouse = event.position()
            self._update_band()
        elif self._pan_from is not None:
            delta = event.position() - self._pan_from
            self._pan_from = event.position()
            h, v = self.horizontalScrollBar(), self.verticalScrollBar()
            h.setValue(h.value() - round(delta.x()))
            v.setValue(v.value() - round(delta.y()))
        elif self._effective_mode() == EDIT:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._band_start is not None:
            if event.button() == Qt.LeftButton:
                self._end_band()
        elif self._pan_from is not None and event.button() == self._pan_button:
            self._pan_from = None
            self._update_cursor()
        elif self._effective_mode() == EDIT:
            super().mouseReleaseEvent(event)


