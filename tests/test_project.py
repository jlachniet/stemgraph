import json
import os

import pytest

from graph import Connection, Graph
from project import (
    FORMAT,
    VERSION,
    ProjectError,
    ViewState,
    dumps,
    load,
    loads,
    path_from_file,
    path_to_file,
    save,
    snapshot,
)


def sample(project_dir: str) -> Graph:
    graph = Graph()
    inp = graph.add_node("input", 0, 0)
    split = graph.add_node("split_mid_side", 240, 0)
    out = graph.add_node("output", 480, 0)
    graph.set_value(inp.id, "name", "Song")
    graph.set_value(inp.id, "file", f"{project_dir}/stems/song.wav")
    graph.set_value(out.id, "name", "Mid")
    graph.connect(inp.id, 0, split.id, 0)
    graph.connect(split.id, 0, out.id, 0)
    return graph


def project_text(**overrides) -> str:
    data = {"format": FORMAT, "version": VERSION, "nodes": [], "connections": []}
    data.update(overrides)
    return json.dumps(data)


def test_round_trip(tmp_path):
    path = str(tmp_path / "song.sgp")
    graph = sample(tmp_path.as_posix())
    save(graph, ViewState(1.5, 12.5, -48), path)
    loaded, view = load(path)
    assert snapshot(loaded) == snapshot(graph)
    assert view == ViewState(1.5, 12.5, -48)
    data = json.loads(open(path, encoding="utf-8").read())  # plain JSON
    assert data["format"] == FORMAT and "separations" not in data and "alignments" not in data


def test_an_output_left_out_of_builds_stays_left_out(tmp_path):
    path = str(tmp_path / "song.sgp")
    graph = sample(tmp_path.as_posix())
    out = next(n for n in graph.nodes.values() if n.type_key == "output")
    save(graph, ViewState(), path)
    with open(path, encoding="utf-8") as file:  # built, the default, isn't written
        assert all("build" not in node["values"] for node in json.load(file)["nodes"])
    graph.set_value(out.id, "build", "off")
    save(graph, ViewState(), path)
    loaded, _ = load(path)
    assert not loaded.nodes[out.id].builds and snapshot(loaded) == snapshot(graph)


def test_a_file_that_is_not_json_is_not_a_project(tmp_path):
    path = tmp_path / "song.sgp"
    path.write_bytes(bytes([0xFF, 0xFE]) + b" not a project")
    with pytest.raises(ProjectError):
        load(str(path))


def test_audio_paths_are_relative_in_file(tmp_path):
    path = str(tmp_path / "song.sgp")
    text = dumps(sample(tmp_path.as_posix()), ViewState(), path)
    values = json.loads(text)["nodes"][0]["values"]
    assert values["file"] == "stems/song.wav"


def test_save_as_elsewhere_recomputes_relative_paths(tmp_path):
    graph = sample(tmp_path.as_posix())
    text = dumps(graph, ViewState(), str(tmp_path / "sub" / "song.sgp"))
    assert json.loads(text)["nodes"][0]["values"]["file"] == "../stems/song.wav"


def test_path_helpers(tmp_path):
    project_dir = tmp_path.as_posix()
    assert path_to_file(f"{project_dir}/a/b.wav", project_dir) == "a/b.wav"
    assert path_from_file("a/b.wav", project_dir) == os.path.normpath(f"{project_dir}/a/b.wav").replace("\\", "/")
    absolute = f"{project_dir}/x.wav"
    assert path_from_file(absolute, "/somewhere/else") == os.path.normpath(absolute).replace("\\", "/")


@pytest.mark.skipif(os.name != "nt", reason="drive letters are Windows-only")
def test_path_on_other_drive_stays_absolute():
    assert path_to_file("Z:/music/a.wav", "C:/projects") == "Z:/music/a.wav"


def test_ids_continue_after_highest_loaded_id():
    text = project_text(nodes=[{"id": 7, "type": "output", "x": 0, "y": 0}])
    graph, _ = loads(text, "p.sgp")
    assert graph.add_node("output", 0, 0).id == 8


def test_missing_view_uses_defaults():
    _, view = loads(project_text(), "p.sgp")
    assert view == ViewState()


def test_snapshot_ignores_edits_that_were_undone():
    graph = Graph()
    node = graph.add_node("output", 0, 0)
    before = snapshot(graph)
    graph.move_node(node.id, 240, 0)
    graph.set_value(node.id, "name", "x")
    assert snapshot(graph) != before
    graph.move_node(node.id, 0, 0)
    graph.set_value(node.id, "name", "")
    assert snapshot(graph) == before


