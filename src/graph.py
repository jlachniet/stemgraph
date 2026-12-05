"""Node graph model: node types, nodes, connections and the rules between them. No Qt."""

import re
from dataclasses import dataclass, field

import strings

GRID = 24


@dataclass(frozen=True)
class NodeType:
    title: str
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    # Editable values shown in the node: "name" (text), "file" (path), a key of CHOICES (a dropdown), a key of
    # TOGGLES (a checkbox), or a key of LEVELS or PANS (a slider with a number box).
    fields: tuple[str, ...] = ()
    # Whether the last of `inputs` grows: one per connection, then an empty one below them for adding more. The
    # inputs before it are fixed.
    growing: bool = False
    # The label of the output each connected growing input gets, on the input's row, after the fixed `outputs`.
    per_input_output: str | None = None
    # Outputs that depend on the node's settings (an MVSEP separation's stems), kept on each node (Node.outputs);
    # `outputs` is then empty.
    dynamic_outputs: bool = False
    # In grid cells. A node with suboptions is one wider, to make room for their indent; an MVSEP node grows to fit
    # its model, from this (see editor.SEPARATE_MAX_WIDTH and docs/design.md).
    width: int = 8

    @property
    def fixed_inputs(self) -> int:
        """How many inputs come before the growing one: all of them if none grows."""
        return len(self.inputs) - 1 if self.growing else len(self.inputs)


# Dropdown fields: the values each may hold, in menu order, with their labels and hover text. The default is stored
# as "", so that a node left on it saves the same as one never touched; it's listed first, unless the dropdown marks
# it "(default)" (see DEFAULT_NOT_FIRST). For a field in AUTO_CHOICE that first choice is AUTO: whichever choice
# AUTO_CHOICE names, which may change between versions.
AUTO = ""
PAULUS_TORCOLI = "paulus_torcoli"
MID_SIDE = "mid_side"
BOTH = ""
LEFT = "left"
RIGHT = "right"
MONO = "mono"
CORRELATION = "correlation"
DRIFT = "drift"
SUBSAMPLE = ""
WHOLE_SAMPLE = "whole_sample"
FAST = ""
EXHAUSTIVE = "exhaustive"
MATCH = ""
KEEP = "keep"
CHOICES = {
    "algorithm": (
        (AUTO, strings.ALGORITHM_AUTO, ""),
        (PAULUS_TORCOLI, strings.ALGORITHM_PAULUS_TORCOLI, strings.ALGORITHM_PAULUS_TORCOLI_TIP),
        (MID_SIDE, strings.ALGORITHM_MID_SIDE, strings.ALGORITHM_MID_SIDE_TIP),
    ),
    "channels": (
        (BOTH, strings.CHANNELS_BOTH, strings.CHANNELS_BOTH_TIP),
        (LEFT, strings.CHANNELS_LEFT, strings.CHANNELS_LEFT_TIP),
        (RIGHT, strings.CHANNELS_RIGHT, strings.CHANNELS_RIGHT_TIP),
    ),
    # A Map Channels node's: what each of its output's channels is taken from. Both list Left, Right, Mono.
    "left": (
        ("", strings.CHANNELS_LEFT, strings.TAKES_LEFT_TIP),
        (RIGHT, strings.CHANNELS_RIGHT, strings.TAKES_RIGHT_TIP),
        (MONO, strings.CHANNELS_MONO, strings.TAKES_MONO_TIP),
    ),
    "right": (
        (LEFT, strings.CHANNELS_LEFT, strings.TAKES_LEFT_TIP),
        ("", strings.CHANNELS_RIGHT, strings.TAKES_RIGHT_TIP),
        (MONO, strings.CHANNELS_MONO, strings.TAKES_MONO_TIP),
    ),
    "alignment": (
        (AUTO, strings.ALGORITHM_AUTO, ""),
        (CORRELATION, strings.ALIGNMENT_CORRELATION, strings.ALIGNMENT_CORRELATION_TIP),
        (DRIFT, strings.ALIGNMENT_DRIFT, strings.ALIGNMENT_DRIFT_TIP),
    ),
    "precision": (  # how finely correlation finds the lag
        (WHOLE_SAMPLE, strings.PRECISION_WHOLE_SAMPLE, strings.PRECISION_WHOLE_SAMPLE_TIP),
        (SUBSAMPLE, strings.PRECISION_SUBSAMPLE, strings.PRECISION_SUBSAMPLE_TIP),
    ),
    "drift": (  # how drift correction searches
        (FAST, strings.DRIFT_FAST, strings.DRIFT_FAST_TIP),
        (EXHAUSTIVE, strings.DRIFT_EXHAUSTIVE, strings.DRIFT_EXHAUSTIVE_TIP),
    ),
    "polarity": (
        (MATCH, strings.POLARITY_MATCH, strings.POLARITY_MATCH_TIP),
        (KEEP, strings.POLARITY_KEEP, strings.POLARITY_KEEP_TIP),
    ),
}
AUTO_CHOICE = {"algorithm": PAULUS_TORCOLI, "alignment": DRIFT}
DEFAULT_NOT_FIRST = {name for name, choices in CHOICES.items() if choices[0][0] != ""}

