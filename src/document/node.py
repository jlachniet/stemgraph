"""A node in the graph, and a connection between two nodes."""

from dataclasses import dataclass, field

from document.field_values import (
    AUTO,
    AUTO_CHOICE,
    AUTO_HIDES,
    HIDDEN_FIELDS,
    OFF,
    SHOWN_ON,
    TOGGLES,
    is_checked,
    parse_level,
    parse_pan,
)
from document.node_types import NODE_TYPES, NodeType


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
        return is_checked(self._in_effect(name))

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
            if name in TOGGLES and not is_checked(value):
                hidden.update(TOGGLES[name])
            elif name in AUTO_HIDES and value == AUTO:
                hidden.update(AUTO_HIDES[name])
            if name in SHOWN_ON:
                listed = {field for fields in SHOWN_ON[name].values() for field in fields}
                hidden.update(listed - set(SHOWN_ON[name].get(value, ())))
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
