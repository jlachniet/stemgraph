import json

import pytest

from document.graph import Graph
from document.project import ProjectError, ViewState, dumps, loads
from project_helpers import project_text


def test_settings_round_trip_and_defaults_are_not_saved():
    graph = Graph()
    graph.set_setting("resampling", "exact")
    graph.set_setting("rate", "96000")
    data = json.loads(dumps(graph, ViewState(), "."))
    assert data["settings"] == {"rate": "96000", "resampling": "exact"}
    loaded, _ = loads(json.dumps(data), ".")
    assert loaded.setting("resampling") == "exact" and loaded.setting("rate") == "96000"

    graph.set_setting("resampling", "")
    graph.set_setting("rate", "")
    assert "settings" not in json.loads(dumps(graph, ViewState(), "."))
    assert graph.state() == Graph().state()


def test_project_without_settings_uses_the_defaults():
    graph, _ = loads(project_text(), "p.sgp")
    assert graph.setting("resampling") == "" and graph.setting("rate") == ""


@pytest.mark.parametrize("settings", [[], {"resampling": "best"}, {"resampling": 1}, {"dither": ""},
                                      {"rate": "22050"}, {"rate": 48000}])
def test_rejects_invalid_settings(settings):
    with pytest.raises(ProjectError):
        loads(project_text(settings=settings), "p.sgp")


def test_algorithm_round_trips_and_auto_is_not_saved():
    graph = Graph()
    split = graph.add_node("split_mid_side", 0, 0)
    graph.set_value(split.id, "algorithm", "mid_side")
    loaded, _ = loads(dumps(graph, ViewState(), "."), ".")
    assert loaded.nodes[split.id].values["algorithm"] == "mid_side"

    untouched = Graph()
    untouched.add_node("split_mid_side", 0, 0)
    graph.set_value(split.id, "algorithm", "")  # back to Auto: saves the same as never choosing
    assert "algorithm" not in json.loads(dumps(graph, ViewState(), "."))["nodes"][0]["values"]
    assert graph.state() == untouched.state()


def test_invert_channels_round_trip_and_both_is_not_saved():
    graph = Graph()
    invert = graph.add_node("invert", 0, 0)
    assert json.loads(dumps(graph, ViewState(), "."))["nodes"][0]["values"] == {}
    graph.set_value(invert.id, "channels", "left")
    loaded, _ = loads(dumps(graph, ViewState(), "."), ".")
    assert loaded.nodes[invert.id].values["channels"] == "left"


def test_map_channels_round_trip_and_defaults_are_not_saved():
    graph = Graph()
    channels = graph.add_node("map_channels", 0, 0)
    assert json.loads(dumps(graph, ViewState(), "."))["nodes"][0]["values"] == {}
    graph.set_value(channels.id, "left", "mono")
    graph.set_value(channels.id, "right", "left")
    loaded, _ = loads(dumps(graph, ViewState(), "."), ".")
    assert loaded.nodes[channels.id].values == {"left": "mono", "right": "left"}


def test_align_choices_round_trip_and_defaults_are_not_saved():
    graph = Graph()
    align = graph.add_node("align", 0, 0)
    assert json.loads(dumps(graph, ViewState(), "."))["nodes"][0]["values"] == {}
    graph.set_value(align.id, "alignment", "drift")
    graph.set_value(align.id, "drift", "exhaustive")
    graph.set_value(align.id, "whiten", "")  # checked: not saved
    graph.set_value(align.id, "polarity", "preserve")
    loaded, _ = loads(dumps(graph, ViewState(), "."), ".")
    assert loaded.nodes[align.id].values == {"alignment": "drift", "drift": "exhaustive", "polarity": "preserve"}
    assert loaded.nodes[align.id].choice("drift") == "exhaustive" and loaded.nodes[align.id].is_on("whiten")
    graph.set_value(align.id, "alignment", "correlation")
    graph.set_value(align.id, "precision", "whole_sample")
    graph.set_value(align.id, "whiten", "off")
    loaded, _ = loads(dumps(graph, ViewState(), "."), ".")
    assert loaded.nodes[align.id].choice("alignment") == "correlation"
    assert loaded.nodes[align.id].choice("precision") == "whole_sample" and not loaded.nodes[align.id].is_on("whiten")


def test_subtract_align_first_round_trips_and_checked_is_not_saved():
    graph = Graph()
    subtract = graph.add_node("subtract", 0, 0)
    graph.set_value(subtract.id, "align", "")
    assert json.loads(dumps(graph, ViewState(), "."))["nodes"][0]["values"] == {}
    graph.set_value(subtract.id, "align", "off")
    loaded, _ = loads(dumps(graph, ViewState(), "."), ".")
    assert loaded.nodes[subtract.id].values == {"align": "off"}


