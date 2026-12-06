"""The controls in the corners of the canvas: cursor mode, zoom and Build."""

from typing import TYPE_CHECKING

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget

from strings import canvas_text
from theme import BUILD_TEXT, CONTROLS_STYLE, ICON_SIZE, load_icon

if TYPE_CHECKING:
    from canvas.view.view import EditorView

ZOOM_LEVELS = (0.25, 0.33, 0.5, 0.67, 0.75, 0.9, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0)
# Height of the corner controls, and width of their icon buttons. Odd on purpose: inside the 1px border
# that leaves 27px, so icons whose ink is an odd number of pixels across (most of them) center exactly.
CONTROL_SIZE = 29
BUILD_SIZE = 37  # height of the Build button, bigger than the other corner controls; odd for the same reason
BUILD_FONT_SCALE = 1.15  # the Build button's text, relative to the app font
CONTROL_GROUP_GAP = 8  # extra space between the mode buttons and the zoom buttons

# Cursor modes
EDIT = "edit"  # click, move, connect and type
DRAG = "drag"  # left-drag pans the canvas; nothing in the scene can be clicked


class CanvasControls(QWidget):
    """The "[Edit][Drag]  [−] 100% [+]" controls in the bottom-right corner of the canvas."""

    def __init__(self, view: "EditorView") -> None:
        super().__init__(view)
        self.edit_mode = self._button("cursor-arrow", canvas_text.EDIT_MODE_TIP, lambda: view.set_mode(EDIT))
        self.drag_mode = self._button("hand", canvas_text.DRAG_MODE_TIP, lambda: view.set_mode(DRAG))
        self.zoom_out = self._button("zoom-out", canvas_text.ZOOM_OUT_TIP, view.zoom_out)
        self.reset = self._button(None, canvas_text.RESET_ZOOM_TIP, view.reset_zoom, width=2 * CONTROL_SIZE)
        self.reset.setText(canvas_text.ZOOM_PERCENT.format(percent=100))
        self.zoom_in = self._button("zoom-in", canvas_text.ZOOM_IN_TIP, view.zoom_in)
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
        self.reset.setText(canvas_text.ZOOM_PERCENT.format(percent=round(ZOOM_LEVELS[index] * 100)))
        self.zoom_out.setEnabled(index > 0)
        self.zoom_in.setEnabled(index < len(ZOOM_LEVELS) - 1)


def build_button(view: "EditorView") -> QPushButton:
    """The "▶ Build" button in the bottom-left corner of the canvas."""
    button = QPushButton(canvas_text.BUILD_BUTTON, view)
    button.setObjectName("build")
    font = button.font()
    font.setPointSizeF(font.pointSizeF() * BUILD_FONT_SCALE)
    button.setFont(font)
    box = ICON_SIZE + 4  # a little room between the icon and the text
    button.setIcon(load_icon("play-filled", box, BUILD_TEXT))
    button.setIconSize(QSize(box, box))
    button.setToolTip(canvas_text.BUILD_TIP)
    button.setFixedHeight(BUILD_SIZE)
    button.setFocusPolicy(Qt.NoFocus)  # keep keyboard focus (e.g. Delete) on the canvas
    button.setStyleSheet(CONTROLS_STYLE)
    button.clicked.connect(view.build_requested)
    button.adjustSize()
    return button
