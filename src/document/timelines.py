"""Which audio in a graph is known to be aligned: on the same timeline, sample for sample. No Qt.

Audio from one Input is on that Input's timeline, and nodes that don't move audio in time keep it there. Audio from
different Inputs, or from a Mix of audio on different timelines, isn't known to be aligned, though it may be.
"""

from document.field_values import ALIGNED, AUTO, BANDS
from document.graph import Graph
from document.node import Node

# Nodes whose output keeps the timeline of what feeds this input. Separation keeps the timing of what it separates;
# Match EQ takes its filter's delay out, and the limiter's lookahead doesn't move the audio.
FOLLOWS_INPUT = {"mvsep": 0, "split_mid_side": 0, "map_channels": 0, "invert": 0, "gain": 0, "pan": 0,
                 "level_match": 1, "eq_match": 1, "dynamics_match": 1, "mastering_match": 1}


def timeline(graph: Graph, node_id: int, output: int) -> tuple | None:
    """The timeline of what comes out of a node's output, as an id that only aligned audio shares, or None if
    nothing comes out of it (an input it needs isn't connected)."""
    node = graph.nodes[node_id]
    if node.type_key == "input":
        return ("node", node_id)
    if node.type_key == "mix":
        found = {_fed(graph, node_id, c.dst_input) for c in graph.sources(node_id)}
        if not found or None in found:
            return None
        return found.pop() if len(found) == 1 else ("node", node_id)
    if node.type_key == "match_stems":  # the residual and every stem are lined up with the mix
        return _fed(graph, node_id, 0)
    if _matches_phase(node):  # matching the phase in each band lines the audio up with the reference
        return _fed(graph, node_id, 0)
    if node.type_key in FOLLOWS_INPUT:
        return _fed(graph, node_id, FOLLOWS_INPUT[node.type_key])
    return None


def _matches_phase(node: Node) -> bool:
    if node.type_key == "eq_match":
        return node.choice("phase") == BANDS
    return node.type_key == "mastering_match" and node.is_on("eq") and node.choice("phase") == BANDS


def _fed(graph: Graph, node_id: int, index: int) -> tuple | None:
    """The timeline of what feeds a node's input, or None if nothing does."""
    for c in graph.sources(node_id):
        if c.dst_input == index:
            return timeline(graph, c.src, c.src_output)
    return None


def known_aligned(graph: Graph, node_id: int, index: int) -> bool:
    """Whether what feeds a node's input `index` is known to be aligned with what feeds its first input."""
    found = _fed(graph, node_id, index)
    return found is not None and found == _fed(graph, node_id, 0)


def stem_alignment(graph: Graph, node: Node, index: int) -> str | None:
    """How a Match Stems to Mix node lines up the stem on its input `index` with the mix: by its Alignment choice
    (CORRELATION or DRIFT), or None if it doesn't, as Already aligned, or Auto with a stem known to be aligned."""
    value = node.values.get("alignment", "")
    if value == ALIGNED or (value == AUTO and known_aligned(graph, node.id, index)):
        return None
    return node.choice("alignment")


def all_known_aligned(graph: Graph, node_id: int) -> bool:
    """Whether every stem connected to a Match Stems to Mix node is known to be aligned with its mix: what its Auto
    alignment then stands for."""
    stems = [c.dst_input for c in graph.sources(node_id) if c.dst_input >= graph.nodes[node_id].type.fixed_inputs]
    return bool(stems) and all(known_aligned(graph, node_id, index) for index in stems)
