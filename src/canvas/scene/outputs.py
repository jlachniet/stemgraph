"""For EditorScene: adding an Output for each output of the selected nodes."""

from PySide6.QtCore import QRectF

from canvas.node.item import NodeItem
from document.graph import GRID

OUTPUT_GAP = 3 * GRID  # from a node's right edge to the Outputs added for it: room for the wires to bend
# How close a new Output may come to another node: one empty cell between them. Less than a cell, since node
# items' bounding rects stick out a pixel past the node.
CLEARANCE = GRID - 2


class SceneOutputs:
    """For EditorScene: adding an Output for each output of the selected nodes."""

    def unmapped_outputs(self) -> list[tuple[int, int]]:
        """The outputs of the selected nodes that aren't wired to an Output, as (node id, output): nodes top to
        bottom then left to right, each one's outputs top to bottom. The output beside an Align's empty input
        isn't one, as nothing comes out of it yet."""
        graph = self.graph
        mapped = {(c.src, c.src_output) for c in graph.connections if graph.nodes[c.dst].type_key == "output"}
        items = sorted((i for i in self.selectedItems() if isinstance(i, NodeItem)),
                       key=lambda i: (i.node.y, i.node.x, i.node.id))
        found = []
        for item in items:
            node_id = item.node.id
            for output in sorted(range(len(item.outputs)), key=lambda o, i=item: i.output_rows[o]):
                if (node_id, output) not in mapped and not item.outputs[output].is_open:
                    found.append((node_id, output))
        return found

    def add_outputs(self) -> None:
        """Add an Output wired to each of unmapped_outputs, and select the new Outputs. One undo step.

        Each node's new Outputs go in a column to its right, top to bottom. Each one is level with the output it's
        wired to if there's room, or else lower, below anything in the way."""
        found = self.unmapped_outputs()
        if not found:
            return
        self.clearSelection()
        lowest: dict[int, float] = {}  # by source node, the top of the highest place left for its next Output
        for node_id, output in found:
            source = self.node_items[node_id]
            node = self.graph.add_node("output", source.x() + source.width + OUTPUT_GAP, source.y())
            self._add_item(node)
            item = self.node_items[node.id]
            rows_up = item.first_port_row - (source.first_port_row + source.output_rows[output])
            top = max(source.y() - rows_up * GRID, lowest.get(node_id, source.y()))
            item.setPos(item.x(), self._free_top(item, top))
            lowest[node_id] = item.y() + item.rect.height() + GRID
            self.graph.connect(node_id, output, node.id, 0)
            item.setSelected(True)
        self.sync_wires()
        self.nodes_changed.emit()
        self.edited.emit()
        self.commit()

    def _free_top(self, item: NodeItem, top: float) -> float:
        """The highest top edge for `item`, at its x and at or below `top`, that keeps CLEARANCE from every other
        node."""
        others = [other.sceneBoundingRect() for other in self.node_items.values() if other is not item]
        while True:
            rect = QRectF(item.x(), top, item.rect.width(), item.rect.height())
            rect.adjust(-CLEARANCE, -CLEARANCE, CLEARANCE, CLEARANCE)
            blocking = [other for other in others if rect.intersects(other)]
            if not blocking:
                return top
            top = max(other.bottom() for other in blocking) + CLEARANCE + 1
