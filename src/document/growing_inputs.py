"""For Graph: inputs that grow, one more each time the last is connected, and the outputs beside them."""

from document.node import Connection


class GrowingInputs:
    """For Graph: inputs that grow, one more each time the last is connected, and the outputs beside them."""

    def input_count(self, node_id: int) -> int:
        """How many inputs a node has: its type's, or with a growing input, the fixed ones, one per connection to
        the growing one and an empty one for adding more."""
        node = self.nodes[node_id]
        if node.type.growing:
            return node.type.fixed_inputs + len(self._growing_sources(node_id)) + 1
        return len(node.type.inputs)

    def output_labels(self, node_id: int) -> tuple[str, ...]:
        """The names of a node's outputs, by index: its dynamic outputs, or its type's fixed outputs, then one for
        each connected growing input (see NodeType.per_input_output)."""
        node = self.nodes[node_id]
        if node.type.dynamic_outputs:
            return tuple(label for _, label in node.outputs)
        if node.type.per_input_output is None:
            return node.type.outputs
        count = len(self._growing_sources(node_id)) + node.type.empty_input_output
        return node.type.outputs + (node.type.per_input_output,) * count

    def output_input(self, node_id: int, output: int) -> int | None:
        """The input a per-input output comes from, or None for any other output."""
        node_type = self.nodes[node_id].type
        if node_type.per_input_output is None or output < len(node_type.outputs):
            return None
        return node_type.fixed_inputs + output - len(node_type.outputs)

    def output_row(self, node_id: int, output: int) -> int:
        """The port row an output sits on: a per-input output beside its input, others from the top."""
        found = self.output_input(node_id, output)
        return output if found is None else found

    def sources(self, node_id: int) -> list[Connection]:
        """The connections into a node, by input."""
        return sorted((c for c in self.connections if c.dst == node_id), key=lambda c: c.dst_input)

    def _growing_sources(self, node_id: int) -> list[Connection]:
        """The connections into a node's growing inputs, by input."""
        fixed = self.nodes[node_id].type.fixed_inputs
        return [c for c in self.sources(node_id) if c.dst_input >= fixed]

    def _empty_inputs(self) -> dict[int, int]:
        """The index of each growing node's empty input, for _close_gaps: take it before removing connections."""
        return {node_id: self.input_count(node_id) - 1 for node_id, node in self.nodes.items() if node.type.growing}

    def _close_gaps(self, node_id: int, empty: dict[int, int]) -> None:
        """Renumber a growing node's connections to its growing inputs in order, from the first growing input.
        Wires from per-input outputs move with their inputs; those from an output whose input is gone are removed,
        closing the gaps that leaves downstream in turn.

        `empty` is what _empty_inputs gave before the connections were removed. It's kept up to date as gaps close,
        since a node can lose inputs again when gaps close upstream of it."""
        node = self.nodes.get(node_id)
        if node is None or not node.type.growing:
            return
        fixed = node.type.fixed_inputs
        sources = self._growing_sources(node_id)
        moved = {c.dst_input: fixed + i for i, c in enumerate(sources)}  # old input -> new
        self.connections -= set(sources)
        self.connections |= {Connection(c.src, c.src_output, node_id, moved[c.dst_input]) for c in sources}
        if node.type.empty_input_output:
            moved[empty[node_id]] = fixed + len(sources)
        empty[node_id] = fixed + len(sources)
        if node.type.per_input_output is None:
            return
        first = len(node.type.outputs)  # the first per-input output
        wires = [c for c in self.connections if c.src == node_id and c.src_output >= first]
        self.connections -= set(wires)
        cut = set()
        for c in wires:
            new_input = moved.get(fixed + c.src_output - first)
            if new_input is None:
                cut.add(c.dst)
            else:
                self.connections.add(Connection(node_id, first + new_input - fixed, c.dst, c.dst_input))
        for dst in cut:
            self._close_gaps(dst, empty)
