import json
import zipfile

import numpy as np
import pytest

import audio
import build
import drift
import fast_drift
import strings
from alignments import Alignment, AlignmentCache
from build import make_plan
from graph import Graph
from project import ViewState, load, save
from test_build import (  # noqa: F401 (float_output is an autouse fixture)
    add_align,
    add_input,
    add_output,
    add_subtract,
    drifted_copy,
    float_output,
    noise,
    offset_copy,
    read,
    run,
    tone,
)

KEY_A = "a" * 64
KEY_B = "b" * 64
SEARCHES = [(audio, "find_offset"), (drift, "align"), (drift, "find_speed_and_offset"),
            (fast_drift, "find_speed_and_offset_fast")]


# --- The cache ---


def test_alignments_round_trip_through_json():
    cache = AlignmentCache({KEY_A: Alignment(1.00025, -12.5, -1, False), KEY_B: Alignment(1.0, 700, 1)},
                           {(3, 1): KEY_A, (4, 2): KEY_B})
    loaded = AlignmentCache.from_json(json.loads(json.dumps(cache.to_json())))
    assert loaded.entries == cache.entries and loaded.latest == cache.latest


@pytest.mark.parametrize("data", [
    [],
    {"entries": {"short": {"speed": 1, "lag": 0, "sign": 1, "sure": True}}},
    {"entries": {KEY_A: {"speed": 0, "lag": 0, "sign": 1, "sure": True}}},
    {"entries": {KEY_A: {"speed": 1, "lag": float("nan"), "sign": 1, "sure": True}}},
    {"entries": {KEY_A: {"speed": 1, "lag": 0, "sign": 2, "sure": True}}},
    {"entries": {KEY_A: {"speed": 1, "lag": 0, "sign": True, "sure": True}}},
    {"entries": {KEY_A: {"speed": 1, "lag": "0", "sign": 1, "sure": True}}},
    {"entries": {KEY_A: {"speed": 1, "lag": 0, "sign": 1}}},
    {"latest": {"3": KEY_A}},
    {"latest": {"0/1": KEY_A}},
])
def test_invalid_alignments_are_rejected(data):
    with pytest.raises(ValueError):
        AlignmentCache.from_json(data)


def test_latest_entries_naming_a_missing_alignment_are_dropped():
    loaded = AlignmentCache.from_json({"latest": {"3/1": KEY_A}})
    assert loaded.latest == {}


def test_saving_keeps_the_alignment_each_remaining_node_input_used_last():
    cache = AlignmentCache()
    cache.use(3, 1, KEY_A, Alignment(1.0, 5, 1))
    cache.use(3, 1, KEY_B, Alignment(1.0, 6, 1))  # replaces A for that input
    cache.use(4, 1, KEY_A, Alignment(1.0, 5, 1))
    cache.use(9, 1, "c" * 64, Alignment(1.0, 7, 1))  # a node since deleted
    assert cache.dirty
    kept = cache.retained([3, 4])
    assert kept.latest == {(3, 1): KEY_B, (4, 1): KEY_A} and set(kept.entries) == {KEY_A, KEY_B}
    cache.saved(kept)
    assert not cache.dirty
    cache.use(3, 1, KEY_B, Alignment(1.0, 6, 1))  # nothing new
    assert not cache.dirty


# --- Builds ---


def lag_graph(tmp_path, algorithm="subsample", whiten=""):
    stem = tone(tmp_path / "stem.wav", silent_start=500)
    g = Graph()
    node = add_align(g, add_input(g, "Stem", stem), add_input(g, "Mix", offset_copy(tmp_path / "mix.wav", stem, 700)),
                     algorithm)
    g.set_value(node, "whiten", whiten)
    add_output(g, "Aligned", node)
    return g, node


def drift_graph(tmp_path, mode, resampling="exact"):
    stem = noise(tmp_path / "stem.wav", 3, frames=20000)
    g = Graph()
    g.set_setting("resampling", resampling)
    mix = add_input(g, "Mix", drifted_copy(tmp_path / "mix.wav", stem, 1 + 2.5e-4, 300.0))
    node = add_align(g, add_input(g, "Stem", stem), mix, "drift", mode)
    add_output(g, "Aligned", node)
    return g, node


def build_twice(tmp_path, g, monkeypatch, cache=None):
    """Build `g` with an alignment cache, then build it again with every alignment search failing. Returns both
    builds' log lines and audio."""
    cache = cache if cache is not None else AlignmentCache()
    results = []
    out = tmp_path / "out"
    out.mkdir()
    for attempt in range(2):
        if attempt:
            for module, name in SEARCHES:
                monkeypatch.setattr(module, name, lambda *args, **kwargs: pytest.fail("searched again"))
        ok, _, lines = run(make_plan(g, alignments=cache), out)
        assert ok
        results.append((lines, read(out / "Aligned.wav")))
    return cache, results


