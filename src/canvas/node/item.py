"""A node on the canvas: its title, fields and ports."""


from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QGraphicsItem, QGraphicsProxyWidget, QGraphicsRectItem, QWidget

from canvas.node.fields import CAPTION_GAP
from canvas.node.mvsep_fields import MvsepFields
from canvas.node.output_tips import OutputTips
from canvas.node.widgets import FieldWidgets
from canvas.wires import PortItem, ShiftSelects
from document.field_values import CHOICES, HIDDEN_FIELDS, TOGGLES, is_checked, is_suboption
from document.graph import GRID, snap
from document.node import Node
from strings import node_text
from theme import (
    CATEGORY_COLORS,
    NODE_BODY,
    NODE_BORDER,
    NODE_CATEGORIES,
    NODE_TITLE,
    PAID_TAG,
    PLACEHOLDER_TEXT,
    PORT,
    SELECTED,
    TEXT,
)

CATEGORY_STRIP = 2  # px tall
TITLE_TEXT_DROP = CATEGORY_STRIP / 2
OUTLINE_WIDTH = 2  # a node's border, half of it inside the node
FIELD_CAPTIONS = {
    "name": node_text.NAME_CAPTION,
    "algorithm": node_text.ALGORITHM_CAPTION,
    "channels": node_text.CHANNELS_CAPTION,
    "left": node_text.LEFT_CAPTION,
    "right": node_text.RIGHT_CAPTION,
    "gain": node_text.GAIN_CAPTION,
    "pan": node_text.PAN_CAPTION,
    "alignment": node_text.ALGORITHM_CAPTION,
    "precision": node_text.PRECISION_CAPTION,
    "drift": node_text.DRIFT_CAPTION,
    "polarity": node_text.POLARITY_CAPTION,
}


class NodeItem(FieldWidgets, MvsepFields, OutputTips, ShiftSelects, QGraphicsItem):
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
        self.captions: dict[str, str] = dict(FIELD_CAPTIONS)  # an MVSEP node's come from its model
        self.mvsep_rows: list[str] = []  # an MVSEP node's fields, top to bottom
        self._mvsep_widgets: list[tuple[str, QWidget]] = []  # them, as made, before the node's width is known
        self._help_url: str | None = None  # the model row's help button's page, if it has one ("": greyed out)
        self.suboptions: set[str] = set()  # the fields indented under the one that shows or hides them
        if node.type_key == "mvsep":
            self._add_mvsep_fields()
        else:
            for name in node.type.fields:
                if name in HIDDEN_FIELDS:
                    continue
                if is_suboption(node.type.fields, name):
                    self.suboptions.add(name)
                self._add_field(name)
        self._place_fields()
        self.title_tip = self._add_title_tip()
        self.inputs: list[PortItem] = []
        self.outputs: list[PortItem] = []
        self.output_labels: tuple[str, ...] = ()
        self.output_rows: list[int] = []  # the port row of each output
        self.set_ports(input_count, output_labels, output_rows)

    def _add_title_tip(self) -> QGraphicsRectItem:
        """An invisible item over the title bar that says what the node does when hovered over. It takes no clicks,
        so they reach the node."""
        tip = QGraphicsRectItem(0, 0, self.width, GRID, self)
        tip.setPen(Qt.NoPen)
        tip.setAcceptedMouseButtons(Qt.NoButton)
        tip.setToolTip(self.node.type.tip)
        return tip

    def _shown(self) -> tuple[str, ...]:
        """The fields shown, top to bottom."""
        return tuple(self.mvsep_rows) if self.node.type_key == "mvsep" else self.node.shown_fields()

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
                    widget.setChecked(is_checked(name, self.node.values.get(name, "")))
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
        for port, row in zip(self.outputs, self.output_rows, strict=True):
            port.set_open(self.node.type.empty_input_output and row == count - 1)  # beside the empty input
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

        title_text = title.translated(0, TITLE_TEXT_DROP)  # centred below the category strip, not in the whole bar
        painter.setPen(TEXT)
        painter.save()
        title_font = painter.font()
        title_font.setWeight(QFont.Bold)
        painter.setFont(title_font)
        painter.drawText(title_text.adjusted(8, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, self.node.type.title)
        painter.restore()
        if self.node.type_key == "mvsep":  # running it costs money
            painter.setPen(PAID_TAG)
            painter.drawText(title_text.adjusted(0, 0, -8, 0), Qt.AlignRight | Qt.AlignVCenter, node_text.PAID_TAG)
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
                painter.drawText(label, Qt.AlignLeft | Qt.AlignVCenter, node_text.ADD_INPUT)
                painter.setPen(TEXT)
            else:
                painter.drawText(label, Qt.AlignLeft | Qt.AlignVCenter, name)
        for port, name, row in zip(self.outputs, self.output_labels, self.output_rows, strict=True):
            # Where no input shares the row, a long output name can take the whole width.
            left = self.width / 2 if row < len(self.inputs) else 10
            label = QRectF(left, GRID * (top + row), self.width - 10 - left, GRID)
            text = metrics.elidedText(name, Qt.ElideRight, int(label.width()))
            painter.setPen(PLACEHOLDER_TEXT if port.is_open else TEXT)  # greyed out until its input is connected
            painter.drawText(label, Qt.AlignRight | Qt.AlignVCenter, text)
        painter.setPen(TEXT)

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
