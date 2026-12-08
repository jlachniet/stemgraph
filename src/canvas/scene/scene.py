"""The graph's items on the canvas, and the edits made to them."""


from PySide6.QtCore import QLineF, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QGraphicsProxyWidget, QGraphicsScene

from building import names
from canvas.node.item import NodeItem
from canvas.scene.clipboard import SceneClipboard
from canvas.scene.inputs import SceneInputs
from canvas.scene.mapping import SceneMapping
from canvas.scene.menus import SceneMenus
from canvas.scene.mvsep_edits import MvsepEdits
from canvas.scene.undo import SceneUndo
from canvas.scene.wiring import SceneWires
from canvas.wires import WireItem
from document.field_values import AUTO_HIDES, SHOWN_ON, TOGGLES
from document.graph import GRID, Graph
from document.node import Connection, Node
from document.timelines import all_known_aligned
from mvsep.api.catalog import catalog
from theme import BACKGROUND, GRID_LINE

FIELD_SCROLL_MARGIN = 2 * GRID  # Tab scrolls a field at least this far inside the view


class EditorScene(SceneInputs, SceneMapping, SceneWires, SceneMenus, MvsepEdits, SceneUndo, SceneClipboard,
                  QGraphicsScene):
    """The graph's items, and the edits made to them. Each finished edit calls `commit` (see SceneUndo)."""

    nodes_changed = Signal()  # a node was added, moved or removed
    edited = Signal()  # the user changed the graph (it may have changed back to how it was)
    history_changed = Signal()  # an undo step was added, undone or redone
    reveal = Signal(QRectF)  # undo or redo changed this area; show it if it's off-screen
    files_chosen = Signal(list, QPointF)  # Add Inputs… chose these files, to add at this scene point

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
        self.edited.connect(self.update_derived)
        self.update_derived()
        catalog().changed.connect(self._catalog_changed)

    def update_derived(self) -> None:
        """Refresh what depends on the rest of the graph: what blank Name boxes show, the tips naming what feeds
        each per-input output, and what Auto alignment stands for. An Input's name depends on its file; an Output's
        on its wiring, the names upstream, and the other Outputs."""
        for node in self.graph.nodes.values():
            if node.type_key == "input":
                self.node_items[node.id].show_default_name(names.input_name(node))
            elif node.type_key == "match_stems":
                self.node_items[node.id].show_auto_alignment(all_known_aligned(self.graph, node.id))
            self.node_items[node.id].show_output_tips(names.per_input_sources(self.graph, node.id))
        for node_id, name in names.output_names(self.graph).items():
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

    def delete_selected(self) -> None:
        selected = self.selectedItems()
        nodes = [item for item in selected if isinstance(item, NodeItem)]
        self.graph.remove([item.node.id for item in nodes], [item.connection for item in selected
                                                              if isinstance(item, WireItem)])
        for item in nodes:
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

    def can_delete(self) -> bool:
        """Whether nodes or wires are selected: picked output ports aren't deleted."""
        return any(isinstance(item, (NodeItem, WireItem)) for item in self.selectedItems())

    def _selected_ids(self) -> list[int]:
        return [item.node.id for item in self.selectedItems() if isinstance(item, NodeItem)]
