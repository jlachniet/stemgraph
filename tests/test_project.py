import io
import json
import os
import shutil
import zipfile

import numpy as np
import pytest
import soundfile

from graph import Connection, Graph
from project import (
    FORMAT,
    PROJECT_MEMBER,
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
from separations import Separation, SeparationCache, SeparationStore, member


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
    loaded, view, index, _ = load(path)
    assert snapshot(loaded) == snapshot(graph)
    assert view == ViewState(1.5, 12.5, -48)
    assert index.entries == {} and index.latest == {}
    with zipfile.ZipFile(path) as archive:
        assert archive.namelist() == [PROJECT_MEMBER]
        assert "separations" not in json.loads(archive.read(PROJECT_MEMBER))


def test_an_output_left_out_of_builds_stays_left_out(tmp_path):
    path = str(tmp_path / "song.sgp")
    graph = sample(tmp_path.as_posix())
    out = next(n for n in graph.nodes.values() if n.type_key == "output")
    save(graph, ViewState(), path)
    with zipfile.ZipFile(path) as archive:  # built, the default, isn't written
        assert all("build" not in node["values"] for node in json.loads(archive.read(PROJECT_MEMBER))["nodes"])
    graph.set_value(out.id, "build", "off")
    save(graph, ViewState(), path)
    loaded, _, _, _ = load(path)
    assert not loaded.nodes[out.id].builds and snapshot(loaded) == snapshot(graph)


def test_a_plain_json_file_is_not_a_project(tmp_path):
    path = tmp_path / "song.sgp"
    path.write_text(project_text())
    with pytest.raises(ProjectError):
        load(str(path))


def test_a_zip_without_project_json_is_not_a_project(tmp_path):
    path = tmp_path / "song.sgp"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("other.txt", "hi")
    with pytest.raises(ProjectError):
        load(str(path))


KEY_A, KEY_B = "a" * 64, "b" * 64


def stored(store: SeparationStore, key: str, outputs: dict[str, str], value: float) -> Separation:
    """A separation in the per-user store, each output a short WAV of `value`."""
    separation = Separation(key, "40", "BS Roformer", {"add_opt1": "81"}, "job-" + key[:4], "2026-12-04 12:00:00",
                            outputs)
    folder = store.begin(key)
    for output in outputs:
        soundfile.write(os.path.join(folder, f"{output}.wav"), np.full((100, 2), value, "float32"), 44100,
                        subtype="FLOAT")
    store.finish(folder, separation)
    return separation


def read_output(cache: SeparationCache, key: str, output: str) -> np.ndarray:
    with cache.open(key, output) as file:
        return soundfile.read(io.BytesIO(file.read()), dtype="float32")[0]


def test_separations_are_saved_into_the_file_and_read_back(tmp_path):
    store = SeparationStore(str(tmp_path / "store"))
    graph = Graph()
    node = graph.add_node("output", 0, 0)
    cache = SeparationCache(store)
    cache.add(stored(store, KEY_A, {"vocals": "Vocals", "instrum": "Instrumental"}, 0.25))
    cache.use(node.id, KEY_A)
    assert cache.dirty

    path = str(tmp_path / "song.sgp")
    save(graph, ViewState(), path, cache)
    assert not cache.dirty
    with zipfile.ZipFile(path) as archive:
        assert set(archive.namelist()) == {PROJECT_MEMBER, member(KEY_A, "vocals"), member(KEY_A, "instrum")}
        assert archive.getinfo(member(KEY_A, "vocals")).compress_type == zipfile.ZIP_STORED

    # The stems come from the file, even once the per-user store has lost them.
    _, _, index, _ = load(path)
    assert index.latest == {node.id: KEY_A}
    assert index.entries[KEY_A].outputs == {"vocals": "Vocals", "instrum": "Instrumental"}
    shutil.rmtree(tmp_path / "store")
    reopened = SeparationCache(store, path, index)
    assert reopened.get(KEY_A) is not None
    assert np.all(read_output(reopened, KEY_A, "vocals") == 0.25)

    # Saving again, to the same file and elsewhere, copies the stems from the file itself.
    save(graph, ViewState(), path, reopened)
    other = str(tmp_path / "copy.sgp")
    save(graph, ViewState(), other, reopened)
    assert reopened.project == other
    assert np.all(read_output(SeparationCache(None, path, load(path)[2]), KEY_A, "instrum") == 0.25)
    assert np.all(read_output(reopened, KEY_A, "instrum") == 0.25)


def test_saving_keeps_only_the_latest_separation_of_each_node_that_still_exists(tmp_path):
    store = SeparationStore(str(tmp_path / "store"))
    graph = Graph()
    kept = graph.add_node("output", 0, 0)
    cache = SeparationCache(store)
    cache.add(stored(store, KEY_A, {"vocals": "Vocals"}, 0.1))
    cache.add(stored(store, KEY_B, {"vocals": "Vocals"}, 0.2))
    cache.use(kept.id, KEY_A)
    cache.use(kept.id, KEY_B)  # a newer result replaces the node's older one
    cache.use(99, KEY_A)  # a node since deleted
    path = str(tmp_path / "song.sgp")
    index = save(graph, ViewState(), path, cache)
    assert set(index.entries) == {KEY_B} and index.latest == {kept.id: KEY_B}
    with zipfile.ZipFile(path) as archive:
        assert member(KEY_A, "vocals") not in archive.namelist()


def test_a_separation_missing_its_stems_is_left_out(tmp_path):
    store = SeparationStore(str(tmp_path / "store"))
    graph = Graph()
    node = graph.add_node("output", 0, 0)
    cache = SeparationCache(store)
    cache.add(stored(store, KEY_A, {"vocals": "Vocals"}, 0.1))
    cache.use(node.id, KEY_A)
    path = tmp_path / "song.sgp"
    save(graph, ViewState(), str(path), cache)
    damaged = tmp_path / "damaged.sgp"
    with zipfile.ZipFile(path) as source, zipfile.ZipFile(damaged, "w") as target:
        target.writestr(PROJECT_MEMBER, source.read(PROJECT_MEMBER))
    _, _, index, _ = load(str(damaged))
    assert index.entries == {} and index.latest == {}


def test_pending_jobs_are_remembered(tmp_path):
    store = SeparationStore(str(tmp_path / "store"))
    assert store.pending(KEY_A) is None
    store.set_pending(KEY_A, "job-1")
    assert SeparationStore(store.folder).pending(KEY_A) == "job-1"
    store.clear_pending(KEY_A)
    assert store.pending(KEY_A) is None


def test_pruning_deletes_old_separations_only(tmp_path):
    store = SeparationStore(str(tmp_path / "store"))
    stored(store, KEY_A, {"vocals": "Vocals"}, 0.1)
    stored(store, KEY_B, {"vocals": "Vocals"}, 0.1)
    old = os.path.join(store.folder, KEY_A)
    os.utime(old, (0, 0))
    store.prune()
    assert store.get(KEY_A) is None and store.get(KEY_B) is not None


@pytest.mark.parametrize("separations", [
    [],
    {"entries": {"short": {}}},
    {"entries": {"a" * 64: {"model": 40}}},
    {"entries": {"a" * 64: {"model": "40", "model_name": "x", "options": {}, "job": "j", "date": "d",
                            "outputs": {"../evil": "Evil"}}}},
    {"latest": {"x": "a" * 64}},
])
def test_rejects_invalid_separations(tmp_path, separations):
    path = tmp_path / "song.sgp"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(PROJECT_MEMBER, project_text(separations=separations))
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


def test_auto_with_settings_of_its_own_loads_as_the_choice_it_stood_for():
    node = {"id": 1, "type": "align", "x": 0, "y": 0, "values": {"polarity": "keep"}}  # from before Auto hid it
    loaded, _ = loads(project_text(nodes=[node]), ".")
    assert loaded.nodes[1].values == {"alignment": "drift", "polarity": "keep"}
    node["values"] = {"alignment": "", "drift": "", "whiten": ""}  # nothing of its own
    loaded, _ = loads(project_text(nodes=[node]), ".")
    assert loaded.nodes[1].choice("alignment") == "drift" and loaded.nodes[1].values.get("alignment", "") == ""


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
