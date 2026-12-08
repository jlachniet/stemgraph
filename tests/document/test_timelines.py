import pytest

from document.timelines import all_known_aligned, known_aligned, stem_alignment, timeline
from graph_helpers import make


def test_audio_from_one_input_is_on_its_timeline_and_from_another_is_not():
    graph, (song, other, node) = make("input", "input", "match_stems")
    graph.connect(song, 0, node, 0)
    graph.connect(song, 0, node, 1)
    graph.connect(other, 0, node, 2)
    assert timeline(graph, song, 0) == ("node", song) != timeline(graph, other, 0)
    assert known_aligned(graph, node, 1) and not known_aligned(graph, node, 2)


@pytest.mark.parametrize("key, index", [("mvsep", 0), ("split_mid_side", 0), ("map_channels", 0), ("invert", 0),
                                        ("gain", 0), ("pan", 0), ("level_match", 1), ("eq_match", 1),
                                        ("dynamics_match", 1), ("mastering_match", 1)])
def test_nodes_that_dont_move_audio_in_time_keep_its_timeline(key, index):
    graph, (song, other, node) = make("input", "input", key)
    graph.connect(song, 0, node, index)
    if index:
        graph.connect(other, 0, node, 0)  # the reference
    assert timeline(graph, node, 0) == timeline(graph, song, 0)


def test_matching_the_phase_in_each_band_moves_audio_onto_the_references_timeline():
    graph, (song, other, eq, mastering) = make("input", "input", "eq_match", "mastering_match")
    for node in (eq, mastering):
        graph.connect(song, 0, node, 0)
        graph.connect(other, 0, node, 1)
        graph.set_value(node, "phase", "bands")
        assert timeline(graph, node, 0) == timeline(graph, song, 0)
    graph.set_value(mastering, "eq", "off")  # its phase is then not in effect
    assert timeline(graph, mastering, 0) == timeline(graph, other, 0)


def test_a_mix_is_on_its_inputs_timeline_if_they_share_one_otherwise_its_own():
    graph, (song, other, gain, mix) = make("input", "input", "gain", "mix")
    graph.connect(song, 0, gain, 0)
    assert timeline(graph, mix, 0) is None  # nothing connected
    graph.connect(song, 0, mix, 0)
    graph.connect(gain, 0, mix, 1)
    assert timeline(graph, mix, 0) == timeline(graph, song, 0)
    graph.connect(other, 0, mix, 2)
    assert timeline(graph, mix, 0) == ("node", mix)


def test_a_match_stems_outputs_are_all_on_the_mixs_timeline():
    graph, (song, other, node) = make("input", "input", "match_stems")
    graph.connect(song, 0, node, 0)
    graph.connect(other, 0, node, 1)
    assert timeline(graph, node, 0) == timeline(graph, node, 1) == timeline(graph, song, 0)


def test_unconnected_audio_is_never_known_to_be_aligned():
    graph, (gain, node) = make("gain", "match_stems")
    assert timeline(graph, gain, 0) is None
    graph.connect(gain, 0, node, 1)
    assert not known_aligned(graph, node, 1) and not all_known_aligned(graph, node)


def test_auto_aligns_only_the_stems_not_known_to_be_aligned():
    graph, (song, other, separated, node) = make("input", "input", "mvsep", "match_stems")
    graph.set_outputs(separated, [("vocals", "Vocals")])
    graph.connect(song, 0, separated, 0)
    graph.connect(song, 0, node, 0)
    graph.connect(separated, 0, node, 1)
    assert stem_alignment(graph, graph.nodes[node], 1) is None and all_known_aligned(graph, node)
    graph.connect(other, 0, node, 2)
    assert stem_alignment(graph, graph.nodes[node], 2) == "drift" and not all_known_aligned(graph, node)
    graph.set_value(node, "alignment", "correlation")  # a method chosen by name always aligns
    assert stem_alignment(graph, graph.nodes[node], 1) == "correlation"
    graph.set_value(node, "alignment", "aligned")  # and Already aligned never does
    assert stem_alignment(graph, graph.nodes[node], 2) is None
