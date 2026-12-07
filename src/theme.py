"""Colors, style sheets and icons."""

from PySide6.QtCore import QByteArray, QPoint, QRect, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from assets import ASSET_DIR

ICON_DIR = ASSET_DIR / "icons"  # Radix Icons, MIT (see docs/design.md)
ICON_SIZE = 15  # Radix Icons are drawn on a 15px grid; render them 1:1 so they stay crisp
CONTROL_RADIUS = 5  # corner rounding of the corner controls (node text boxes use 3px)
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
PAID_TAG = QColor("#e796f3")     # plum-11, the Paid tag on an MVSEP node: amber would clash with its purple strip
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
    "align": "line_up", "level_match": "line_up", "eq_match": "line_up", "dynamics_match": "line_up",
    "mastering_match": "line_up",
    "mix": "mix", "gain": "mix", "pan": "mix", "invert": "mix", "map_channels": "mix",
}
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
