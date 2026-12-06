"""The canvas: the view of the graph's scene, with its cursor modes, panning and corner controls."""

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QPainter, QPen
from PySide6.QtWidgets import QApplication, QGraphicsItem, QGraphicsProxyWidget, QGraphicsView, QLineEdit

from canvas.scene.scene import EditorScene
from canvas.view.band import BandSelection
from canvas.view.controls import DRAG, EDIT, ZOOM_LEVELS, CanvasControls, build_button
from canvas.view.drop import FileDrops
from canvas.view.modes import CursorModes
from canvas.view.zoom import ZoomAndPan
from document.graph import Graph
from document.project import ViewState
from strings import node_text
from theme import PLACEHOLDER_TEXT, SELECTED

CONTROLS_MARGIN = 12  # gap between the corner controls and the window edge
BAND_FILL_ALPHA = 38  # selection box fill: the selection colour at about 15% opacity
BAND_SCROLL_INTERVAL = 16  # ms between selection-box scrolling ticks


class EditorView(CursorModes, BandSelection, ZoomAndPan, FileDrops, QGraphicsView):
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

    def _reveal(self, area: QRectF) -> None:
        """Center on `area` if none of it is on screen, without zooming."""
        visible = self.mapToScene(self.viewport().rect()).boundingRect()
        if not visible.intersects(area):
            self._recenter(area.center())

    def view_state(self) -> ViewState:
        return ViewState(ZOOM_LEVELS[self._zoom_index], self._center.x(), self._center.y())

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

    def event(self, event) -> bool:
        # Tab and Shift+Tab move between node fields in reading order. The fields live in the scene, so the view
        # keeps keyboard focus and would otherwise use Qt's order: the order the nodes were added.
        if event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Tab, Qt.Key_Backtab):
            if not event.modifiers() & (Qt.ControlModifier | Qt.AltModifier):
                backwards = event.key() == Qt.Key_Backtab or event.modifiers() & Qt.ShiftModifier
                if self.scene().focus_next_field(not backwards):
                    return True
        return super().event(event)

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

    # Middle-drag always pans. In Drag mode left-drag pans and nothing in the scene can be clicked; in Edit mode,
    # left-dragging from empty canvas draws a selection box.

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

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:
        if not self.scene().node_items:
            # How to get started, floating in the middle of the view: it doesn't pan or zoom with the canvas.
            painter.save()
            painter.resetTransform()
            painter.setPen(PLACEHOLDER_TEXT)
            painter.setFont(QApplication.font())
            painter.drawText(self.viewport().rect(), Qt.AlignCenter, node_text.EMPTY_HINT)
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
