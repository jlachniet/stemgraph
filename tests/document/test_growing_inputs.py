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


def test_align_grows_audio_inputs_each_with_an_output_beside_it():
    graph, (ref, a, b, align) = make("input", "input", "input", "align")
    assert graph.input_count(align) == 2 and graph.output_labels(align) == ("audio",)  # beside the empty audio
    graph.connect(ref, 0, align, 0)
    assert graph.input_count(align) == 2 and graph.output_labels(align) == ("audio",)  # the reference has no output
    assert graph.add_source(a, 0, align) == Connection(a, 0, align, 1)
    assert graph.add_source(b, 0, align) == Connection(b, 0, align, 2)
    assert graph.input_count(align) == 4 and graph.output_labels(align) == ("audio", "audio", "audio")
    assert [graph.output_row(align, i) for i in range(3)] == [1, 2, 3]  # beside its input
    assert [graph.output_input(align, i) for i in range(3)] == [1, 2, 3]
    assert graph.connect(a, 0, align, 4) is None  # only the empty input below the connected ones exists


def test_a_wire_from_an_aligns_empty_input_stays_with_it_until_it_is_connected():
    graph, (ref, a, b, align, out) = make("input", "input", "input", "align", "output")
    graph.connect(ref, 0, align, 0)
    graph.connect(a, 0, align, 1)
    graph.connect(align, 1, out, 0)  # beside the empty input
    graph.disconnect(Connection(a, 0, align, 1))
    assert graph.sources(out) == [Connection(align, 0, out, 0)]  # moved up with the empty input
    graph.connect(b, 0, align, 1)
    assert graph.sources(out) == [Connection(align, 0, out, 0)]  # now b, aligned
    assert graph.output_labels(align) == ("audio", "audio")


def test_a_wire_from_an_aligns_empty_input_follows_it_when_several_inputs_go_at_once():
    graph, (ref, a, b, align, out) = make("input", "input", "input", "align", "output")
    graph.connect(ref, 0, align, 0)
    graph.connect(a, 0, align, 1)
    graph.connect(b, 0, align, 2)
    graph.connect(a, 0, align, 3)
    graph.connect(align, 3, out, 0)
    graph.remove_node(a)
    assert graph.sources(align) == [Connection(ref, 0, align, 0), Connection(b, 0, align, 1)]
    assert graph.sources(out) == [Connection(align, 1, out, 0)]


def test_subtract_grows_minus_inputs_each_with_a_subtracted_output_beside_it():
    graph, (song, a, b, subtract) = make("input", "input", "input", "subtract")
    assert graph.output_labels(subtract) == ("audio",)
    graph.connect(song, 0, subtract, 0)
    graph.connect(a, 0, subtract, 1)
    graph.connect(b, 0, subtract, 2)
    assert graph.output_labels(subtract) == ("audio", "subtracted", "subtracted")
    assert [graph.output_row(subtract, i) for i in range(3)] == [0, 1, 2]
    assert [graph.output_input(subtract, i) for i in range(3)] == [None, 1, 2]


def test_removing_a_growing_input_moves_the_outputs_below_it_up_with_their_wires():
    graph, (ref, a, b, c, align, out_a, out_b, out_c) = make(
        "input", "input", "input", "input", "align", "output", "output", "output")
    graph.connect(ref, 0, align, 0)
    for index, (source, out) in enumerate(((a, out_a), (b, out_b), (c, out_c))):
        graph.connect(source, 0, align, 1 + index)
        graph.connect(align, index, out, 0)
    graph.disconnect(Connection(a, 0, align, 1))
    assert graph.sources(align) == [Connection(ref, 0, align, 0), Connection(b, 0, align, 1),
                                    Connection(c, 0, align, 2)]  # the reference stays put
    assert graph.sources(out_a) == []  # its output went with its input
    assert graph.sources(out_b) == [Connection(align, 0, out_b, 0)]
    assert graph.sources(out_c) == [Connection(align, 1, out_c, 0)]
    graph.remove_node(ref)  # a fixed input: nothing moves
    assert graph.sources(out_c) == [Connection(align, 1, out_c, 0)]


def test_a_removed_output_closes_the_gap_it_leaves_downstream():
    graph, (ref, a, b, first, second, mix) = make("input", "input", "input", "align", "align", "mix")
    graph.connect(ref, 0, first, 0)
    graph.connect(a, 0, first, 1)
    graph.connect(b, 0, second, 0)
    graph.connect(first, 0, second, 1)  # first's output, aligned again
    graph.connect(b, 0, mix, 0)
    graph.connect(second, 0, mix, 1)
    graph.remove_node(a)  # takes first's output, so second's audio, so second's output
    assert graph.output_labels(first) == ("audio",) and graph.output_labels(second) == ("audio",)  # the empty ones'
    assert graph.sources(mix) == [Connection(b, 0, mix, 0)] and graph.input_count(mix) == 2


def test_in_order_connects_inputs_before_the_outputs_they_make():
    graph = Graph()
    out = graph.add_node("output", 0, 0)  # a lower id than the Align feeding it
    ref, song = graph.add_node("input", 0, 0), graph.add_node("input", 0, 0)
    align = graph.add_node("align", 0, 0)
    graph.connect(ref.id, 0, align.id, 0)
    graph.connect(song.id, 0, align.id, 1)
    graph.connect(align.id, 0, out.id, 0)
    copy = Graph()
    pasted(copy, graph, graph.nodes)
    assert len(copy.connections) == 3
    with pytest.raises(ValueError):
        in_order([[1, 0, 2, 0], [2, 0, 1, 0]])


def test_copying_an_align_without_some_sources_drops_their_outputs():
    graph, (ref, a, b, align, out_a, out_b) = make("input", "input", "input", "align", "output", "output")
    graph.connect(ref, 0, align, 0)
    graph.connect(a, 0, align, 1)
    graph.connect(b, 0, align, 2)
    graph.connect(align, 0, out_a, 0)
    graph.connect(align, 1, out_b, 0)
    copy = Graph()
    new_b, new_align, new_out_a, new_out_b = pasted(copy, graph, [b, align, out_a, out_b])
    assert copy.sources(new_align.id) == [Connection(new_b.id, 0, new_align.id, 1)]
    assert copy.sources(new_out_b.id) == [Connection(new_align.id, 0, new_out_b.id, 0)]
    assert copy.sources(new_out_a.id) == []
