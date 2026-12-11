import numpy as np
import pytest

from alignment.alignments import AlignmentStore
from alignment.drift import drift
from alignment.fast_drift import fast_drift
from alignment.lag import search
from build_helpers import (
    add_input,
    add_match_stems,
    add_output,
    drifted_copy,
    noise,
    offset_copy,
    read,
    run,
    tone,
)
from building import plan, recipes
from building.build import make_plan
from document.graph import Graph
from strings import progress_text

SEARCHES = [(search, "find_offset"), (drift, "align"), (drift, "find_speed_and_offset"),
            (fast_drift, "find_speed_and_offset_fast")]


# --- Builds ---


def lag_graph(tmp_path, algorithm="subsample", whiten=""):
    stem = tone(tmp_path / "stem.wav", silent_start=500)
    g = Graph()
    mix = add_input(g, "Mix", offset_copy(tmp_path / "mix.wav", stem, 700))
    node = add_match_stems(g, mix, add_input(g, "Stem", stem), algorithm, match="off")
    g.set_value(node, "whiten", whiten)
    add_output(g, "Aligned", node, src_output=1)
    return g, node


def drift_graph(tmp_path, mode, resampling="exact"):
    stem = noise(tmp_path / "stem.wav", 3, frames=20000)
    g = Graph()
    g.set_setting("resampling", resampling)
    mix = add_input(g, "Mix", drifted_copy(tmp_path / "mix.wav", stem, 1 + 2.5e-4, 300.0))
    node = add_match_stems(g, mix, add_input(g, "Stem", stem), "drift", mode, match="off")
    add_output(g, "Aligned", node, src_output=1)
    return g, node


def build_twice(tmp_path, g, monkeypatch, cache=None):
    """Build `g` with an alignment cache, then build it again with every alignment search failing. Returns both
    builds' log lines and audio."""
    cache = cache if cache is not None else AlignmentStore()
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
    saved = (plan.INFO, progress_text.LOG_ALIGN_SAVED.format(source="Stem", reference="Mix"))
    assert saved not in first_lines and saved in second_lines
    slow = (plan.WARNING, progress_text.LOG_SLOW)
    assert slow not in second_lines  # applying it is quick
    assert [line for line in second_lines if line != saved] == [line for line in first_lines if line != slow]
    assert cache.count() == 1


def test_a_saved_alignment_is_not_announced_as_slow(tmp_path):
    g, _ = drift_graph(tmp_path, "exhaustive")
    cache = AlignmentStore()

    def notes():
        return [step.notes for step in make_plan(g, alignments=cache).steps if step.label.startswith("Aligning")]

    assert notes() == [((plan.WARNING, progress_text.LOG_SLOW),)]
    out = tmp_path / "out"
    out.mkdir()
    assert run(make_plan(g, alignments=cache), out)[0]
    assert notes() == [()]


def test_changing_what_decides_an_alignment_searches_again(tmp_path):
    g, node = lag_graph(tmp_path)
    cache = AlignmentStore()
    out = tmp_path / "out"
    out.mkdir()
    run(make_plan(g, alignments=cache), out)
    g.set_value(node, "whiten", "off")
    ok, _, lines = run(make_plan(g, alignments=cache), out)
    saved = progress_text.LOG_ALIGN_SAVED.format(source="Stem", reference="Mix")
    assert ok and not any(text == saved for _, text in lines)
    assert cache.count() == 2

    tone(tmp_path / "stem.wav", silent_start=600)  # different audio in the same file
    run(make_plan(g, alignments=cache), out)
    assert cache.count() == 3


def test_an_alignment_is_shared_by_every_node_that_asks_for_it(tmp_path, monkeypatch):
    g, first = lag_graph(tmp_path)
    second = g.add_node("match_stems", 250, 200).id
    g.set_value(second, "alignment", "correlation")
    for c in list(g.sources(first)):
        g.connect(c.src, c.src_output, second, c.dst_input)
    add_output(g, "Again", second, y=200)  # (its residual)
    cache = AlignmentStore()
    out = tmp_path / "out"
    out.mkdir()
    ok, _, lines = run(make_plan(g, alignments=cache), out)
    assert ok and cache.count() == 1


def test_a_residual_saves_each_stems_alignment(tmp_path, monkeypatch):
    stem = tone(tmp_path / "stem.wav", silent_start=500)
    g = Graph()
    mix = add_input(g, "Mix", offset_copy(tmp_path / "mix.wav", stem, 700))
    node = add_match_stems(g, mix, add_input(g, "Stem", stem))
    add_output(g, "Aligned", node)
    cache, [(_, first), (second_lines, second)] = build_twice(tmp_path, g, monkeypatch)
    assert np.array_equal(first, second) and cache.count() == 1
    assert (plan.INFO, progress_text.LOG_ALIGN_SAVED.format(source="Stem", reference="Mix")) in second_lines


def test_an_alignment_without_cuts_has_the_key_it_had_before_there_were_any(tmp_path, monkeypatch):
    g, node = lag_graph(tmp_path)
    hashed = []
    monkeypatch.setattr(recipes, "_hash", lambda recipe: hashed.append(recipe) or "0" * 64)
    g.set_value(node, "cuts", "off")
    make_plan(g, alignments=AlignmentStore())
    g.set_value(node, "cuts", "")
    make_plan(g, alignments=AlignmentStore())
    keys = [recipe for recipe in hashed if "search" in recipe]
    assert len(keys) == 2 and "cuts" not in keys[0] and keys[1] == keys[0] | {"cuts": True}


def test_a_build_without_a_cache_still_aligns(tmp_path):
    g, _ = lag_graph(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    assert run(make_plan(g), out)[0]


# --- Kept on this computer ---


def test_a_build_keeps_its_alignments_for_later_builds_in_any_project(tmp_path, monkeypatch):
    g, _ = lag_graph(tmp_path)
    path = str(tmp_path / "data" / "alignments.json")
    out = tmp_path / "out"
    out.mkdir()
    assert run(make_plan(g, alignments=AlignmentStore(path)), out)[0]  # saved as the build ends
    for module, name in SEARCHES:
        monkeypatch.setattr(module, name, lambda *args, **kwargs: pytest.fail("searched again"))
    assert run(make_plan(g, alignments=AlignmentStore(path)), out)[0]
