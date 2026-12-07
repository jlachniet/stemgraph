import pytest

from document.field_values import is_suboption
from document.graph import Graph, load_fragment
from document.node import Connection
from document.node_types import NODE_TYPES
from graph_helpers import make, pasted


def test_fragment_keeps_only_wires_between_copied_nodes():
    graph, (file, split, out) = make("input", "split_mid_side", "output")
    graph.connect(file, 0, split, 0)
    graph.connect(split, 0, out, 0)
    piece = load_fragment(graph.fragment([split, out]))
    assert len(piece.nodes) == 2
    assert piece.connections == {Connection(split, 0, out, 0)}


def test_paste_places_top_left_corner_and_keeps_layout_and_wires():
    source = Graph()
    a = source.add_node("input", 48, 96)
    b = source.add_node("output", 288, 144)
    source.connect(a.id, 0, b.id, 0)
    graph = Graph()
    new_a, new_b = pasted(graph, source, [a.id, b.id], 480, 0)
    assert (new_a.x, new_a.y, new_b.x, new_b.y) == (480, 0, 720, 48)
    assert graph.connections == {Connection(new_a.id, 0, new_b.id, 0)}


def test_paste_numbers_typed_names_only_when_taken():
    graph = Graph()
    for name in ("Vocals", "Vocals 2"):
        graph.set_value(graph.add_node("output", 0, 0).id, "name", name)
    source = Graph()
    for name in ("vocals", "Drums", "Vocals 2", ""):
        node = source.add_node("output", 0, 0)
        if name:
            source.set_value(node.id, "name", name)
    named = source.add_node("input", 0, 0)
    source.set_value(named.id, "name", "Vocals")  # another type of node: no clash
    names = [n.values.get("name", "") for n in pasted(graph, source, source.nodes)]
    assert names == ["vocals 3", "Drums", "Vocals 4", "", "Vocals"]


def test_paste_keeps_values():
    source, (file, split) = make("input", "split_mid_side")
    source.set_value(file, "file", "C:/a.wav")
    source.set_value(split, "algorithm", "mid_side")
    new_file, new_split = pasted(Graph(), source, [file, split])
    assert new_file.values == {"file": "C:/a.wav"}
    assert new_split.values == {"algorithm": "mid_side"}


@pytest.mark.parametrize("data", [
    None,
    [],
    {"format": "other", "nodes": [], "connections": []},
    {"format": "stemgraph-nodes", "nodes": [], "connections": []},  # nothing to paste
    {"format": "stemgraph-nodes", "nodes": [{"id": 1, "type": "nope", "x": 0, "y": 0, "values": {}}],
     "connections": []},
    {"format": "stemgraph-nodes", "nodes": [{"id": 1, "type": "output", "x": "0", "y": 0, "values": {}}],
     "connections": []},
    {"format": "stemgraph-nodes", "nodes": [{"id": 1, "type": "output", "x": 0, "y": 0, "values": {"file": "a"}}],
     "connections": []},
    {"format": "stemgraph-nodes", "nodes": [{"id": 1, "type": "output", "x": 0, "y": 0, "values": {}}],
     "connections": [[1, 0, 1, 0]]},
    {"format": "stemgraph-nodes", "nodes": [{"id": 1, "type": "output", "x": 0, "y": 0}], "connections": []},
])
def test_load_fragment_rejects_invalid_data(data):
    assert load_fragment(data) is None


def test_add_source_appends_and_skips_what_is_already_connected():
    graph, (a, b, mix, out) = make("input", "input", "mix", "output")
    graph.connect(mix, 0, out, 0)
    assert graph.add_source(a, 0, mix) == Connection(a, 0, mix, 0)
    assert graph.add_source(b, 0, mix) == Connection(b, 0, mix, 1)
    assert graph.add_source(a, 0, mix) is None  # already feeds it
    assert graph.add_source(mix, 0, mix) is None
    assert len(graph.sources(mix)) == 2


def mvsep_with_outputs(graph: Graph, outputs):
    node = graph.add_node("mvsep", 0, 0)
    graph.set_outputs(node.id, outputs)
    return node