# Dropdowns whose Auto also stands for the default settings: the fields each hides while on Auto, and resets to
# their defaults when Auto is chosen, so that choosing a named choice shows the settings Auto was using.
AUTO_HIDES = {"alignment": ("precision", "drift", "whiten", "polarity")}

# Dropdowns that show some fields below them only while on one of their choices: by choice, the fields it shows. A
# change of speed interpolates every sample, so with drift correction the lag is always found to a fraction of a
# sample.
SHOWN_ON = {"alignment": {CORRELATION: ("precision",), DRIFT: ("drift",)}}

# Project-wide settings: dropdowns like CHOICES, kept in Graph.settings rather than on a node. The default is stored
# as "", so that a project left on it saves the same as one never touched. Unlike a node's, it needn't be listed
# first: the dropdown marks it "(default)" wherever it is.
HIGH = ""
EXACT = "exact"
SETTINGS = {
    "rate": (
        ("", strings.RATE_44100, strings.RATE_44100_TIP),
        ("48000", strings.RATE_48000, strings.RATE_48000_TIP),
        ("88200", strings.RATE_88200, strings.RATE_88200_TIP),
        ("96000", strings.RATE_96000, strings.RATE_96000_TIP),
        ("176400", strings.RATE_176400, strings.RATE_176400_TIP),
        ("192000", strings.RATE_192000, strings.RATE_192000_TIP),
    ),
    "resampling": (
        ("low", strings.RESAMPLING_LOW, strings.RESAMPLING_LOW_TIP),
        ("medium", strings.RESAMPLING_MEDIUM, strings.RESAMPLING_MEDIUM_TIP),
        (HIGH, strings.RESAMPLING_HIGH, strings.RESAMPLING_HIGH_TIP),
        (EXACT, strings.RESAMPLING_EXACT, strings.RESAMPLING_EXACT_TIP),
    ),
}
# The sample rate of each rate choice, in Hz: every output is written at it, and inputs at others are resampled.
RATES = {"": 44100, "48000": 48000, "88200": 88200, "96000": 96000, "176400": 176400, "192000": 192000}
# The soxr preset (see audio.SOXR_QUALITIES) of each resampling choice; Exact uses audio.resample instead.
# soxr's own LQ and QQ are left out: they're no faster than MQ, and less accurate.
SOXR_QUALITY = {"low": "MQ", "medium": "HQ", HIGH: "VHQ"}

# Checkbox fields, each with the fields of its node shown only while it's checked. Checked is the default and is
# stored as "", so that a node left on it saves the same as one never touched; unchecked is OFF.
OFF = "off"
# Whiten is GCC-PHAT, the correlation with the phase transform weighting; unchecked, the plain correlation.
TOGGLES = {"align": ("alignment", "precision", "drift", "whiten"), "whiten": (), "match": ()}
# Fields kept on a node but never shown in it, each a checkbox value like TOGGLES ("" checked, OFF unchecked). An
# Output's "build" is whether a build writes it, chosen in the Build dialog.
HIDDEN_FIELDS = {"build"}


