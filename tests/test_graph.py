import pytest

from graph import (
    EXACT,
    GRID,
    NODE_TYPES,
    RATES,
    SETTINGS,
    SOXR_QUALITY,
    Connection,
    Graph,
    in_order,
    is_suboption,
    level_value,
    load_fragment,
    pan_value,
)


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


def test_map_channels_defaults_to_left_and_right_as_they_are():
    graph = Graph()
    channels = graph.add_node("map_channels", 0, 0)
    assert (channels.choice("left"), channels.choice("right")) == ("", "")
    graph.set_value(channels.id, "left", "right")
    graph.set_value(channels.id, "right", "mono")
    assert (channels.choice("left"), channels.choice("right")) == ("right", "mono")
    with pytest.raises(ValueError):
        graph.set_value(channels.id, "left", "left")  # the default is stored as ""
    with pytest.raises(ValueError):
        graph.set_value(channels.id, "right", "middle")


def test_gain_is_a_level_in_db_defaulting_to_0():
    graph = Graph()
    gain = graph.add_node("gain", 0, 0)
    assert gain.level("gain") == 0
    for value, db in [("-6", -6), ("2.5", 2.5), ("-60", -60), ("24", 24), ("", 0)]:
        graph.set_value(gain.id, "gain", value)
        assert gain.level("gain") == db
    for value in ["-60.5", "24.1", "loud", "nan", "inf", "1e3", "+3", " 3", "3."]:
        with pytest.raises(ValueError):
            graph.set_value(gain.id, "gain", value)


@pytest.mark.parametrize("db, value", [(0, ""), (-0.04, ""), (-6, "-6"), (2.5, "2.5"), (2.46, "2.5"), (-60, "-60")])
def test_level_value_rounds_and_drops_trailing_zeros(db, value):
    assert level_value(db) == value


def test_pan_is_a_whole_percent_defaulting_to_center():
    graph = Graph()
    pan = graph.add_node("pan", 0, 0)
    assert pan.pan("pan") == 0
    for value, percent in [("-30", -30), ("100", 100), ("-100", -100), ("0", 0), ("", 0)]:
        graph.set_value(pan.id, "pan", value)
        assert pan.pan("pan") == percent
    for value in ["101", "-101", "2.5", "left", "L30", "+3", " 3", "1e2"]:
        with pytest.raises(ValueError):
            graph.set_value(pan.id, "pan", value)
    assert [pan_value(p) for p in (0, -30, 100)] == ["", "-30", "100"]


def test_auto_resolves_to_its_current_choice():
    graph = Graph()
    split = graph.add_node("split_mid_side", 0, 0)
    assert split.choice("algorithm") == "paulus_torcoli"
    graph.set_value(split.id, "algorithm", "mid_side")
    assert split.choice("algorithm") == "mid_side"


def test_align_has_reference_and_audio_inputs_and_its_choices():
    graph = Graph()
    align = graph.add_node("align", 0, 0)
    assert align.type.inputs == ("reference", "audio") and align.type.per_input_output == "audio"
    assert align.choice("alignment") == "drift"  # Auto: drift correction
    assert align.choice("drift") == ""  # Drift mode: Fast
    assert align.choice("precision") == ""  # Sub-sample
    assert align.is_on("whiten")  # GCC-PHAT
    assert align.choice("polarity") == ""  # Match: a plain choice, not Auto
    assert align.shown_fields() == ("alignment",)  # Auto stands for the default settings too
    graph.set_value(align.id, "alignment", "correlation")  # shows the Precision
    assert align.shown_fields() == ("alignment", "precision", "whiten", "polarity")
    graph.set_value(align.id, "precision", "whole_sample")
    assert align.choice("precision") == "whole_sample"
    graph.set_value(align.id, "alignment", "drift")  # shows the Drift mode instead
    assert align.shown_fields() == ("alignment", "drift", "whiten", "polarity")
    assert align.choice("precision") == ""  # hidden, so Sub-sample: a change of speed interpolates every sample
    graph.set_value(align.id, "drift", "exhaustive")
    assert align.choice("drift") == "exhaustive"
    graph.set_value(align.id, "alignment", "correlation")
    assert align.choice("drift") == "" and align.choice("precision") == "whole_sample"
    with pytest.raises(ValueError):
        graph.set_value(align.id, "alignment", "exhaustive")
    with pytest.raises(ValueError):
        graph.set_value(align.id, "drift", "off")
    with pytest.raises(ValueError):
        graph.set_value(align.id, "precision", "half_sample")
    graph.set_value(align.id, "whiten", "off")
    assert not align.is_on("whiten") and align.shown_fields() == ("alignment", "precision", "whiten", "polarity")
    with pytest.raises(ValueError):
        graph.set_value(align.id, "whiten", "yes")
    graph.set_value(align.id, "polarity", "keep")
    assert align.choice("polarity") == "keep"
    with pytest.raises(ValueError):
        graph.set_value(align.id, "alignment", "mid_side")  # the split's choices aren't the align's
    with pytest.raises(ValueError):
        graph.set_value(align.id, "polarity", "flip")


