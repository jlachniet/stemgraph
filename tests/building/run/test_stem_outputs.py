import numpy as np
import pytest
import soundfile

from alignment.lag import search
from build_helpers import (
    add_input,
    add_match_stems,
    add_output,
    finish,
    noise,
    offset_copy,
    problems,
    read,
    run,
    tone,
)
from building import names, plan
from building.build import make_plan
from document.graph import Graph
from mvsep_helpers import result_key

STEM = 1  # a Match Stems to Mix node's output for its first stem


def offset_stem(g: Graph, tmp_path, lag: int, **settings) -> tuple[int, str]:
    """A Match Stems to Mix node of a stem and a mix holding it `lag` frames later, and the stem's file. Silence at
    the start, and room at the end, so the mix holds an exact copy and the best lag is exactly whole."""
    stem = tone(tmp_path / "stem.wav", silent_start=500)
    mix = add_input(g, "Mix", offset_copy(tmp_path / "mix.wav", stem, lag))
    return add_match_stems(g, mix, add_input(g, "Stem", stem), match="off", **settings), stem


@pytest.mark.parametrize("algorithm, whiten", [("", ""), ("subsample", ""), ("subsample", "off")])
@pytest.mark.parametrize("lag", [700, -300])
def test_build_aligns_a_stem_to_the_mix(tmp_path, algorithm, whiten, lag):
    out = tmp_path / "out"
    out.mkdir()
    g = Graph()
    node, stem = offset_stem(g, tmp_path, lag, algorithm=algorithm)
    if algorithm:
        g.set_value(node, "whiten", whiten)
    add_output(g, "Aligned", node, src_output=STEM)
    if algorithm == "":  # Auto corrects drift (Fast), which reports the speed and lag as found, unrounded
        g.set_setting("resampling", "exact")  # (High leaves out the top of the band, which this noise fills)
    ok, labels, lines = run(make_plan(g), out)
    assert ok and [label for _, label in labels] == [
        "Loading mix.wav", "Loading stem.wav", "Aligning Stem to Mix", "Preparing Aligned.wav",  # inputs in order
        *finish("Aligned.wav")]
    x = soundfile.read(stem, dtype="float64")[0]
    if algorithm == "":
        result, expected = read(out / "Aligned.wav"), search.shift(x, lag)
        n = min(len(result), len(expected))
        residual = np.sum((result[:n] - expected[:n]) ** 2) / np.sum(expected[:n] ** 2)
        assert abs(len(result) - len(expected)) <= 1 and residual < 1e-4  # nulls to −40 dB
        moved = [text for _, text in lines if text.startswith("Moved the middle of Stem ")]
        assert len(moved) == 1 and abs(float(moved[0].split()[7]) - abs(lag)) < 0.01
        return
    assert np.array_equal(read(out / "Aligned.wav"), search.shift(x, lag).astype(np.float32))
    moved = "later" if lag > 0 else "earlier"
    ms = abs(lag) * 1000 / 44100
    assert (plan.INFO, f"Moved Stem {moved} by {abs(lag)} samples ({ms:.3f} ms).") in lines


@pytest.mark.parametrize("polarity, inverted", [("", True), ("preserve", False)])
def test_alignment_matches_polarity_unless_told_to_keep_it(tmp_path, polarity, inverted):
    out = tmp_path / "out"
    out.mkdir()
    stem = tone(tmp_path / "stem.wav")
    g = Graph()
    mix = add_input(g, "Mix", offset_copy(tmp_path / "mix.wav", stem, 1, invert=True))
    node = add_match_stems(g, mix, add_input(g, "Stem", stem), match="off")
    g.set_value(node, "polarity", polarity)
    add_output(g, "Aligned", node, src_output=STEM)
    ok, _, lines = run(make_plan(g), out)
    assert ok
    expected = search.shift(soundfile.read(stem, dtype="float64")[0], 1)
    assert np.array_equal(read(out / "Aligned.wav"), (-expected if inverted else expected).astype(np.float32))
    assert (plan.INFO, "Moved Stem later by 1 sample (0.023 ms).") in lines
    if inverted:
        assert (plan.INFO, "Inverted Stem to match the polarity of Mix.") in lines
    else:
        assert (plan.INFO, "Stem has the opposite polarity to Mix; left as it is.") in lines


@pytest.mark.parametrize("match", ["", "off"])
def test_an_aligned_stems_level_is_matched_to_the_mix_unless_unchecked(tmp_path, match):
    out = tmp_path / "out"
    out.mkdir()
    stem = tone(tmp_path / "stem.wav")
    quiet = noise(tmp_path / "quiet.wav", 0, data=soundfile.read(stem, dtype="float64")[0] * 0.5)
    g = Graph()
    mix = add_input(g, "Mix", offset_copy(tmp_path / "mix.wav", stem, 1))
    add_output(g, "Aligned", add_match_stems(g, mix, add_input(g, "Stem", quiet), match=match), src_output=STEM)
    ok, labels, lines = run(make_plan(g), out)
    matching = ["Matching the level of Stem to Mix"] if match == "" else []
    assert ok and [label for _, label in labels] == [
        "Loading mix.wav", "Loading quiet.wav", "Aligning Stem to Mix", *matching, "Preparing Aligned.wav",
        *finish("Aligned.wav")]
    expected = search.shift(soundfile.read(quiet, dtype="float64")[0], 1) * (2 if match == "" else 1)
    assert np.allclose(read(out / "Aligned.wav"), expected, atol=1e-6)
    assert ((plan.INFO, "Changed the level of Stem by +6.02 dB to match Mix.") in lines) == (match == "")