def _shows_or_hides(name: str) -> set[str]:
    """The fields that `name` shows or hides (see TOGGLES, AUTO_HIDES and SHOWN_ON)."""
    fields = set(TOGGLES.get(name, ())) | set(AUTO_HIDES.get(name, ()))
    for shown in SHOWN_ON.get(name, {}).values():
        fields.update(shown)
    return fields


def is_suboption(fields: tuple[str, ...], name: str) -> bool:
    """Whether another of a node's `fields` shows or hides this one. The editor indents a suboption by a grid cell,
    however deeply it's nested."""
    return any(name in _shows_or_hides(other) for other in fields)


# Fields holding a level in dB, each with its slider's range and the number box's wider one: (low, high). The default,
# 0 dB, is stored as "", so that a node left on it saves the same as one never touched; others as the number rounded
# to LEVEL_DECIMALS places, without trailing zeros ("-6", "2.5").
LEVELS = {"gain": ((-24.0, 24.0), (-60.0, 24.0))}
LEVEL_DECIMALS = 1


def level_value(db: float) -> str:
    """A level as stored: rounded to LEVEL_DECIMALS places, "" for 0 dB."""
    db = round(db, LEVEL_DECIMALS)
    return "" if db == 0 else f"{db:.{LEVEL_DECIMALS}f}".rstrip("0").rstrip(".")


def parse_level(name: str, value: str) -> float:
    """A stored level in dB. Raises ValueError if `value` isn't a number in the number box's range."""
    if value == "":
        return 0.0
    if not re.fullmatch(r"-?\d{1,3}(\.\d+)?", value):
        raise ValueError(f"{value!r} is not a level")
    db = float(value)
    low, high = LEVELS[name][1]
    if not low <= db <= high:
        raise ValueError(f"{value!r} is outside {name!r}'s range")
    return db


# Fields holding a pan position, in percent from hard left (-PAN_RANGE) to hard right (PAN_RANGE). Center, the
# default, is stored as "", so that a node left on it saves the same as one never touched; others as a whole number
# ("-30", "100").
PANS = {"pan"}
PAN_RANGE = 100


def pan_value(percent: int) -> str:
    """A pan position as stored: "" for center."""
    return "" if percent == 0 else str(percent)


def parse_pan(value: str) -> int:
    """A stored pan position in percent. Raises ValueError if `value` isn't a whole number in range."""
    if value == "":
        return 0
    if not re.fullmatch(r"-?\d{1,3}", value):
        raise ValueError(f"{value!r} is not a pan position")
    percent = int(value)
    if abs(percent) > PAN_RANGE:
        raise ValueError(f"{value!r} is outside the pan range")
    return percent


# A Separate node's fields, set from MVSEP's list of models rather than checked against fixed choices: the model
# (MVSEP's render_id), its name (kept so the node still reads sensibly when the model can't be looked up), and the
# model's options, by MVSEP's names for them.
SEPARATE_OPTIONS = ("add_opt1", "add_opt2", "add_opt3", "add_opt4")
FREE_FIELDS = {"model", "model_name", *SEPARATE_OPTIONS}
# A dynamic output's key, as MVSEP names it ("vocals", "back-instrum"); it also names the output's file.
OUTPUT_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")

