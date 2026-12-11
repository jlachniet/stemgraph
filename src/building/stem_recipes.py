"""The recipes of Match Stems to Mix nodes' outputs, for recipes.Recipes.recipe: everything that decides each.

Where the node makes the same audio one of 0.1.0's nodes made, its recipe is that node's (see document/old_nodes.py),
so that MVSEP results and alignments saved then are still found: a residual is a Subtract's result, an aligned stem
an Align's output, and a stem taken as aligned with its level matched a Match Level's. A stem left as it is has the
recipe of what feeds it, since it's the same audio.
"""

from document.field_values import ALIGNED, DRIFT, OFF, PRESERVE
from document.graph import Graph
from document.node import Node
from document.timelines import stem_alignment

ALIGN_FIELDS = ("alignment", "precision", "drift", "whiten")  # how a stem is aligned, as Align and Subtract had them


def stem_recipe(graph: Graph, node: Node, output: int, sources: list):
    """The recipe of a Match Stems to Mix node's output, given the recipes of what it depends on (see
    names.output_feeds): the mix and the stem for a stem output, the mix and every stem for the residual."""
    index = graph.output_input(node.id, output)
    if index is None:
        return _residual(graph, node, sources)
    if stem_alignment(graph, node, index) is not None:
        values = {name: node.choice(name) for name in (*ALIGN_FIELDS, "polarity")}
        values["match_level"] = "on" if node.is_on("match") else ""
        _add_cuts(values, node)
        return {"type": "align", "output": 0, "values": values, "sources": sources}
    if node.is_on("match"):
        return {"type": "match", "output": 0, "values": {}, "sources": sources}
    return sources[-1]


def _add_cuts(values: dict, node: Node) -> None:
    """Add Find cuts to an Align's or Subtract's values if it's checked. 0.1.0's never looked for cuts, so without
    them the recipe is as it was (see document/old_nodes.py)."""
    if node.is_on("cuts"):
        values["cuts"] = "on"


def _residual(graph: Graph, node: Node, sources: list) -> dict:
    stems = [c.dst_input for c in graph.sources(node.id) if c.dst_input >= node.type.fixed_inputs]
    aligns = [stem_alignment(graph, node, index) is not None for index in stems]
    taken = node.values.get("alignment", "") == ALIGNED
    # Subtract always matched the polarity, and aligned every minus or none of them.
    if node.choice("polarity") != PRESERVE and (taken or all(aligns)):
        values = {name: node.choice(name) for name in ALIGN_FIELDS}
        if taken:  # as a Subtract that didn't align, whose Alignment was hidden: Auto, standing for drift correction
            values["alignment"] = DRIFT
        values |= {"align": OFF if taken else "", "match": node.choice("match")}
        if not taken:
            _add_cuts(values, node)
        return {"type": "subtract", "output": 0, "values": values, "sources": sources}
    values = {name: node.choice(name) for name in node.type.fields}
    return {"type": node.type_key, "output": 0, "values": values, "aligns": aligns, "sources": sources}
