"""For Graph: copying nodes out as clipboard data, and pasting them back in."""

import re

from document.saved_graph import in_order
from strings import build_text

FRAGMENT_FORMAT = "stemgraph-nodes"


class Fragments:
    """For Graph: copying nodes out as clipboard data, and pasting them back in."""

    def fragment(self, node_ids) -> dict:
        """The given nodes and the connections between them, as JSON-ready data for the clipboard."""
        ids = set(node_ids)
        # A copy of just these nodes, so growing nodes whose sources weren't all copied close their gaps.
        piece = type(self)()
        piece.set_state(self.state())
        for node_id in self.nodes:
            if node_id not in ids:
                piece.remove_node(node_id)
        nodes = []
        for n in sorted(piece.nodes.values(), key=lambda n: n.id):
            entry = {"id": n.id, "type": n.type_key, "x": n.x, "y": n.y,
                     "values": {k: v for k, v in n.values.items() if v}}
            if n.type.dynamic_outputs:
                entry["outputs"] = [list(output) for output in n.outputs]
            nodes.append(entry)
        connections = [[c.src, c.src_output, c.dst, c.dst_input] for c in in_order(piece.connections)]
        return {"format": FRAGMENT_FORMAT, "nodes": nodes, "connections": connections}

    def paste(self, piece: "Fragments", x: float, y: float) -> list[int]:
        """Add a copy of every node and connection in `piece`, with the top-left node corner at (x, y). Typed names
        that are already taken get numbered ("Vocals 2"). Returns the new nodes' ids."""
        if not piece.nodes:
            return []
        left = min(n.x for n in piece.nodes.values())
        top = min(n.y for n in piece.nodes.values())
        new_ids = {}
        for old in sorted(piece.nodes.values(), key=lambda n: n.id):
            node = self.add_node(old.type_key, old.x - left + x, old.y - top + y)
            new_ids[old.id] = node.id
            for name, value in old.values.items():
                if name == "name" and value:
                    value = self._free_name(old.type_key, value)
                self.set_value(node.id, name, value)
            if node.type.dynamic_outputs:
                self.set_outputs(node.id, old.outputs)
        for c in in_order(piece.connections):
            self.connect(new_ids[c.src], c.src_output, new_ids[c.dst], c.dst_input)
        return list(new_ids.values())

    def _free_name(self, type_key: str, name: str) -> str:
        """`name`, or if another node of that type already has it, the first free numbered version of it."""
        taken = {n.values.get("name", "").casefold() for n in self.nodes.values() if n.type_key == type_key}
        if name.casefold() not in taken:
            return name
        match = re.fullmatch(r"(.*\S) (\d+)", name)
        base, number = (match[1], int(match[2]) + 1) if match else (name, 2)
        while (candidate := build_text.NUMBERED_NAME.format(name=base, number=number)).casefold() in taken:
            number += 1
        return candidate