NODE_TYPES = {
    "input": NodeType(strings.NODE_INPUT, (), (strings.PORT_AUDIO,), fields=("name", "file")),
    "align": NodeType(
        strings.NODE_ALIGN, (strings.PORT_REFERENCE, strings.PORT_AUDIO), (),
        fields=("alignment", "precision", "drift", "whiten", "polarity"), growing=True,
        per_input_output=strings.PORT_AUDIO, width=9,
    ),
    "split_mid_side": NodeType(
        strings.NODE_SPLIT_CENTER_SIDE, (strings.PORT_AUDIO,), (strings.PORT_CENTER, strings.PORT_SIDE),
        fields=("algorithm",),
    ),
    "map_channels": NodeType(
        strings.NODE_MAP_CHANNELS, (strings.PORT_AUDIO,), (strings.PORT_AUDIO,), fields=("left", "right"),
    ),
    "invert": NodeType(strings.NODE_INVERT, (strings.PORT_AUDIO,), (strings.PORT_AUDIO,), fields=("channels",)),
    "mix": NodeType(strings.NODE_MIX, (strings.PORT_AUDIO,), (strings.PORT_AUDIO,), growing=True),
    "subtract": NodeType(
        strings.NODE_SUBTRACT, (strings.PORT_AUDIO, strings.PORT_MINUS), (strings.PORT_AUDIO,),
        fields=("align", "alignment", "precision", "drift", "whiten", "match"), growing=True,
        per_input_output=strings.PORT_SUBTRACTED, width=9,
    ),
    "match": NodeType(strings.NODE_MATCH, (strings.PORT_REFERENCE, strings.PORT_AUDIO), (strings.PORT_AUDIO,)),
    "gain": NodeType(strings.NODE_GAIN, (strings.PORT_AUDIO,), (strings.PORT_AUDIO,), fields=("gain",)),
    "pan": NodeType(strings.NODE_PAN, (strings.PORT_AUDIO,), (strings.PORT_AUDIO,), fields=("pan",)),
    "output": NodeType(strings.NODE_OUTPUT, (strings.PORT_AUDIO,), (), fields=("name", "build")),
    "mvsep": NodeType(
        strings.NODE_MVSEP, (strings.PORT_AUDIO,), (), fields=("model", "model_name", *SEPARATE_OPTIONS),
        dynamic_outputs=True, width=13,
    ),
}


def snap(value: float) -> int:
    """Round a coordinate to the nearest grid line."""
    return round(value / GRID) * GRID


@dataclass
class Node:
    id: int
    type_key: str
    x: int
    y: int
    values: dict[str, str] = field(default_factory=dict)
    outputs: tuple[tuple[str, str], ...] = ()  # (key, label) of each output, for a type with dynamic outputs

    @property
    def type(self) -> NodeType:
        return NODE_TYPES[self.type_key]

    def choice(self, name: str) -> str:
        """The value of a dropdown field in effect, with AUTO resolved to the choice it currently stands for."""
        value = self._in_effect(name)
        return AUTO_CHOICE[name] if value == AUTO and name in AUTO_CHOICE else value

    def level(self, name: str) -> float:
        """A level field's value in dB (see LEVELS)."""
        return parse_level(name, self.values.get(name, ""))

    def pan(self, name: str) -> int:
        """A pan field's position in percent, negative to the left (see PANS)."""
        return parse_pan(self.values.get(name, ""))

    def is_on(self, name: str) -> bool:
        """Whether a checkbox field is in effect checked."""
        return self._in_effect(name) != OFF

    def _in_effect(self, name: str) -> str:
        """A field's value, or its default ("") while the node hides it."""
        return self.values.get(name, "") if name in self.shown_fields() else ""

    def shown_fields(self) -> tuple[str, ...]:
        """The fields the node shows: all of its type's, but those that a checkbox (see TOGGLES) or a dropdown (on
        Auto, see AUTO_HIDES, or not on the choice that shows them, see SHOWN_ON) above them hides. A hidden field
        counts as its default."""
        hidden = set()
        for name in self.type.fields:
            value = "" if name in hidden else self.values.get(name, "")
            if name in TOGGLES and value == OFF:
                hidden.update(TOGGLES[name])
            elif name in AUTO_HIDES and value == AUTO:
                hidden.update(AUTO_HIDES[name])
            if name in SHOWN_ON:
                for choice, fields in SHOWN_ON[name].items():
                    if value != choice:
                        hidden.update(fields)
        return tuple(f for f in self.type.fields if f not in hidden and f not in HIDDEN_FIELDS)

    @property
    def builds(self) -> bool:
        """Whether a build writes this Output (see HIDDEN_FIELDS)."""
        return self.values.get("build", "") != OFF


@dataclass(frozen=True)
class Connection:
    src: int         # source node id
    src_output: int  # output index on the source node
    dst: int         # destination node id
    dst_input: int   # input index on the destination node