def test_a_stem_with_nothing_in_common_with_the_mix_is_left_alone(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    stem = tone(tmp_path / "stem.wav")
    silence = tmp_path / "silence.wav"
    soundfile.write(silence, np.zeros((1000, 2), dtype=np.float32), 44100, subtype="FLOAT")
    g = Graph()
    node = add_match_stems(g, add_input(g, "Silence", str(silence)), add_input(g, "Stem", stem), match="off")
    add_output(g, "Aligned", node, src_output=STEM)
    ok, _, lines = run(make_plan(g), out)
    assert ok and np.array_equal(read(out / "Aligned.wav"), soundfile.read(stem, dtype="float32")[0])
    assert (plan.WARNING, "Stem has nothing in common with Silence, so it was left as it is.") in lines


def test_aligned_stems_are_named_after_their_input(tmp_path):
    g = Graph()
    song = add_input(g, "Song", tone(tmp_path / "song.wav"))
    stem = add_input(g, "Vocals", tone(tmp_path / "vocals.wav"))
    add_output(g, "", add_match_stems(g, song, stem, match="off"), src_output=STEM)
    assert list(names.output_names(g).values()) == ["Vocals aligned"]


def test_unconnected_inputs_are_named(tmp_path):
    g = Graph()
    node = add_match_stems(g, None, add_input(g, "Stem", tone(tmp_path / "stem.wav")))
    add_output(g, "Out", node, src_output=STEM)
    assert problems(g) == ["The mix input of Match Stems to Mix has nothing connected to it."]
    g = Graph()  # without stems, the node still has its residual
    add_output(g, "Out", add_match_stems(g, None, None))
    assert problems(g) == ["The mix input of Match Stems to Mix has nothing connected to it.",
                           "The stem input of Match Stems to Mix has nothing connected to it."]


def test_each_stem_is_aligned_to_the_mix_on_its_own_output(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    g = Graph()
    node, stem = offset_stem(g, tmp_path, 700)
    early = offset_copy(tmp_path / "early.wav", stem, 200)
    assert g.add_source(add_input(g, "Early", early), 0, node) is not None
    add_output(g, "", node, src_output=STEM, y=0)
    add_output(g, "", node, src_output=STEM + 1, y=100)
    assert list(names.output_names(g).values()) == ["Stem aligned", "Early aligned"]
    ok, labels, _ = run(make_plan(g), out)
    assert ok and [label for _, label in labels] == [
        "Loading mix.wav", "Loading stem.wav", "Aligning Stem to Mix", "Preparing Stem aligned.wav",
        "Loading early.wav", "Aligning Early to Mix", "Preparing Early aligned.wav",
        *finish("Stem aligned.wav", "Early aligned.wav")]
    assert np.array_equal(read(out / "Stem aligned.wav"), search.shift(read(stem).astype(np.float64), 700)
                          .astype(np.float32))
    assert np.array_equal(read(out / "Early aligned.wav"), search.shift(read(early).astype(np.float64), 500)
                          .astype(np.float32))


def test_only_the_stems_an_output_needs_are_aligned(tmp_path):
    g = Graph()
    mix = add_input(g, "Mix", tone(tmp_path / "mix.wav"))
    node = add_match_stems(g, mix, add_input(g, "A", tone(tmp_path / "a.wav")), match="off")
    g.add_source(add_input(g, "B", tone(tmp_path / "b.wav")), 0, node)
    add_output(g, "Out", node, src_output=STEM + 1)
    assert [s.label for s in make_plan(g).steps] == [
        "Loading mix.wav", "Loading b.wav", "Aligning B to Mix", "Preparing Out.wav", *finish("Out.wav")]


def test_a_stem_outputs_result_key_does_not_depend_on_the_other_stems(tmp_path):
    files = {name: noise(tmp_path / f"{name}.wav", seed) for seed, name in enumerate(("mix", "a", "b"))}

    def key(with_a: bool) -> str:
        g = Graph()
        mix = add_input(g, "Mix", files["mix"])
        node = add_match_stems(g, mix, add_input(g, "A", files["a"]) if with_a else None, match="off")
        g.add_source(add_input(g, "B", files["b"]), 0, node)
        mvsep_node = g.add_node("mvsep", 500, 0)
        g.connect(node, STEM + 1 if with_a else STEM, mvsep_node.id, 0)
        return result_key(g, mvsep_node.id)

    assert key(True) == key(False) is not None


def test_alignment_log_gives_milliseconds_at_the_project_rate(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    g = Graph()
    g.set_setting("rate", "48000")
    stem = tone(tmp_path / "stem.wav", rate=48000, frames=48000)
    x = soundfile.read(stem, dtype="float64")[0]
    later = tmp_path / "later.wav"
    soundfile.write(later, np.concatenate((np.zeros((48, 2)), x)), 48000, subtype="DOUBLE")
    node = add_match_stems(g, add_input(g, "Later", str(later), y=100), add_input(g, "Stem", stem), "whole_sample",
                           match="off")
    add_output(g, "Out", node, src_output=STEM)
    ok, _, lines = run(make_plan(g), out)
    assert ok and (plan.INFO, "Moved Stem later by 48 samples (1.000 ms).") in lines
