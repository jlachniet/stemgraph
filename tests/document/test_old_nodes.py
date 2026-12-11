"""0.1.0's Align, Subtract and Match Level nodes, read as the Match Stems to Mix nodes that replaced them."""

import pytest

from document.graph import load_fragment
from document.node import Connection
from document.project import VERSION, loads
from project_helpers import project_text


def old_project(types: dict, ends: list, values: dict | None = None) -> str:
    """A 0.1.0 project of nodes by id, connections as (src, src_output, dst, dst_input), and values by node id."""
    values = values or {}
    return project_text(
        version=1, nodes=[{"id": i, "type": key, "x": 0, "y": 0, "values": values.get(i, {})}
                          for i, key in types.items()],
        connections=[dict(zip(("src", "src_output", "dst", "dst_input"), e, strict=True)) for e in ends],
    )


def old_clipboard(types: dict, ends: list, values: dict | None = None) -> dict:
    values = values or {}
    return {"format": "stemgraph-nodes", "connections": [list(e) for e in ends],
            "nodes": [{"id": i, "type": key, "x": 0, "y": 0, "values": values.get(i, {})} for i, key in types.items()]}


def load_both(types: dict, ends: list, values: dict | None = None) -> list:
    """The graph a 0.1.0 project of these nodes loads as, and the one its clipboard data pastes as."""
    graph, _ = loads(old_project(types, ends, values), "p.sgp")
    return [graph, load_fragment(old_clipboard(types, ends, values))]


def test_the_project_version_was_bumped_after_0_1_0():
    assert VERSION == 2


@pytest.mark.parametrize("graph", load_both({1: "input", 2: "input", 3: "match", 4: "output"},
                                            [(1, 0, 3, 0), (2, 0, 3, 1), (3, 0, 4, 0)]))
def test_match_levels_take_their_audio_as_an_already_aligned_stem(graph):
    node = graph.nodes[3]
    assert node.type_key == "match_stems" and node.values == {"alignment": "aligned"} and node.is_on("match")
    assert graph.connections == {Connection(1, 0, 3, 0), Connection(2, 0, 3, 1), Connection(3, 1, 4, 0)}


@pytest.mark.parametrize("graph", load_both({1: "input", 3: "match", 4: "output"}, [(1, 0, 3, 0), (3, 0, 4, 0)]))
def test_match_levels_without_audio_lose_their_output_wires(graph):
    assert graph.nodes[3].type_key == "match_stems" and graph.connections == {Connection(1, 0, 3, 0)}


SUBTRACT = {1: "input", 2: "input", 3: "subtract", 4: "output", 5: "output"}
SUBTRACT_ENDS = [(1, 0, 3, 0), (2, 0, 3, 1), (3, 0, 4, 0), (3, 1, 5, 0)]


@pytest.mark.parametrize("values, expected", [
    ({}, {"alignment": "drift"}),  # Auto always aligned then
    ({"alignment": "correlation", "precision": "whole_sample", "whiten": "off", "match": "off"},
     {"alignment": "correlation", "precision": "whole_sample", "whiten": "off", "match": "off"}),
    ({"align": "off", "alignment": "correlation"}, {"alignment": "aligned"}),
    ({"align": "", "alignment": "drift", "drift": "exhaustive"}, {"alignment": "drift", "drift": "exhaustive"}),
])
def test_subtracts_keep_their_ports_and_settings(values, expected):
    for graph in load_both(SUBTRACT, SUBTRACT_ENDS, {3: values}):
        node = graph.nodes[3]
        assert node.type_key == "match_stems" and node.choice("polarity") == ""  # always matched then
        assert {name: node.choice(name) for name in expected} == expected
        assert graph.connections == {Connection(*e) for e in SUBTRACT_ENDS}


ALIGN = {1: "input", 2: "input", 3: "input", 4: "align", 5: "output", 6: "output", 7: "output"}


def align_ends(empty_wired: bool) -> list:
    """A reference and two audio inputs, each output wired, and maybe the output beside the empty input too."""
    ends = [(1, 0, 4, 0), (2, 0, 4, 1), (3, 0, 4, 2), (4, 0, 5, 0), (4, 1, 6, 0)]
    return ends + [(4, 2, 7, 0)] if empty_wired else ends


@pytest.mark.parametrize("empty_wired", [False, True])
def test_aligns_outputs_move_below_the_residual_and_the_empty_inputs_goes(empty_wired):
    for graph in load_both(ALIGN, align_ends(empty_wired)):
        assert graph.nodes[4].type_key == "match_stems"
        assert graph.connections == {Connection(1, 0, 4, 0), Connection(2, 0, 4, 1), Connection(3, 0, 4, 2),
                                     Connection(4, 1, 5, 0), Connection(4, 2, 6, 0)}


@pytest.mark.parametrize("values, expected", [
    ({}, {"alignment": "drift", "match": "off"}),  # Auto always aligned then, and Match level was unchecked
    ({"match_level": "on"}, {"alignment": "drift", "match": ""}),
    ({"alignment": "correlation", "polarity": "preserve", "whiten": "off"},
     {"alignment": "correlation", "polarity": "preserve", "whiten": "off", "match": "off"}),
])
def test_aligns_keep_their_settings_with_match_level_unchecked_unless_it_was_checked(values, expected):
    for graph in load_both(ALIGN, align_ends(False), {4: values}):
        assert {name: graph.nodes[4].values.get(name, "") for name in expected} == expected


def test_an_old_auto_alignment_drops_the_hidden_settings_it_ignored():
    graph = load_both(ALIGN, align_ends(False), {4: {"alignment": "", "whiten": "off"}})[1]
    assert graph.nodes[4].values == {"alignment": "drift", "cuts": "off", "match": "off"}
    assert graph.nodes[4].is_on("whiten")