def test_dynamic_outputs_set_the_ports():
    graph = Graph()
    node = mvsep_with_outputs(graph, [("vocals", "Vocals"), ("instrum", "Instrumental")])
    assert graph.output_labels(node.id) == ("Vocals", "Instrumental")
    out = graph.add_node("output", 240, 0)
    assert graph.can_connect(node.id, 1, out.id, 0) and not graph.can_connect(node.id, 2, out.id, 0)
    with pytest.raises(ValueError):
        graph.set_outputs(node.id, [("a", "A"), ("a", "Again")])
    with pytest.raises(ValueError):
        graph.set_outputs(node.id, [("../x", "X")])
    with pytest.raises(ValueError):
        graph.set_outputs(out.id, [("a", "A")])


def test_wires_follow_their_output_s_key():
    graph = Graph()
    node = mvsep_with_outputs(graph, [("vocals", "Vocals"), ("instrum", "Instrumental"), ("other", "Other")])
    vocals, instrum = graph.add_node("output", 240, 0), graph.add_node("output", 240, 96)
    mix = graph.add_node("mix", 240, 192)
    graph.connect(node.id, 0, vocals.id, 0)
    graph.connect(node.id, 1, instrum.id, 0)
    graph.connect(node.id, 2, mix.id, 0)
    graph.connect(node.id, 0, mix.id, 1)
    graph.set_outputs(node.id, [("instrum", "Instrumental"), ("vocals", "Vocals")])
    assert graph.sources(vocals.id) == [Connection(node.id, 1, vocals.id, 0)]
    assert graph.sources(instrum.id) == [Connection(node.id, 0, instrum.id, 0)]
    # "other" is gone, so its wire into the Mix is too, and the Mix's inputs close up.
    assert graph.sources(mix.id) == [Connection(node.id, 1, mix.id, 0)]


def test_dynamic_outputs_are_part_of_the_state_and_copies():
    graph = Graph()
    node = mvsep_with_outputs(graph, [("vocals", "Vocals")])
    graph.set_value(node.id, "model", "40")
    before = graph.state()
    graph.set_outputs(node.id, [("vocals", "Vocals"), ("instrum", "Instrumental")])
    after = graph.state()
    assert after != before
    graph.set_state(before)
    assert graph.nodes[node.id].outputs == (("vocals", "Vocals"),)

    graph.set_state(after)
    piece = load_fragment(graph.fragment([node.id]))
    assert piece.nodes[node.id].outputs == (("vocals", "Vocals"), ("instrum", "Instrumental"))
    (new_id,) = graph.paste(piece, 480, 0)
    assert graph.nodes[new_id].outputs == graph.nodes[node.id].outputs
    assert graph.nodes[new_id].values["model"] == "40"


@pytest.mark.parametrize("outputs", ["vocals", [["vocals"]], [["vocals", 1]], [["a/b", "A"]]])
def test_fragments_with_invalid_outputs_are_refused(outputs):
    data = {"format": "stemgraph-nodes", "nodes": [{"id": 1, "type": "mvsep", "x": 0, "y": 0, "values": {},
                                                     "outputs": outputs}], "connections": []}
    assert load_fragment(data) is None


def test_suboptions_are_the_fields_another_shows_or_hides():
    def suboptions(key):
        fields = NODE_TYPES[key].fields
        return [name for name in fields if is_suboption(fields, name)]

    assert suboptions("align") == ["precision", "drift", "whiten", "polarity"]
    assert suboptions("subtract") == ["alignment", "precision", "drift", "whiten"]  # not Match level
    assert suboptions("gain") == []


def test_0_1_0_match_levels_paste_as_subtracts_that_match_without_aligning():
    nodes = [{"id": i, "type": key, "x": 0, "y": 0, "values": {}}
             for i, key in {1: "input", 2: "input", 3: "match", 4: "output"}.items()]
    data = {"format": "stemgraph-nodes", "nodes": nodes,
            "connections": [[1, 0, 3, 0], [2, 0, 3, 1], [3, 0, 4, 0]]}
    piece = load_fragment(data)
    assert piece.nodes[3].type_key == "subtract" and piece.nodes[3].values == {"align": "off"}
    assert piece.connections == {Connection(1, 0, 3, 0), Connection(2, 0, 3, 1), Connection(3, 1, 4, 0)}
    assert data["nodes"][2]["type"] == "match"  # the data itself is left alone
