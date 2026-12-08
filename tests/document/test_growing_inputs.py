import pytest

from document.graph import Graph
from document.node import Connection
from document.saved_graph import in_order
from graph_helpers import make, pasted


def test_mix_inputs_grow_with_one_empty_input():
    graph, (a, b, mix) = make("input", "input", "mix")
    assert graph.input_count(mix) == 1  # just the empty one for adding to
    assert graph.connect(a, 0, mix, 1) is None  # only the empty input below the connected ones exists
    graph.connect(a, 0, mix, 0)
    assert graph.input_count(mix) == 2
    graph.connect(b, 0, mix, 1)
    assert graph.input_count(mix) == 3
    graph.connect(b, 0, mix, 0)  # onto a connected input: replaces that wire
    assert graph.input_count(mix) == 3


def test_mix_closes_gaps():
    graph, (a, b, c, mix) = make("input", "input", "input", "mix")
    for index, source in enumerate((a, b, c)):
        graph.connect(source, 0, mix, index)
    graph.disconnect(Connection(a, 0, mix, 0))
    assert graph.sources(mix) == [Connection(b, 0, mix, 0), Connection(c, 0, mix, 1)]
    graph.remove_node(c)
    assert graph.sources(mix) == [Connection(b, 0, mix, 0)] and graph.input_count(mix) == 2
    assert graph.nodes[mix].values == {}


def test_removing_several_wires_into_a_mix_at_once_removes_each():
    graph, (a, b, c, mix) = make("input", "input", "input", "mix")
    for index, source in enumerate((a, b, c)):
        graph.connect(source, 0, mix, index)
    graph.remove((), [Connection(a, 0, mix, 0), Connection(b, 0, mix, 1)])
    assert graph.sources(mix) == [Connection(c, 0, mix, 0)]


def test_mix_has_no_signs():
    graph, (mix,) = make("mix")
    with pytest.raises(ValueError):
        graph.set_value(mix, "signs", "-")


def test_copying_a_mix_without_some_sources_closes_its_gaps():
    graph, (a, b, c, mix) = make("input", "input", "input", "mix")
    for index, source in enumerate((a, b, c)):
        graph.connect(source, 0, mix, index)
    copy = Graph()
    new_c, new_mix = pasted(copy, graph, [c, mix])
    assert copy.sources(new_mix.id) == [Connection(new_c.id, 0, new_mix.id, 0)]


def test_match_stems_grows_stem_inputs_each_with_an_output_beside_it():
    graph, (mix, a, b, node) = make("input", "input", "input", "match_stems")
    assert graph.input_count(node) == 2 and graph.output_labels(node) == ("residual",)
    graph.connect(mix, 0, node, 0)
    assert graph.input_count(node) == 2 and graph.output_labels(node) == ("residual",)  # the mix has no output
    assert graph.add_source(a, 0, node) == Connection(a, 0, node, 1)
    assert graph.add_source(b, 0, node) == Connection(b, 0, node, 2)
    assert graph.input_count(node) == 4 and graph.output_labels(node) == ("residual", "stem", "stem")
    assert [graph.output_row(node, i) for i in range(3)] == [0, 1, 2]  # a stem's beside its input
    assert [graph.output_input(node, i) for i in range(3)] == [None, 1, 2]
    assert graph.connect(a, 0, node, 4) is None  # only the empty input below the connected ones exists


def test_removing_a_growing_input_moves_the_outputs_below_it_up_with_their_wires():
    graph, (mix, a, b, c, node, out_a, out_b, out_c) = make(
        "input", "input", "input", "input", "match_stems", "output", "output", "output")
    graph.connect(mix, 0, node, 0)
    for index, (source, out) in enumerate(((a, out_a), (b, out_b), (c, out_c))):
        graph.connect(source, 0, node, 1 + index)
        graph.connect(node, 1 + index, out, 0)
    graph.disconnect(Connection(a, 0, node, 1))
    assert graph.sources(node) == [Connection(mix, 0, node, 0), Connection(b, 0, node, 1),
                                   Connection(c, 0, node, 2)]  # the mix stays put
    assert graph.sources(out_a) == []  # its output went with its input
    assert graph.sources(out_b) == [Connection(node, 1, out_b, 0)]
    assert graph.sources(out_c) == [Connection(node, 2, out_c, 0)]
    graph.remove_node(mix)  # a fixed input: nothing moves
    assert graph.sources(out_c) == [Connection(node, 2, out_c, 0)]


def test_a_removed_output_closes_the_gap_it_leaves_downstream():
    graph, (mix, a, b, first, second, out) = make("input", "input", "input", "match_stems", "match_stems", "mix")
    graph.connect(mix, 0, first, 0)
    graph.connect(a, 0, first, 1)
    graph.connect(b, 0, second, 0)
    graph.connect(first, 1, second, 1)  # first's stem, matched again
    graph.connect(b, 0, out, 0)
    graph.connect(second, 1, out, 1)
    graph.remove_node(a)  # takes first's stem, so second's stem input, so its output
    assert graph.output_labels(first) == ("residual",) and graph.output_labels(second) == ("residual",)
    assert graph.sources(out) == [Connection(b, 0, out, 0)] and graph.input_count(out) == 2


def test_in_order_connects_inputs_before_the_outputs_they_make():
    graph = Graph()
    out = graph.add_node("output", 0, 0)  # a lower id than the Match Stems to Mix feeding it
    mix, stem = graph.add_node("input", 0, 0), graph.add_node("input", 0, 0)
    node = graph.add_node("match_stems", 0, 0)
    graph.connect(mix.id, 0, node.id, 0)
    graph.connect(stem.id, 0, node.id, 1)
    graph.connect(node.id, 1, out.id, 0)
    copy = Graph()
    pasted(copy, graph, graph.nodes)
    assert len(copy.connections) == 3
    with pytest.raises(ValueError):
        in_order([[1, 0, 2, 0], [2, 0, 1, 0]])


def test_copying_a_match_stems_without_some_stems_drops_their_outputs():
    graph, (mix, a, b, node, out_a, out_b) = make("input", "input", "input", "match_stems", "output", "output")
    graph.connect(mix, 0, node, 0)
    graph.connect(a, 0, node, 1)
    graph.connect(b, 0, node, 2)
    graph.connect(node, 1, out_a, 0)
    graph.connect(node, 2, out_b, 0)
    copy = Graph()
    new_b, new_node, new_out_a, new_out_b = pasted(copy, graph, [b, node, out_a, out_b])
    assert copy.sources(new_node.id) == [Connection(new_b.id, 0, new_node.id, 1)]
    assert copy.sources(new_out_b.id) == [Connection(new_node.id, 1, new_out_b.id, 0)]
    assert copy.sources(new_out_a.id) == []
