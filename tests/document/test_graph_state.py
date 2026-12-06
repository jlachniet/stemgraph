import pytest

from document.field_values import EXACT, RATES, SETTINGS, SOXR_QUALITY
from document.graph import Graph, load_fragment
from graph_helpers import make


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