def test_choosing_auto_resets_and_hides_the_alignment_settings():
    graph = Graph()
    align = graph.add_node("align", 0, 0)
    graph.set_value(align.id, "alignment", "correlation")
    graph.set_value(align.id, "precision", "whole_sample")
    graph.set_value(align.id, "alignment", "drift")
    graph.set_value(align.id, "drift", "exhaustive")
    graph.set_value(align.id, "whiten", "off")
    graph.set_value(align.id, "polarity", "keep")
    graph.set_value(align.id, "alignment", "")
    assert align.values == {"alignment": ""} and align.shown_fields() == ("alignment",)
    graph.set_value(align.id, "alignment", "drift")  # shows the settings Auto was using
    assert align.shown_fields() == ("alignment", "drift", "whiten", "polarity")
    assert align.choice("drift") == "" and align.is_on("whiten")
    align.values.update(alignment="", drift="exhaustive", whiten="off", polarity="keep")  # hidden: not in effect
    assert align.choice("drift") == "" and align.is_on("whiten") and align.choice("polarity") == ""
    assert align.shown_fields() == ("alignment",)


def test_subtract_aligns_first_unless_unchecked_which_hides_the_algorithm():
    graph = Graph()
    subtract = graph.add_node("subtract", 0, 0)
    assert subtract.type.inputs == ("audio", "minus") and subtract.type.outputs == ("audio",)
    assert subtract.type.per_input_output == "subtracted"
    assert subtract.is_on("align") and subtract.shown_fields() == ("align", "alignment", "match")
    assert subtract.choice("alignment") == "drift" and subtract.choice("drift") == ""  # the same choices as an Align
    assert subtract.choice("precision") == "" and subtract.is_on("whiten")
    graph.set_value(subtract.id, "alignment", "correlation")
    assert subtract.shown_fields() == ("align", "alignment", "precision", "whiten", "match")
    graph.set_value(subtract.id, "alignment", "drift")
    assert subtract.shown_fields() == ("align", "alignment", "drift", "whiten", "match")
    graph.set_value(subtract.id, "align", "off")
    assert not subtract.is_on("align") and subtract.shown_fields() == ("align", "match")
    graph.set_value(subtract.id, "align", "")
    assert subtract.is_on("align")
    with pytest.raises(ValueError):
        graph.set_value(subtract.id, "align", "yes")
    with pytest.raises(ValueError):
        graph.set_value(subtract.id, "polarity", "keep")  # always matched


def test_subtract_matches_the_level_unless_unchecked_which_hides_nothing():
    graph = Graph()
    subtract = graph.add_node("subtract", 0, 0)
    assert subtract.is_on("match")
    graph.set_value(subtract.id, "match", "off")
    assert not subtract.is_on("match") and subtract.shown_fields() == ("align", "alignment", "match")
    with pytest.raises(ValueError):
        graph.set_value(subtract.id, "match", "yes")


def test_match_level_has_reference_and_audio_inputs_and_no_fields():
    match = Graph().add_node("match", 0, 0)
    assert match.type.title == "Match Level" and match.type.fields == ()
    assert match.type.inputs == ("reference", "audio") and match.type.outputs == ("audio",)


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


def test_align_grows_audio_inputs_each_with_an_output_beside_it():
    graph, (ref, a, b, align) = make("input", "input", "input", "align")
    assert graph.input_count(align) == 2 and graph.output_labels(align) == ()  # reference and an empty audio
    graph.connect(ref, 0, align, 0)
    assert graph.input_count(align) == 2 and graph.output_labels(align) == ()  # the reference has no output
    assert graph.add_source(a, 0, align) == Connection(a, 0, align, 1)
    assert graph.add_source(b, 0, align) == Connection(b, 0, align, 2)
    assert graph.input_count(align) == 4 and graph.output_labels(align) == ("audio", "audio")
    assert [graph.output_row(align, i) for i in range(2)] == [1, 2]  # beside its input
    assert [graph.output_input(align, i) for i in range(2)] == [1, 2]
    assert graph.connect(a, 0, align, 4) is None  # only the empty input below the connected ones exists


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
    assert graph.output_labels(first) == () and graph.output_labels(second) == ()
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


# --- Dynamic outputs (Separate) ---


def separated(graph: Graph, outputs):
    node = graph.add_node("mvsep", 0, 0)
    graph.set_outputs(node.id, outputs)
    return node


def test_dynamic_outputs_set_the_ports():
    graph = Graph()
    node = separated(graph, [("vocals", "Vocals"), ("instrum", "Instrumental")])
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
    node = separated(graph, [("vocals", "Vocals"), ("instrum", "Instrumental"), ("other", "Other")])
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
    node = separated(graph, [("vocals", "Vocals")])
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
