"""For EditorScene: dragging wires between ports, and keeping wires in step with the graph."""

from canvas.node.item import NodeItem
from canvas.wires import PortItem, WireItem

DIMMED_OPACITY = 0.35  # while a wire is dragged, the nodes it can't connect to fade to this



class SceneWires:
    """For EditorScene: dragging wires between ports, and keeping wires in step with the graph."""

    def _update_wires(self, node_id: int) -> None:
        """Redraw the wires to and from a node, after it moved or its ports did."""
        for wire in self.wire_items.values():
            if node_id in (wire.connection.src, wire.connection.dst):
                wire.update_path()
        self.edited.emit()

    def dragged_ports(self, port: PortItem) -> list[PortItem]:
        """The ports a wire dragged from `port` connects: dragging a picked output port drags all of them (see
        picked_ports), and dragging an output of one of several selected nodes drags that output of each of them,
        top to bottom; otherwise just `port`."""
        if port.is_output and port.isSelected():
            return self.picked_ports()
        item = port.node_item
        if not (port.is_output and item.isSelected()):
            return [port]
        items = [i for i in self.selectedItems() if isinstance(i, NodeItem) and port.index < len(i.outputs)]
        items.sort(key=lambda i: (i.node.y, i.node.x, i.node.id))
        return [i.outputs[port.index] for i in items] if len(items) > 1 else [port]

    def show_targets(self, ports: list[PortItem]) -> None:
        """While wires are dragged from `ports`: enlarge the ports they can connect to, and dim the nodes they
        can't (other than the ones being dragged from). With no ports, put everything back."""
        sources = {port.node_item for port in ports}
        for item in self.node_items.values():
            ends = (item.outputs if not ports[0].is_output else item.inputs) if ports else []
            targets = [end for end in ends if self._can_join(ports, end)]
            for port in item.inputs + item.outputs:
                port.set_target(port in targets)
            item.setOpacity(1 if not ports or targets or item in sources else DIMMED_OPACITY)

    def _can_join(self, ports: list[PortItem], end: PortItem) -> bool:
        """Whether wires dragged from `ports` can be dropped on `end`: see connect_ports and connect_many."""
        if len(ports) > 1:
            node_id = end.node_item.node.id
            return any(self.graph.can_add_source(p.node_item.node.id, p.index, node_id) for p in ports)
        out, inp = (ports[0], end) if ports[0].is_output else (end, ports[0])
        return self.graph.can_connect(out.node_item.node.id, out.index, inp.node_item.node.id, inp.index)

    def connect_many(self, outputs: list[PortItem], target: PortItem) -> None:
        """Connect several outputs to a node whose inputs grow, as new inputs in order. Outputs already wired
        into it are skipped. Onto any other port, nothing is connected."""
        node = target.node_item.node
        if target.is_output or not node.type.growing:
            return
        for port in outputs:
            self.graph.add_source(port.node_item.node.id, port.index, node.id)
        self.sync_wires()
        self.edited.emit()
        self.commit()

    def connect_ports(self, a: PortItem, b: PortItem) -> None:
        if a.is_output == b.is_output:
            return
        out, inp = (a, b) if a.is_output else (b, a)
        self.graph.connect(out.node_item.node.id, out.index, inp.node_item.node.id, inp.index)
        self.sync_wires()
        self.edited.emit()
        self.commit()

    def sync_wires(self) -> None:
        """Make the wire items, and the ports of growing nodes, match the model's connections. Output ports are
        unpicked, since a growing node's ports may now stand for different sources."""
        for port in self.output_ports():
            port.setSelected(False)
        for connection in list(self.wire_items):
            if connection not in self.graph.connections:
                self.removeItem(self.wire_items.pop(connection))
        for node_id, item in self.node_items.items():
            if item.node.type.growing:
                item.set_ports(*self._ports(node_id))
        for connection in self.graph.connections:
            if connection not in self.wire_items:
                src = self.node_items[connection.src].outputs[connection.src_output]
                dst = self.node_items[connection.dst].inputs[connection.dst_input]
                wire = WireItem(connection, src, dst)
                self.addItem(wire)
                self.wire_items[connection] = wire