@pytest.mark.parametrize("graph", [
    lambda tmp_path: lag_graph(tmp_path, "subsample"),
    lambda tmp_path: lag_graph(tmp_path, "whole_sample"),
    lambda tmp_path: drift_graph(tmp_path, "exhaustive"),  # (with exact resampling, drift.align warps as it finds)
    lambda tmp_path: drift_graph(tmp_path, "exhaustive", resampling="low"),
    lambda tmp_path: drift_graph(tmp_path, ""),  # Fast
])
def test_a_later_build_applies_the_saved_alignment_without_searching(tmp_path, monkeypatch, graph):
    g, node = graph(tmp_path)
    cache, [(first_lines, first), (second_lines, second)] = build_twice(tmp_path, g, monkeypatch)
    assert np.array_equal(first, second)
    saved = (build.INFO, strings.LOG_ALIGN_SAVED.format(source="Stem", reference="Mix"))
    assert saved not in first_lines and saved in second_lines
    slow = (build.WARNING, strings.LOG_SLOW)
    assert slow not in second_lines  # applying it is quick
    assert [line for line in second_lines if line != saved] == [line for line in first_lines if line != slow]
    assert list(cache.latest) == [(node, 1)]


def test_a_saved_alignment_is_not_announced_as_slow(tmp_path):
    g, _ = drift_graph(tmp_path, "exhaustive")
    cache = AlignmentCache()

    def notes():
        return [step.notes for step in make_plan(g, alignments=cache).steps if step.label.startswith("Aligning")]

    assert notes() == [((build.WARNING, strings.LOG_SLOW),)]
    out = tmp_path / "out"
    out.mkdir()
    assert run(make_plan(g, alignments=cache), out)[0]
    assert notes() == [()]


def test_changing_what_decides_an_alignment_searches_again(tmp_path):
    g, node = lag_graph(tmp_path)
    cache = AlignmentCache()
    out = tmp_path / "out"
    out.mkdir()
    run(make_plan(g, alignments=cache), out)
    g.set_value(node, "whiten", "off")
    ok, _, lines = run(make_plan(g, alignments=cache), out)
    assert ok and not any(text == strings.LOG_ALIGN_SAVED.format(source="Stem", reference="Mix") for _, text in lines)
    assert len(cache.entries) == 2 and len(cache.retained([node]).entries) == 1  # only the latest is kept

    tone(tmp_path / "stem.wav", silent_start=600)  # different audio in the same file
    run(make_plan(g, alignments=cache), out)
    assert len(cache.entries) == 3


def test_an_alignment_is_shared_by_every_node_that_asks_for_it(tmp_path, monkeypatch):
    g, first = lag_graph(tmp_path)
    second = g.add_node("align", 250, 200).id
    g.set_value(second, "alignment", "correlation")
    for c in list(g.sources(first)):
        g.connect(c.src, c.src_output, second, c.dst_input)
    add_output(g, "Again", second, y=200)
    cache = AlignmentCache()
    out = tmp_path / "out"
    out.mkdir()
    ok, _, lines = run(make_plan(g, alignments=cache), out)
    assert ok and len(cache.entries) == 1 and set(cache.latest) == {(first, 1), (second, 1)}


def test_subtract_saves_each_minus_alignment(tmp_path, monkeypatch):
    stem = tone(tmp_path / "stem.wav", silent_start=500)
    g = Graph()
    mix = add_input(g, "Mix", offset_copy(tmp_path / "mix.wav", stem, 700))
    node = add_subtract(g, mix, add_input(g, "Stem", stem))
    add_output(g, "Aligned", node)
    cache, [(_, first), (second_lines, second)] = build_twice(tmp_path, g, monkeypatch)
    assert np.array_equal(first, second) and list(cache.latest) == [(node, 1)]
    assert (build.INFO, strings.LOG_ALIGN_SAVED.format(source="Stem", reference="Mix")) in second_lines


def test_a_build_without_a_cache_still_aligns(tmp_path):
    g, _ = lag_graph(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    assert run(make_plan(g), out)[0]


# --- Project files ---


def test_alignments_are_saved_in_the_project_file(tmp_path, monkeypatch):
    g, node = lag_graph(tmp_path)
    cache = AlignmentCache()
    out = tmp_path / "out"
    out.mkdir()
    run(make_plan(g, alignments=cache), out)
    path = str(tmp_path / "song.sgp")
    save(g, ViewState(), path, alignments=cache)
    assert not cache.dirty
    with zipfile.ZipFile(path) as archive:
        data = json.loads(archive.read("project.json"))
        assert set(data["alignments"]["latest"]) == {f"{node}/1"}
        assert not [name for name in archive.namelist() if name != "project.json"]  # no audio is kept

    graph, _, _, loaded = load(path)
    assert loaded.entries == cache.entries and loaded.latest == cache.latest
    for module, name in SEARCHES:
        monkeypatch.setattr(module, name, lambda *args, **kwargs: pytest.fail("searched again"))
    assert run(make_plan(graph, alignments=loaded), out)[0]


def test_a_project_without_alignments_leaves_them_out(tmp_path):
    path = str(tmp_path / "empty.sgp")
    save(Graph(), ViewState(), path, alignments=AlignmentCache())
    with zipfile.ZipFile(path) as archive:
        assert "alignments" not in json.loads(archive.read("project.json"))
    assert load(path)[3].entries == {}
