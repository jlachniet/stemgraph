"""The kinds of node: their titles, descriptions, ports and fields."""

from dataclasses import dataclass

from document.field_values import MVSEP_OPTIONS
from strings import node_text


@dataclass(frozen=True)
class NodeType:
    title: str
    tip: str  # what the node does, shown when hovering over its title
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
    # Whether the empty growing input has its per-input output too, so the node always has an output. A wire from it
    # stays on that output when the input is connected.
    empty_input_output: bool = False
    # Outputs that depend on the node's settings (an MVSEP result's stems), kept on each node (Node.outputs);
    # `outputs` is then empty.
    dynamic_outputs: bool = False
    # In grid cells. A node with suboptions is one wider, to make room for their indent; an MVSEP node grows to fit
    # its model, from this (see mvsep_fields.MVSEP_MAX_WIDTH and docs/design.md).
    width: int = 8
    # The input that outputs mapped to a new node of this type go into (see map_input), if its inputs don't grow.
    main_input: int = 0

    @property
    def fixed_inputs(self) -> int:
        """How many inputs come before the growing one: all of them if none grows."""
        return len(self.inputs) - 1 if self.growing else len(self.inputs)

    @property
    def has_outputs(self) -> bool:
        return bool(self.outputs) or self.dynamic_outputs or self.per_input_output is not None

    @property
    def map_input(self) -> int | None:
        """The input that outputs mapped to this type go into: for a type whose inputs grow, its growing input,
        which can take them all in one node; otherwise `main_input`. None for a type without inputs."""
        if not self.inputs:
            return None
        return self.fixed_inputs if self.growing else self.main_input


NODE_TYPES = {
    "input": NodeType(node_text.NODE_INPUT, node_text.NODE_INPUT_TIP, (), (node_text.PORT_AUDIO,),
                      fields=("name", "file")),
    "align": NodeType(
        node_text.NODE_ALIGN, node_text.NODE_ALIGN_TIP, (node_text.PORT_REFERENCE, node_text.PORT_AUDIO), (),
        fields=("alignment", "precision", "drift", "whiten", "polarity", "match_level"), growing=True,
        per_input_output=node_text.PORT_AUDIO, empty_input_output=True, width=9,
    ),
    "split_mid_side": NodeType(
        node_text.NODE_SPLIT_CENTER_SIDE, node_text.NODE_SPLIT_CENTER_SIDE_TIP, (node_text.PORT_AUDIO,),
        (node_text.PORT_CENTER, node_text.PORT_SIDE), fields=("algorithm",),
    ),
    "map_channels": NodeType(
        node_text.NODE_MAP_CHANNELS, node_text.NODE_MAP_CHANNELS_TIP, (node_text.PORT_AUDIO,), (node_text.PORT_AUDIO,),
        fields=("left", "right"),
    ),
    "invert": NodeType(node_text.NODE_INVERT, node_text.NODE_INVERT_TIP, (node_text.PORT_AUDIO,),
                       (node_text.PORT_AUDIO,), fields=("channels",)),
    "mix": NodeType(node_text.NODE_MIX, node_text.NODE_MIX_TIP, (node_text.PORT_AUDIO,), (node_text.PORT_AUDIO,),
                    growing=True),
    "subtract": NodeType(
        node_text.NODE_SUBTRACT, node_text.NODE_SUBTRACT_TIP, (node_text.PORT_AUDIO, node_text.PORT_MINUS),
        (node_text.PORT_AUDIO,), fields=("align", "alignment", "precision", "drift", "whiten", "match"), growing=True,
        per_input_output=node_text.PORT_SUBTRACTED, width=9,
    ),
    "level_match": NodeType(
        node_text.NODE_MATCH, node_text.NODE_MATCH_TIP, (node_text.PORT_REFERENCE, node_text.PORT_AUDIO),
        (node_text.PORT_AUDIO,), main_input=1,
    ),
    "eq_match": NodeType(
        node_text.NODE_EQ_MATCH, node_text.NODE_EQ_MATCH_TIP, (node_text.PORT_REFERENCE, node_text.PORT_AUDIO),
        (node_text.PORT_AUDIO,), fields=("phase", "resolution", "max_boost"), width=9, main_input=1,
    ),
    "dynamics_match": NodeType(
        node_text.NODE_DYNAMICS_MATCH, node_text.NODE_DYNAMICS_MATCH_TIP,
        (node_text.PORT_REFERENCE, node_text.PORT_AUDIO), (node_text.PORT_AUDIO,), main_input=1,
    ),
    "mastering_match": NodeType(
        node_text.NODE_MASTERING_MATCH, node_text.NODE_MASTERING_MATCH_TIP,
        (node_text.PORT_REFERENCE, node_text.PORT_AUDIO), (node_text.PORT_AUDIO,),
        fields=("eq", "phase", "resolution", "max_boost", "dynamics"), width=9, main_input=1,
    ),
    "gain": NodeType(node_text.NODE_GAIN, node_text.NODE_GAIN_TIP, (node_text.PORT_AUDIO,), (node_text.PORT_AUDIO,),
                     fields=("gain",)),
    "pan": NodeType(node_text.NODE_PAN, node_text.NODE_PAN_TIP, (node_text.PORT_AUDIO,), (node_text.PORT_AUDIO,),
                    fields=("pan",)),
    "output": NodeType(node_text.NODE_OUTPUT, node_text.NODE_OUTPUT_TIP, (node_text.PORT_AUDIO,), (),
                       fields=("name", "build")),
    "mvsep": NodeType(
        node_text.NODE_MVSEP, node_text.NODE_MVSEP_TIP, (node_text.PORT_AUDIO,), (),
        fields=("model", "model_name", *MVSEP_OPTIONS), dynamic_outputs=True, width=13,
    ),
}
