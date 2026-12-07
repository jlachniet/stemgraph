import json
import os

import pytest

from document.graph import Graph
from document.node import Connection
from document.project import (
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
)
from project_helpers import project_text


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


def test_round_trip(tmp_path):
    path = str(tmp_path / "song.sgp")
    graph = sample(tmp_path.as_posix())
    save(graph, ViewState(1.5, 12.5, -48), path)
    loaded, view = load(path)
    assert loaded.state() == graph.state()
    assert view == ViewState(1.5, 12.5, -48)
    data = json.loads(open(path, encoding="utf-8").read())  # plain JSON
    assert data["format"] == FORMAT and "mvsep_results" not in data and "alignments" not in data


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
    assert not loaded.nodes[out.id].builds and loaded.state() == graph.state()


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


def test_state_ignores_edits_that_were_undone():
    graph = Graph()
    node = graph.add_node("output", 0, 0)
    before = graph.state()
    graph.move_node(node.id, 240, 0)
    graph.set_value(node.id, "name", "x")
    assert graph.state() != before
    graph.move_node(node.id, 0, 0)
    graph.set_value(node.id, "name", "")
    assert graph.state() == before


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


def test_projects_saved_by_0_1_0_still_load():
    nodes = [{"id": 1, "type": "subtract", "x": 0, "y": 0, "values": {"match": "off", "alignment": "correlation"}},
             {"id": 2, "type": "align", "x": 0, "y": 0, "values": {"match_level": "on"}}]
    graph, _ = loads(project_text(version=1, nodes=nodes), "p.sgp")
    assert graph.nodes[1].values == {"match": "off", "alignment": "correlation"}
    assert graph.nodes[2].is_on("match_level") and VERSION == 2


def old_match_level_text(ends) -> str:
    """A 0.1.0 project with a Match Level (3) and what may feed it (1 and 2) and take from it (4)."""
    types = {1: "input", 2: "input", 3: "match", 4: "output"}
    return project_text(
        version=1, nodes=[{"id": i, "type": key, "x": 0, "y": 0} for i, key in types.items()],
        connections=[dict(zip(("src", "src_output", "dst", "dst_input"), e, strict=True)) for e in ends],
    )


def test_0_1_0_match_levels_become_subtracts_that_match_without_aligning():
    graph, _ = loads(old_match_level_text([(1, 0, 3, 0), (2, 0, 3, 1), (3, 0, 4, 0)]), "p.sgp")
    subtract = graph.nodes[3]
    assert subtract.type_key == "subtract" and subtract.values == {"align": "off"} and subtract.is_on("match")
    assert graph.connections == {Connection(1, 0, 3, 0), Connection(2, 0, 3, 1), Connection(3, 1, 4, 0)}


def test_0_1_0_match_levels_without_audio_lose_their_output_wires():
    graph, _ = loads(old_match_level_text([(1, 0, 3, 0), (3, 0, 4, 0)]), "p.sgp")
    assert graph.nodes[3].type_key == "subtract" and graph.connections == {Connection(1, 0, 3, 0)}
