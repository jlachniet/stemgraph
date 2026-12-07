"""For EditorScene: mapping outputs to new nodes of a type, as NodeType.map_input says."""

from PySide6.QtCore import QPointF, QRectF

from canvas.node.item import NodeItem
from canvas.wires import PortItem
from document.graph import GRID, snap
from document.node_types import NODE_TYPES

OUTPUT_GAP = 3 * GRID  # from a node's right edge to the nodes mapped from it: room for the wires to bend
# How close a new node may come to another node: one empty cell between them. Less than a cell, since node items'
# bounding rects stick out a pixel past the node.
CLEARANCE = GRID - 2


def port_order(port: PortItem) -> tuple:
    """Sorts output ports by node, top to bottom then left to right, then by port row."""
    node = port.node_item.node
    return node.y, node.x, node.id, port.node_item.output_rows[port.index]


class SceneMapping:
    """For EditorScene: mapping outputs to new nodes of a type, as NodeType.map_input says."""

    def picked_ports(self) -> list[PortItem]:
        """The selected output ports, in port_order."""
        return sorted((item for item in self.selectedItems() if isinstance(item, PortItem)), key=port_order)

    def output_ports(self) -> list[PortItem]:
        return [port for item in self.node_items.values() for port in item.outputs]

    def selected_sources(self) -> list[tuple[int, int]]:
        """What Map to maps, as (node id, output): the picked output ports or, if none, the outputs of the selected
        nodes, in port_order. The output beside an Align's empty input isn't one, as nothing comes out of it yet."""
        ports = self.picked_ports() or sorted(
            (port for item in self.selectedItems() if isinstance(item, NodeItem)
             for port in item.outputs if not port.is_open), key=port_order)
        return [(port.node_item.node.id, port.index) for port in ports]

    def mappable(self, type_key: str, sources: list[tuple[int, int]]) -> list[tuple[int, int]]:
        """The sources that mapping to `type_key` would wire. A type without outputs (an Output) is where things
        end up, so a source already wired to one isn't mapped to another."""
        if NODE_TYPES[type_key].has_outputs:
            return list(sources)
        graph = self.graph
        taken = {(c.src, c.src_output) for c in graph.connections if graph.nodes[c.dst].type_key == type_key}
        return [source for source in sources if source not in taken]

    def map_to(self, type_key: str, sources: list[tuple[int, int]] | None = None, at: QPointF | None = None,
               all_in_one: bool = False) -> None:
        """Wire the mappable `sources` (by default selected_sources) to new nodes of `type_key`, and select the new
        nodes. One undo step.

        Each source gets a node of its own, or with `all_in_one`, for a type whose inputs grow, one node takes them
        all. The new nodes go to the right of the sources, or at `at`, each one's input level with its first
        source if there's room, or else lower, below anything in the way."""
        if all_in_one and not NODE_TYPES[type_key].growing:
            raise ValueError(f"{type_key!r} nodes take one input each")
        sources = self.mappable(type_key, self.selected_sources() if sources is None else sources)
        if not sources:
            return
        self.clearSelection()
        if all_in_one:
            new = [self._map_into_one(type_key, sources, at)]
        else:
            new = self._map_into_each(type_key, sources, at)
        self.sync_wires()
        for item in new:
            item.setSelected(True)
        self.nodes_changed.emit()
        self.edited.emit()
        self.commit()

    def _map_into_one(self, type_key: str, sources: list[tuple[int, int]], at: QPointF | None) -> NodeItem:
        """A new node of a type whose inputs grow, with each source wired to the next of them."""
        item = self._new_item(type_key)
        for node_id, output in sources:
            self.graph.add_source(node_id, output, item.node.id)
        self.sync_wires()  # the node grows its inputs, so its height is known before it's placed
        if at is None:
            x = max(self.node_items[node_id].x() + self.node_items[node_id].width for node_id, _ in sources)
            at = QPointF(x + OUTPUT_GAP, self._level_top(item, *sources[0]))
        self._place(item, at.x(), at.y())
        return item

    def _map_into_each(self, type_key: str, sources: list[tuple[int, int]], at: QPointF | None) -> list[NodeItem]:
        """A new node for each source, wired to its map_input. Those from one source node go in a column to its
        right, or all of them in one column at `at`."""
        map_input = NODE_TYPES[type_key].map_input
        lowest: dict[int | None, float] = {}  # by column, the top of the highest place left in it
        items = []
        for node_id, output in sources:
            item = self._new_item(type_key)
            if at is None:
                column, source = node_id, self.node_items[node_id]
                x, top = source.x() + source.width + OUTPUT_GAP, self._level_top(item, node_id, output)
            else:
                column, x, top = None, at.x(), at.y()
            self._place(item, x, max(top, lowest.get(column, top)))
            lowest[column] = item.y() + item.rect.height() + GRID
            self.graph.connect(node_id, output, item.node.id, map_input)
            items.append(item)
        return items

    def _new_item(self, type_key: str) -> NodeItem:
        node = self.graph.add_node(type_key, 0, 0)
        self._add_item(node)
        return self.node_items[node.id]

    def _level_top(self, item: NodeItem, node_id: int, output: int) -> float:
        """Where `item`'s top goes for its first mapped input to be level with a node's output."""
        source_port = self.node_items[node_id].outputs[output]
        return source_port.scenePos().y() - item.inputs[item.node.type.map_input].pos().y()

    def _place(self, item: NodeItem, x: float, top: float) -> None:
        """Move `item` to `x` and the highest top edge at or below `top` that keeps CLEARANCE from every other
        node."""
        x, top = snap(x), snap(top)
        others = [other.sceneBoundingRect() for other in self.node_items.values() if other is not item]
        while True:
            rect = QRectF(x, top, item.rect.width(), item.rect.height())
            rect.adjust(-CLEARANCE, -CLEARANCE, CLEARANCE, CLEARANCE)
            blocking = [other for other in others if rect.intersects(other)]
            if not blocking:
                break
            top = max(other.bottom() for other in blocking) + CLEARANCE + 1
        item.setPos(x, top)
