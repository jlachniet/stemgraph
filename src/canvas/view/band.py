"""For EditorView: the selection box dragged from empty canvas."""

from PySide6.QtCore import QRectF, Qt

from canvas.wires import PortItem
from document.graph import GRID

BAND_SCROLL_MARGIN = GRID  # screen px from the window edge where dragging a selection box starts scrolling
BAND_SCROLL_MAX = 40  # fastest selection-box scrolling, in screen px per tick


class BandSelection:
    """For EditorView: the selection box dragged from empty canvas."""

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
        """Select what the box touches, combined with the selection from before it as the box's mode says. A box
        around output ports that doesn't reach into their nodes picks just the ports (see _band_hits)."""
        self._band_end = self.mapToScene(self._band_mouse.toPoint())
        box = QRectF(self._band_start, self._band_end).normalized()
        scene = self.scene()
        hits = self._band_hits(box) if box.width() or box.height() else set()
        if self._band_mode == "add":
            chosen = self._band_before | hits
        elif self._band_mode == "toggle":
            chosen = self._band_before ^ hits
        else:
            chosen = hits
        for item in [*scene.node_items.values(), *scene.wire_items.values(), *scene.output_ports()]:
            item.setSelected(item in chosen)
        self.viewport().update()

    def _band_hits(self, box: QRectF) -> set:
        """What a selection box touches: the pickable output ports in it, if it doesn't reach a node's inner part
        (all but a grid cell at each side, where its ports are); otherwise the nodes and wires it touches."""
        scene = self.scene()
        touched = scene.items(box, Qt.IntersectsItemShape)
        ports = {item for item in touched if isinstance(item, PortItem) and item.flags() & PortItem.ItemIsSelectable}
        inner = [item.sceneBoundingRect().adjusted(GRID, 0, -GRID, 0) for item in scene.node_items.values()]
        if ports and not any(box.intersects(rect) for rect in inner):
            return ports
        return {item.topLevelItem() for item in touched}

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