def test_subtract_match_level_round_trips_and_checked_is_not_saved():
    graph = Graph()
    subtract = graph.add_node("subtract", 0, 0)
    graph.set_value(subtract.id, "match", "")
    assert json.loads(dumps(graph, ViewState(), "."))["nodes"][0]["values"] == {}
    graph.set_value(subtract.id, "match", "off")
    loaded, _ = loads(dumps(graph, ViewState(), "."), ".")
    assert loaded.nodes[subtract.id].values == {"match": "off"} and not loaded.nodes[subtract.id].is_on("match")


def test_align_match_level_round_trips_and_unchecked_is_not_saved():
    graph = Graph()
    align = graph.add_node("align", 0, 0)
    graph.set_value(align.id, "match_level", "")
    assert json.loads(dumps(graph, ViewState(), "."))["nodes"][0]["values"] == {}
    graph.set_value(align.id, "match_level", "on")
    loaded, _ = loads(dumps(graph, ViewState(), "."), ".")
    assert loaded.nodes[align.id].values == {"match_level": "on"} and loaded.nodes[align.id].is_on("match_level")


def test_rejects_unknown_alignment():
    node = {"id": 1, "type": "align", "x": 0, "y": 0, "values": {"alignment": "fancy"}}
    with pytest.raises(ProjectError):
        loads(project_text(nodes=[node]), ".")


def test_mix_round_trips():
    graph = Graph()
    sources = [graph.add_node("input", 0, 96 * i) for i in range(3)]
    mix = graph.add_node("mix", 240, 0)
    # Wired bottom source first, so the file (sorted by source) doesn't list them in input order.
    for index, source in enumerate(reversed(sources)):
        graph.connect(source.id, 0, mix.id, index)
    loaded, _ = loads(dumps(graph, ViewState(), "."), ".")
    assert loaded.state() == graph.state()


def test_rejects_unknown_algorithm():
    node = {"id": 1, "type": "split_mid_side", "x": 0, "y": 0, "values": {"algorithm": "fancy"}}
    with pytest.raises(ProjectError):
        loads(project_text(nodes=[node]), ".")


def test_mvsep_nodes_keep_their_model_options_and_outputs():
    graph = Graph()
    node = graph.add_node("mvsep", 0, 0)
    for name, value in {"model": "40", "model_name": "BS Roformer", "add_opt1": "171", "add_opt3": "1"}.items():
        graph.set_value(node.id, name, value)
    graph.set_outputs(node.id, [("vocals", "Vocals"), ("instrum", "Instrumental")])
    out = graph.add_node("output", 240, 0)
    graph.connect(node.id, 1, out.id, 0)
    data = json.loads(dumps(graph, ViewState(), "."))
    assert data["nodes"][0]["outputs"] == [["vocals", "Vocals"], ["instrum", "Instrumental"]]
    loaded, _ = loads(json.dumps(data), ".")
    assert loaded.state() == graph.state()


@pytest.mark.parametrize("outputs", [None, "x", [["a/b", "A"]], [["a", "A"], ["a", "B"]]])
def test_rejects_invalid_mvsep_outputs(outputs):
    node = {"id": 1, "type": "mvsep", "x": 0, "y": 0, "values": {}}
    if outputs is not None:
        node["outputs"] = outputs
        with pytest.raises(ProjectError):
            loads(project_text(nodes=[node]), ".")
    else:
        assert loads(project_text(nodes=[node]), ".")[0].nodes[1].outputs == ()


def test_match_eq_settings_round_trip_and_defaults_are_not_saved():
    graph = Graph()
    eq = graph.add_node("eq_match", 0, 0)
    graph.set_value(eq.id, "phase", "bands")
    graph.set_value(eq.id, "resolution", "")
    graph.set_value(eq.id, "max_boost", "")
    assert json.loads(dumps(graph, ViewState(), "."))["nodes"][0]["values"] == {"phase": "bands"}
    graph.set_value(eq.id, "phase", "minimum")
    graph.set_value(eq.id, "resolution", "3")
    graph.set_value(eq.id, "max_boost", "24")
    loaded, _ = loads(dumps(graph, ViewState(), "."), ".")
    assert loaded.nodes[eq.id].values == {"phase": "minimum", "resolution": "3", "max_boost": "24"}


def test_match_mastering_checkboxes_round_trip_and_defaults_are_not_saved():
    graph = Graph()
    mastering = graph.add_node("mastering_match", 0, 0)
    graph.set_value(mastering.id, "eq", "")
    graph.set_value(mastering.id, "dynamics", "off")
    assert json.loads(dumps(graph, ViewState(), "."))["nodes"][0]["values"] == {"dynamics": "off"}
    graph.set_value(mastering.id, "eq", "off")
    loaded, _ = loads(dumps(graph, ViewState(), "."), ".")
    assert loaded.nodes[mastering.id].values == {"eq": "off", "dynamics": "off"}
