import pytest

from graph import EXACT, GRID, RATES, SETTINGS, SOXR_QUALITY, Connection, Graph, load_fragment


def make(*type_keys):
    graph = Graph()
    return graph, [graph.add_node(key, 0, 0).id for key in type_keys]


def test_positions_snap_to_grid():
    graph = Graph()
    node = graph.add_node("output", GRID * 2 + 7, GRID * 3 - 4)
    assert (node.x, node.y) == (GRID * 2, GRID * 3)
    graph.move_node(node.id, 13, -29)
    assert (node.x, node.y) == (GRID, -GRID)


def test_connect_output_to_input():
    graph, (file, out) = make("input", "output")
    connection = graph.connect(file, 0, out, 0)
    assert connection is not None
    assert graph.connections == {connection}


def test_output_can_fan_out():
    graph, (file, out1, out2) = make("input", "output", "output")
    graph.connect(file, 0, out1, 0)
    graph.connect(file, 0, out2, 0)
    assert len(graph.connections) == 2


def test_new_wire_replaces_wire_on_occupied_input():
    graph, (file1, file2, out) = make("input", "input", "output")
    graph.connect(file1, 0, out, 0)
    replacement = graph.connect(file2, 0, out, 0)
    assert graph.connections == {replacement}


def test_rejects_invalid_ports_and_same_node():
    graph, (file, split, out) = make("input", "split_mid_side", "output")
    assert graph.connect(file, 1, split, 0) is None  # no such output
    assert graph.connect(file, 0, split, 1) is None  # no such input
    assert graph.connect(out, 0, file, 0) is None    # output node has no outputs
    assert graph.connect(split, 0, split, 0) is None
    assert graph.connect(file, 0, 999, 0) is None
    assert graph.connections == set()


def test_rejects_cycles():
    graph, (a, b, c) = make("split_mid_side", "split_mid_side", "split_mid_side")
    graph.connect(a, 0, b, 0)
    graph.connect(b, 1, c, 0)
    assert graph.connect(c, 0, a, 0) is None
    assert len(graph.connections) == 2


def test_rejected_connection_keeps_existing_wire():
    graph, (a, b) = make("split_mid_side", "split_mid_side")
    original = graph.connect(a, 0, b, 0)
    graph.connect(b, 0, a, 0)  # would be a cycle
    assert graph.connections == {original}


def test_removing_node_removes_its_wires():
    graph, (file, split, out) = make("input", "split_mid_side", "output")
    graph.connect(file, 0, split, 0)
    keep = graph.connect(split, 0, out, 0)
    graph.remove_node(file)
    assert file not in graph.nodes
    assert graph.connections == {keep}


def test_set_value():
    graph, (inp, out) = make("input", "output")
    graph.set_value(inp, "name", "Song A")
    graph.set_value(inp, "file", "C:/music/song.wav")
    graph.set_value(out, "name", "Monitor")
    assert graph.nodes[inp].values == {"name": "Song A", "file": "C:/music/song.wav"}
    assert graph.nodes[out].values == {"name": "Monitor"}


def test_set_value_rejects_unknown_field():
    graph, (out,) = make("output")
    with pytest.raises(ValueError):
        graph.set_value(out, "file", "song.wav")


def test_disconnect():
    graph, (file, out) = make("input", "output")
    connection = graph.connect(file, 0, out, 0)
    graph.disconnect(connection)
    assert graph.connections == set()


def test_add_node_with_saved_id():
    graph = Graph()
    graph.add_node("output", 0, 0, node_id=5)
    assert graph.add_node("output", 0, 0).id == 6
    with pytest.raises(ValueError):
        graph.add_node("output", 0, 0, node_id=5)


def test_algorithm_is_a_choice():
    graph = Graph()
    split = graph.add_node("split_mid_side", 0, 0)
    graph.set_value(split.id, "algorithm", "mid_side")
    assert split.values["algorithm"] == "mid_side"
    graph.set_value(split.id, "algorithm", "")  # Auto
    with pytest.raises(ValueError):
        graph.set_value(split.id, "algorithm", "fancy")


def test_invert_channels_is_a_choice_defaulting_to_both():
    graph = Graph()
    invert = graph.add_node("invert", 0, 0)
    assert invert.choice("channels") == ""  # Both: a plain choice, not Auto
    graph.set_value(invert.id, "channels", "left")
    assert invert.choice("channels") == "left"
    graph.set_value(invert.id, "channels", "right")
    with pytest.raises(ValueError):
        graph.set_value(invert.id, "channels", "middle")


