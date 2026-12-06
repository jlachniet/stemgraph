"""Ports and the wires between them."""

from typing import TYPE_CHECKING

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPainterPathStroker, QPen
from PySide6.QtWidgets import QGraphicsEllipseItem, QGraphicsItem, QGraphicsPathItem

from document.graph import GRID
from document.node import Connection
from theme import NODE_BODY, NODE_BORDER, PORT, SELECTED, TARGET_PORT, WIRE

if TYPE_CHECKING:
    from canvas.node.item import NodeItem

PORT_RADIUS = 6
OPEN_PORT_WIDTH = 2  # the ring of a growing node's empty input
TARGET_PORT_SCALE = 1.25  # while a wire is dragged, the ports it can connect to grow by this much
TARGET_PORT_MS = 100  # how long they take to grow (and change colour) or go back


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
        """Draw the port as a filled dot, or, for the empty input a growing node keeps for adding more and the output
        beside it (see NodeType.empty_input_output), a ring."""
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
