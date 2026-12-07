"""The node graph: its nodes and connections, the rules between them, and copying nodes out and back in. No Qt."""


from document.field_values import (
    AUTO,
    AUTO_HIDES,
    CHOICES,
    FREE_FIELDS,
    HIDDEN_FIELDS,
    LEVELS,
    OUTPUT_KEY,
    PANS,
    SETTINGS,
    TOGGLES,
    checkbox_value,
    parse_level,
    parse_pan,
)
from document.fragments import FRAGMENT_FORMAT, Fragments
from document.growing_inputs import GrowingInputs
from document.node import Connection, Node
from document.node_types import NODE_TYPES
from document.saved_graph import in_order, parse_outputs, replace_old_match_levels

GRID = 24


def snap(value: float) -> int:
    """Round a coordinate to the nearest grid line."""
    return round(value / GRID) * GRID


class Graph(GrowingInputs, Fragments):
    def __init__(self) -> None:
        self.nodes: dict[int, Node] = {}
        self.connections: set[Connection] = set()
        self.settings: dict[str, str] = {}  # project-wide settings (see SETTINGS)
        self._next_id = 1

    def setting(self, name: str) -> str:
        """A project-wide setting's value: one of its SETTINGS choices, "" for the default."""
        return self.settings.get(name, "")

    def set_setting(self, name: str, value: str) -> None:
        if name not in SETTINGS:
            raise ValueError(f"unknown setting {name!r}")
        if value not in (choice[0] for choice in SETTINGS[name]):
            raise ValueError(f"{value!r} is not a choice for {name!r}")
        self.settings[name] = value

    def add_node(self, type_key: str, x: float, y: float, node_id: int | None = None) -> Node:
        """Add a node. `node_id` is for restoring a saved graph; new nodes get the next free id."""
        if type_key not in NODE_TYPES:
            raise ValueError(f"unknown node type {type_key!r}")
        if node_id is None:
            node_id = self._next_id
        elif node_id < 1 or node_id in self.nodes:
            raise ValueError(f"node id {node_id} is invalid or already used")
        self._next_id = max(self._next_id, node_id + 1)
        node = Node(node_id, type_key, snap(x), snap(y))
        self.nodes[node.id] = node
        return node

    def move_node(self, node_id: int, x: float, y: float) -> None:
        node = self.nodes[node_id]
        node.x, node.y = snap(x), snap(y)

    def set_value(self, node_id: int, name: str, value: str) -> None:
        node = self.nodes[node_id]
        if name not in node.type.fields:
            raise ValueError(f"{node.type.title} has no field {name!r}")
        if name in CHOICES and value not in (choice[0] for choice in CHOICES[name]):
            raise ValueError(f"{value!r} is not a choice for {name!r}")
        checked_or_not = (checkbox_value(name, True), checkbox_value(name, False))
        if (name in TOGGLES or name in HIDDEN_FIELDS) and value not in checked_or_not:
            raise ValueError(f"{value!r} is not a checkbox value")
        if name in LEVELS:
            parse_level(name, value)
        if name in PANS:
            parse_pan(value)
        if name in FREE_FIELDS and len(value) > 1000:
            raise ValueError(f"{name!r} is too long")
        node.values[name] = value
        if value == AUTO and name in AUTO_HIDES:
            for hidden in AUTO_HIDES[name]:
                node.values.pop(hidden, None)

    def set_outputs(self, node_id: int, outputs) -> None:
        """Set the outputs of a node whose outputs are dynamic, as (key, label) pairs. Wires stay on the output with
        the same key, wherever it now is; wires from outputs whose key is gone are removed."""
        node = self.nodes[node_id]
        if not node.type.dynamic_outputs:
            raise ValueError(f"{node.type.title} has fixed outputs")
        outputs = tuple((str(key), str(label)) for key, label in outputs)
        keys = [key for key, _ in outputs]
        if len(set(keys)) != len(keys) or not all(OUTPUT_KEY.fullmatch(key) for key in keys):
            raise ValueError("invalid output keys")
        old_keys = [key for key, _ in node.outputs]
        empty = self._empty_inputs()
        wires = [c for c in self.connections if c.src == node_id]
        self.connections -= set(wires)
        removed_from = set()
        for c in wires:
            key = old_keys[c.src_output] if c.src_output < len(old_keys) else None
            if key in keys:
                self.connections.add(Connection(c.src, keys.index(key), c.dst, c.dst_input))
            else:
                removed_from.add(c.dst)
        node.outputs = outputs
        for dst in removed_from:
            self._close_gaps(dst, empty)

    def remove_node(self, node_id: int) -> None:
        self.remove([node_id], ())

    def remove(self, node_ids, connections) -> None:
        """Remove nodes, with their wires, and connections, all at once. One at a time wouldn't do: closing the gaps
        one leaves in a growing node renumbers the wires left, which then no longer match those still to remove."""
        empty = self._empty_inputs()
        node_ids = set(node_ids) & set(self.nodes)
        connections = set(connections)
        gone = {c for c in self.connections if c in connections or c.src in node_ids or c.dst in node_ids}
        for node_id in node_ids:
            del self.nodes[node_id]
        self.connections -= gone
        for dst in {c.dst for c in gone}:
            self._close_gaps(dst, empty)

    def can_connect(self, src: int, src_output: int, dst: int, dst_input: int) -> bool:
        """Whether `connect` would allow this connection: both ports exist and it wouldn't make a loop."""
        if src == dst or src not in self.nodes or dst not in self.nodes:
            return False
        if not 0 <= src_output < len(self.output_labels(src)):
            return False
        if not 0 <= dst_input < self.input_count(dst):
            return False
        return not self._reaches(dst, src)

    def connect(self, src: int, src_output: int, dst: int, dst_input: int) -> Connection | None:
        """Connect an output to an input, replacing any wire already on that input.

        Returns None and changes nothing if the connection isn't allowed.
        """
        if not self.can_connect(src, src_output, dst, dst_input):
            return None
        self.connections = {
            c for c in self.connections if (c.dst, c.dst_input) != (dst, dst_input)
        }
        connection = Connection(src, src_output, dst, dst_input)
        self.connections.add(connection)
        return connection

    def add_source(self, src: int, src_output: int, dst: int) -> Connection | None:
        """Connect an output to a growing node as its last input, unless it's already connected to it. Returns
        None and changes nothing if it is, or if the connection isn't allowed."""
        if not self.can_add_source(src, src_output, dst):
            return None
        return self.connect(src, src_output, dst, self.input_count(dst) - 1)

    def can_add_source(self, src: int, src_output: int, dst: int) -> bool:
        """Whether `add_source` would connect this output."""
        if dst not in self.nodes or not self.nodes[dst].type.growing:
            return False
        if any((c.src, c.src_output) == (src, src_output) for c in self.sources(dst)):
            return False
        return self.can_connect(src, src_output, dst, self.input_count(dst) - 1)

    def disconnect(self, connection: Connection) -> None:
        self.remove((), [connection])

    def state(self) -> tuple:
        """Everything about the graph that saving would record, as a hashable value. Blank values are left out, so
        a value cleared again counts as never set. `set_state` puts a graph back to a state."""
        nodes = tuple(
            (n.id, n.type_key, n.x, n.y, tuple(sorted((k, v) for k, v in n.values.items() if v)), n.outputs)
            for n in sorted(self.nodes.values(), key=lambda n: n.id)
        )
        connections = tuple(sorted((c.src, c.src_output, c.dst, c.dst_input) for c in self.connections))
        settings = tuple(sorted((k, v) for k, v in self.settings.items() if v))
        return nodes, connections, settings

    def set_state(self, state: tuple) -> None:
        nodes, connections, settings = state
        self.nodes = {
            node_id: Node(node_id, type_key, x, y, dict(values), outputs)
            for node_id, type_key, x, y, values, outputs in nodes
        }
        self.connections = {Connection(*c) for c in connections}
        self.settings = dict(settings)
        self._next_id = max([self._next_id, *(node_id + 1 for node_id in self.nodes)])

    def _reaches(self, start: int, target: int) -> bool:
        """True if target is start or is downstream of it."""
        stack, seen = [start], set()
        while stack:
            node_id = stack.pop()
            if node_id == target:
                return True
            if node_id not in seen:
                seen.add(node_id)
                stack.extend(c.dst for c in self.connections if c.src == node_id)
        return False


def load_fragment(data) -> Graph | None:
    """The nodes and connections in clipboard data made by `Graph.fragment`, or None if it isn't valid. The data
    may come from another copy of stemgraph, maybe another version, so nothing about it is trusted."""
    try:
        if data.get("format") != FRAGMENT_FORMAT:
            return None
        entries = data["connections"]
        if any(len(entry) != 4 for entry in entries):
            return None
        nodes, entries = replace_old_match_levels(data["nodes"], entries)
        piece = Graph()
        for entry in nodes:
            ints = [entry["id"], entry["x"], entry["y"]]
            if any(isinstance(v, bool) or not isinstance(v, int) for v in ints):
                return None
            node = piece.add_node(entry["type"], entry["x"], entry["y"], node_id=entry["id"])
            for name, value in entry["values"].items():
                if not isinstance(value, str):
                    return None
                piece.set_value(node.id, name, value)
            if node.type.dynamic_outputs:
                piece.set_outputs(node.id, parse_outputs(entry.get("outputs", [])))
        for entry in in_order(entries):
            if piece.connect(*entry) is None:
                return None
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
    return piece if piece.nodes else None