def test_auto_resolves_to_its_current_choice():
    graph = Graph()
    split = graph.add_node("split_mid_side", 0, 0)
    assert split.choice("algorithm") == "paulus_torcoli"
    graph.set_value(split.id, "algorithm", "mid_side")
    assert split.choice("algorithm") == "mid_side"


def test_align_has_reference_and_audio_inputs_and_its_choices():
    graph = Graph()
    align = graph.add_node("align", 0, 0)
    assert align.type.inputs == ("reference", "audio") and align.type.outputs == ("audio",)  # as a Subtract's
    assert align.choice("alignment") == "gcc_phat"  # Auto
    assert align.choice("precision") == ""  # Sub-sample
    assert align.choice("polarity") == ""  # Match: a plain choice, not Auto
    assert align.choice("drift") == ""  # Drift correction: Fast
    assert align.shown_fields() == ("alignment",)  # Auto stands for the default settings too
    graph.set_value(align.id, "alignment", "gcc_phat")
    assert align.shown_fields() == ("alignment", "drift", "polarity")  # Precision only matters without drift
    graph.set_value(align.id, "drift", "exhaustive")
    assert align.choice("drift") == "exhaustive" and align.shown_fields() == ("alignment", "drift", "polarity")
    graph.set_value(align.id, "drift", "off")  # None
    assert align.choice("drift") == "off" and align.shown_fields() == ("alignment", "drift", "precision", "polarity")
    with pytest.raises(ValueError):
        graph.set_value(align.id, "drift", "yes")
    graph.set_value(align.id, "precision", "whole_sample")
    assert align.choice("precision") == "whole_sample"
    with pytest.raises(ValueError):
        graph.set_value(align.id, "precision", "half_sample")
    graph.set_value(align.id, "alignment", "cross_correlation")
    assert align.choice("alignment") == "cross_correlation"
    graph.set_value(align.id, "polarity", "keep")
    assert align.choice("polarity") == "keep" and align.choice("precision") == "whole_sample"
    with pytest.raises(ValueError):
        graph.set_value(align.id, "alignment", "mid_side")  # the split's choices aren't the align's
    with pytest.raises(ValueError):
        graph.set_value(align.id, "polarity", "flip")


def test_choosing_auto_resets_and_hides_the_alignment_settings():
    graph = Graph()
    align = graph.add_node("align", 0, 0)
    graph.set_value(align.id, "alignment", "cross_correlation")
    graph.set_value(align.id, "drift", "off")
    graph.set_value(align.id, "precision", "whole_sample")
    graph.set_value(align.id, "polarity", "keep")
    graph.set_value(align.id, "alignment", "")
    assert align.values == {"alignment": ""} and align.shown_fields() == ("alignment",)
    graph.set_value(align.id, "alignment", "gcc_phat")  # shows the settings Auto was using
    assert align.shown_fields() == ("alignment", "drift", "polarity") and align.choice("drift") == ""
    align.values.update(alignment="", polarity="keep")  # a hidden value isn't in effect
    assert align.choice("polarity") == "" and align.shown_fields() == ("alignment",)


def test_subtract_aligns_first_unless_unchecked_which_hides_the_algorithm():
    graph = Graph()
    subtract = graph.add_node("subtract", 0, 0)
    assert subtract.type.inputs == ("audio", "minus") and subtract.type.outputs == ("audio", "subtracted")
    assert subtract.is_on("align") and subtract.shown_fields() == ("align", "alignment")
    assert subtract.choice("alignment") == "gcc_phat"  # the same choices as an Align
    assert subtract.choice("precision") == "" and subtract.choice("drift") == ""
    graph.set_value(subtract.id, "alignment", "gcc_phat")
    assert subtract.shown_fields() == ("align", "alignment", "drift")
    graph.set_value(subtract.id, "drift", "off")
    assert subtract.shown_fields() == ("align", "alignment", "drift", "precision")
    graph.set_value(subtract.id, "align", "off")
    assert not subtract.is_on("align") and subtract.shown_fields() == ("align",)
    graph.set_value(subtract.id, "align", "")
    assert subtract.is_on("align")
    with pytest.raises(ValueError):
        graph.set_value(subtract.id, "align", "yes")
    with pytest.raises(ValueError):
        graph.set_value(subtract.id, "polarity", "keep")  # always matched