class Graph:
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
        if (name in TOGGLES or name in HIDDEN_FIELDS) and value not in ("", OFF):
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
            self._close_gaps(dst)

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
        return node.type.outputs + (node.type.per_input_output,) * len(self._growing_sources(node_id))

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

    def _close_gaps(self, node_id: int) -> None:
        """Renumber a growing node's connections to its growing inputs in order, from the first growing input.
        Wires from per-input outputs move with their inputs; those from an output whose input is gone are removed,
        closing the gaps that leaves downstream in turn."""
        node = self.nodes.get(node_id)
        if node is None or not node.type.growing:
            return
        fixed = node.type.fixed_inputs
        sources = self._growing_sources(node_id)
        moved = {c.dst_input: fixed + i for i, c in enumerate(sources)}  # old input -> new
        self.connections -= set(sources)
        self.connections |= {Connection(c.src, c.src_output, node_id, moved[c.dst_input]) for c in sources}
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
            self._close_gaps(dst)

    def remove_node(self, node_id: int) -> None:
        del self.nodes[node_id]
        fed = {c.dst for c in self.connections if c.src == node_id}
        self.connections = {c for c in self.connections if node_id not in (c.src, c.dst)}
        for dst in fed:
            self._close_gaps(dst)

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
        if connection in self.connections:
            self.connections.discard(connection)
            self._close_gaps(connection.dst)

    # --- Whole-graph state, for undo ---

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

    # --- Copy and paste ---

    def fragment(self, node_ids) -> dict:
        """The given nodes and the connections between them, as JSON-ready data for the clipboard."""
        ids = set(node_ids)
        # A copy of just these nodes, so growing nodes whose sources weren't all copied close their gaps.
        piece = Graph()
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

    def paste(self, piece: "Graph", x: float, y: float) -> list[int]:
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
        while (candidate := strings.NUMBERED_NAME.format(name=base, number=number)).casefold() in taken:
            number += 1
        return candidate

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


FRAGMENT_FORMAT = "stemgraph-nodes"


def in_order(connections) -> list:
    """Connections, or (src, src_output, dst, dst_input) sequences, in the order to connect them: those into a node
    before those out of it, since a per-input output only exists once its input is connected; then by destination
    input, since a growing node's input only exists once the inputs above it are connected. Raises ValueError if
    they make a loop."""
    connections = list(connections)

    def ends(c) -> tuple:
        return (c.src, c.src_output, c.dst, c.dst_input) if isinstance(c, Connection) else tuple(c)

    after: dict[int, set[int]] = {}  # node -> nodes it feeds
    nodes = set()
    for src, _, dst, _ in map(ends, connections):
        after.setdefault(src, set()).add(dst)
        nodes.update((src, dst))
    feeding = {node: 0 for node in nodes}  # how many nodes feed each node, of those not yet ranked
    for dsts in after.values():
        for dst in dsts:
            feeding[dst] += 1
    rank: dict[int, int] = {}
    ready = sorted(node for node, count in feeding.items() if not count)
    while ready:
        node = ready.pop(0)
        rank[node] = len(rank)
        for dst in sorted(after.get(node, ())):
            feeding[dst] -= 1
            if not feeding[dst]:
                ready.append(dst)
    if len(rank) != len(nodes):
        raise ValueError("the connections make a loop")
    return sorted(connections, key=lambda c: (rank[ends(c)[2]], ends(c)[3], ends(c)[0], ends(c)[1]))


def parse_outputs(data) -> list[tuple[str, str]]:
    """Dynamic outputs as saved: a list of [key, label] pairs. Raises ValueError if they aren't."""
    if not isinstance(data, list) or not all(
        isinstance(pair, list) and len(pair) == 2 and all(isinstance(s, str) for s in pair) for pair in data
    ):
        raise ValueError("invalid outputs")
    return [(key, label) for key, label in data]


def load_fragment(data) -> Graph | None:
    """The nodes and connections in clipboard data made by `Graph.fragment`, or None if it isn't valid. The data
    may come from another copy of stemgraph, maybe another version, so nothing about it is trusted."""
    try:
        if data.get("format") != FRAGMENT_FORMAT:
            return None
        piece = Graph()
        for entry in data["nodes"]:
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
        entries = data["connections"]
        if any(len(entry) != 4 for entry in entries):
            return None
        for entry in in_order(entries):
            if piece.connect(*entry) is None:
                return None
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
    return piece if piece.nodes else None