def test_failed_save_keeps_existing_file(tmp_path, monkeypatch):
    path = tmp_path / "song.sgp"
    path.write_text("original")

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(OSError):
        save(Graph(), ViewState(), str(path))
    assert path.read_text() == "original"
    assert [p.name for p in tmp_path.iterdir()] == ["song.sgp"]


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        json.dumps([]),
        json.dumps({"format": "something-else", "version": 1}),
        project_text(version=VERSION + 1),
        project_text(nodes=[{"id": 1, "type": "reverb", "x": 0, "y": 0}]),
        project_text(nodes=[{"id": 1, "type": "output", "x": 0, "y": 0}] * 2),
        project_text(nodes=[{"id": 1, "type": "output", "x": "0", "y": 0}]),
        project_text(nodes=[{"id": True, "type": "output", "x": 0, "y": 0}]),
        project_text(nodes=[{"id": 1, "type": "output", "x": 0, "y": 0, "values": {"file": "a.wav"}}]),
        project_text(connections=[{"src": 1, "src_output": 0, "dst": 2, "dst_input": 0}]),  # no such nodes
        project_text(  # cycle
            nodes=[{"id": i, "type": "split_mid_side", "x": 0, "y": 0} for i in (1, 2)],
            connections=[
                {"src": 1, "src_output": 0, "dst": 2, "dst_input": 0},
                {"src": 2, "src_output": 0, "dst": 1, "dst_input": 0},
            ],
        ),
        project_text(  # two wires into one input
            nodes=[{"id": 1, "type": "input", "x": 0, "y": 0}, {"id": 2, "type": "input", "x": 0, "y": 0},
                   {"id": 3, "type": "output", "x": 0, "y": 0}],
            connections=[
                {"src": 1, "src_output": 0, "dst": 3, "dst_input": 0},
                {"src": 2, "src_output": 0, "dst": 3, "dst_input": 0},
            ],
        ),
        project_text(view={"zoom": 0, "center": [0, 0]}),
        project_text(view={"zoom": 1, "center": [0]}),
        project_text(view={"zoom": float("inf"), "center": [0, 0]}),
        project_text(view={"zoom": 1, "center": [float("nan"), 0]}),
    ],
)
def test_rejects_invalid_files(text):
    with pytest.raises(ProjectError):
        loads(text, "p.sgp")


def test_outputs_made_by_inputs_load_whatever_the_node_ids():
    """An Align's output only exists once its audio is connected: wires are connected in that order, even when the
    node fed by it has a lower id. A single-input Align and Subtract keep the ports they always had."""
    node_types = {1: "output", 2: "output", 3: "input", 4: "input", 5: "align", 6: "subtract"}
    ends = [(3, 0, 5, 0), (4, 0, 5, 1), (5, 0, 1, 0), (3, 0, 6, 0), (4, 0, 6, 1), (6, 1, 2, 0)]
    text = project_text(
        nodes=[{"id": i, "type": key, "x": 0, "y": 0} for i, key in node_types.items()],
        connections=[dict(zip(("src", "src_output", "dst", "dst_input"), e, strict=True)) for e in ends],
    )
    graph, _ = loads(text, "p.sgp")
    assert graph.connections == {Connection(*e) for e in ends}


def test_ignores_unknown_keys():
    loads(project_text(future_feature={"a": 1}), "p.sgp")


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
    assert snapshot(graph) == snapshot(Graph())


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
    assert snapshot(graph) == snapshot(untouched)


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
    graph.set_value(align.id, "polarity", "keep")
    loaded, _ = loads(dumps(graph, ViewState(), "."), ".")
    assert loaded.nodes[align.id].values == {"alignment": "drift", "drift": "exhaustive", "polarity": "keep"}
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
    assert snapshot(loaded) == snapshot(graph)


def test_rejects_unknown_algorithm():
    node = {"id": 1, "type": "split_mid_side", "x": 0, "y": 0, "values": {"algorithm": "fancy"}}
    with pytest.raises(ProjectError):
        loads(project_text(nodes=[node]), ".")


def test_separate_nodes_keep_their_model_options_and_outputs():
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
    assert snapshot(loaded) == snapshot(graph)


@pytest.mark.parametrize("outputs", [None, "x", [["a/b", "A"]], [["a", "A"], ["a", "B"]]])
def test_rejects_invalid_separate_outputs(outputs):
    node = {"id": 1, "type": "mvsep", "x": 0, "y": 0, "values": {}}
    if outputs is not None:
        node["outputs"] = outputs
        with pytest.raises(ProjectError):
            loads(project_text(nodes=[node]), ".")
    else:
        assert loads(project_text(nodes=[node]), ".")[0].nodes[1].outputs == ()
