"""For EditorView: zoom steps, the view's center and how far it can pan."""

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QTransform, QWheelEvent
from PySide6.QtWidgets import QApplication, QGraphicsProxyWidget, QGraphicsSceneWheelEvent

from canvas.view.controls import ZOOM_LEVELS
from document.graph import GRID

WHEEL_NOTCH = 120  # angleDelta of one mouse-wheel notch
KEEP_VISIBLE = 2 * GRID  # screen px of the graph that panning always leaves on screen
FIT_MARGIN = GRID  # screen px "Zoom to Fit" leaves between the nodes and the window edges


class ZoomAndPan:
    """For EditorView: zoom steps, the view's center and how far it can pan."""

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