# --- Undo state ---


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


def test_settings_default_to_very_high_quality_resampling():
    graph = Graph()
    assert graph.setting("resampling") == "" and SOXR_QUALITY[""] == "VHQ"
    # Worst to best, like the sample rates: the default, High, then Exact.
    assert [value for value, _, _ in SETTINGS["resampling"]] == ["low", "medium", "", EXACT]


def test_the_sample_rate_defaults_to_44_1_khz_and_every_choice_has_a_rate():
    assert RATES[Graph().setting("rate")] == 44100
    assert sorted(RATES) == sorted(value for value, _, _ in SETTINGS["rate"])


def test_every_resampling_choice_but_exact_is_a_soxr_preset():
    choices = [value for value, _, _ in SETTINGS["resampling"]]
    assert sorted(choices) == sorted([*SOXR_QUALITY, EXACT])


def test_set_setting_rejects_unknown_settings_and_choices():
    graph = Graph()
    graph.set_setting("resampling", EXACT)
    assert graph.setting("resampling") == EXACT
    with pytest.raises(ValueError):
        graph.set_setting("resampling", "best")
    with pytest.raises(ValueError):
        graph.set_setting("dither", "")
    assert graph.setting("resampling") == EXACT


def test_state_includes_settings_and_leaves_out_defaults():
    graph = Graph()
    untouched = graph.state()
    graph.set_setting("resampling", EXACT)
    changed = graph.state()
    assert changed != untouched
    graph.set_setting("resampling", "")
    assert graph.state() == untouched  # back on the default counts as never set
    graph.set_state(changed)
    assert graph.setting("resampling") == EXACT


def test_copy_and_paste_leave_settings_alone():
    graph, (file,) = make("input")
    graph.set_setting("resampling", EXACT)
    other = Graph()
    other.paste(load_fragment(graph.fragment([file])), 0, 0)
    assert other.setting("resampling") == ""


def test_set_state_restores_nodes_values_and_connections():
    graph, (file, out) = make("input", "output")
    graph.set_value(file, "name", "Song")
    graph.connect(file, 0, out, 0)
    state = graph.state()
    graph.remove_node(file)
    graph.move_node(out, 240, 0)
    graph.set_state(state)
    assert graph.state() == state
    assert graph.nodes[file].values == {"name": "Song"}
    assert graph.add_node("output", 0, 0).id == 3  # ids already handed out aren't reused


# --- Copy and paste ---


def pasted(graph: Graph, source: Graph, ids, x=0, y=0) -> list:
    piece = load_fragment(source.fragment(ids))
    return [graph.nodes[i] for i in graph.paste(piece, x, y)]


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
    {"format": "stemgraph-nodes", "version": 3, "nodes": [{"id": 1, "type": "output", "x": 0, "y": 0, "values": {}}],
     "connections": []},  # from a newer version
    {"format": "stemgraph-nodes", "version": "2", "nodes": [{"id": 1, "type": "output", "x": 0, "y": 0,
                                                             "values": {}}], "connections": []},
])
def test_load_fragment_rejects_invalid_data(data):
    assert load_fragment(data) is None


def test_pasting_an_align_copied_from_an_older_version_keeps_its_wires():
    """Before version 2, an Align's inputs were audio then reference; they're now reference then audio."""
    graph, (stem, song, align) = make("input", "input", "align")
    graph.connect(song, 0, align, 0)  # reference
    graph.connect(stem, 0, align, 1)  # audio
    data = graph.fragment([stem, song, align])
    assert data["version"] == 2 and load_fragment(data).connections == graph.connections
    old = {**data, "connections": [[stem, 0, align, 0], [song, 0, align, 1]]}
    del old["version"]
    assert load_fragment(old).connections == graph.connections


def test_add_source_appends_and_skips_what_is_already_connected():
    graph, (a, b, mix, out) = make("input", "input", "mix", "output")
    graph.connect(mix, 0, out, 0)
    assert graph.add_source(a, 0, mix) == Connection(a, 0, mix, 0)
    assert graph.add_source(b, 0, mix) == Connection(b, 0, mix, 1)
    assert graph.add_source(a, 0, mix) is None  # already feeds it
    assert graph.add_source(mix, 0, mix) is None
    assert len(graph.sources(mix)) == 2
