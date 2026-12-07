import numpy as np
import pytest
import soundfile

from alignment.lag import search
from build_helpers import (
    add_align,
    add_input,
    add_output,
    finish,
    noise,
    offset_copy,
    problems,
    read,
    run,
    set_alignment,
    tone,
)
from building import names, plan
from building.build import make_plan
from document.graph import Graph
from mvsep_helpers import result_key


@pytest.mark.parametrize("algorithm, whiten", [("", ""), ("subsample", ""), ("subsample", "off")])
@pytest.mark.parametrize("lag", [700, -300])
def test_build_aligns_audio_to_the_reference(tmp_path, algorithm, whiten, lag):
    out = tmp_path / "out"
    out.mkdir()
    # Silence at the start, and room at the end, so the mix holds an exact copy and the best lag is exactly whole.
    stem = tone(tmp_path / "stem.wav", silent_start=500)
    g = Graph()
    node = add_align(g, add_input(g, "Stem", stem), add_input(g, "Mix", offset_copy(tmp_path / "mix.wav", stem, lag)))
    set_alignment(g, node, algorithm)
    g.set_value(node, "whiten", whiten)
    add_output(g, "Aligned", node)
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
def test_align_matches_polarity_unless_told_to_keep_it(tmp_path, polarity, inverted):
    out = tmp_path / "out"
    out.mkdir()
    stem = tone(tmp_path / "stem.wav")
    g = Graph()
    mix = add_input(g, "Mix", offset_copy(tmp_path / "mix.wav", stem, 1, invert=True))
    node = add_align(g, add_input(g, "Stem", stem), mix)
    g.set_value(node, "polarity", polarity)
    add_output(g, "Aligned", node)
    ok, _, lines = run(make_plan(g), out)
    assert ok
    expected = search.shift(soundfile.read(stem, dtype="float64")[0], 1)
    assert np.array_equal(read(out / "Aligned.wav"), (-expected if inverted else expected).astype(np.float32))
    assert (plan.INFO, "Moved Stem later by 1 sample (0.023 ms).") in lines
    if inverted:
        assert (plan.INFO, "Inverted Stem to match the polarity of Mix.") in lines
    else:
        assert (plan.INFO, "Stem has the opposite polarity to Mix; left as it is.") in lines


@pytest.mark.parametrize("match_level", ["", "on"])
def test_align_matches_the_level_to_the_reference_only_if_checked(tmp_path, match_level):
    out = tmp_path / "out"
    out.mkdir()
    stem = tone(tmp_path / "stem.wav")
    quiet = noise(tmp_path / "quiet.wav", 0, data=soundfile.read(stem, dtype="float64")[0] * 0.5)
    g = Graph()
    node = add_align(g, add_input(g, "Stem", quiet), add_input(g, "Mix", offset_copy(tmp_path / "mix.wav", stem, 1)))
    g.set_value(node, "match_level", match_level)
    add_output(g, "Aligned", node)
    ok, labels, lines = run(make_plan(g), out)
    matching = ["Matching the level of Stem to Mix"] if match_level else []
    assert ok and [label for _, label in labels] == [
        "Loading mix.wav", "Loading quiet.wav", "Aligning Stem to Mix", *matching, "Preparing Aligned.wav",
        *finish("Aligned.wav")]
    expected = search.shift(soundfile.read(quiet, dtype="float64")[0], 1) * (2 if match_level else 1)
    assert np.allclose(read(out / "Aligned.wav"), expected, atol=1e-6)
    assert ((plan.INFO, "Changed the level of Stem by +6.02 dB to match Mix.") in lines) == bool(match_level)


def test_align_with_nothing_in_common_leaves_the_audio_alone(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    stem = tone(tmp_path / "stem.wav")
    silence = tmp_path / "silence.wav"
    soundfile.write(silence, np.zeros((1000, 2), dtype=np.float32), 44100, subtype="FLOAT")
    g = Graph()
    add_output(g, "Aligned", add_align(g, add_input(g, "Stem", stem), add_input(g, "Silence", str(silence))))
    ok, _, lines = run(make_plan(g), out)
    assert ok and np.array_equal(read(out / "Aligned.wav"), soundfile.read(stem, dtype="float32")[0])
    assert (plan.WARNING, "Stem has nothing in common with Silence, so it was left as it is.") in lines


def test_aligned_outputs_are_named_after_their_audio(tmp_path):
    g = Graph()
    stem = add_input(g, "Vocals", tone(tmp_path / "vocals.wav"))
    add_output(g, "", add_align(g, stem, add_input(g, "Song", tone(tmp_path / "song.wav"))))
    assert list(names.output_names(g).values()) == ["Vocals aligned"]


def test_unconnected_align_inputs_are_named(tmp_path):
    g = Graph()
    add_output(g, "Out", add_align(g, add_input(g, "Stem", tone(tmp_path / "stem.wav")), None))
    assert problems(g) == ["The reference input of Align has nothing connected to it."]
    g = Graph()  # an Align without audio still has an output, beside its empty input
    add_output(g, "Out", add_align(g, None, None))
    assert problems(g) == ["The reference input of Align has nothing connected to it.",
                           "The audio input of Align has nothing connected to it."]


def test_the_output_beside_an_aligns_empty_input_needs_audio(tmp_path):
    g = Graph()
    song = add_input(g, "Song", tone(tmp_path / "song.wav"))
    node = add_align(g, add_input(g, "Vocals", tone(tmp_path / "vocals.wav")), song)
    add_output(g, "", node)
    out = g.add_node("output", 500, 0).id
    g.connect(node, 1, out, 0)
    assert list(names.output_names(g).values()) == ["Vocals aligned", "Align aligned"]
    assert problems(g) == ["The audio input of Align has nothing connected to it."]


def test_align_aligns_each_audio_input_to_the_reference_on_its_own_output(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    stem = tone(tmp_path / "stem.wav", silent_start=500)
    g = Graph()
    node = add_align(g, add_input(g, "Stem", stem), add_input(g, "Mix", offset_copy(tmp_path / "mix.wav", stem, 700)))
    early = offset_copy(tmp_path / "early.wav", stem, 200)
    assert g.add_source(add_input(g, "Early", early), 0, node) is not None
    add_output(g, "", node, src_output=0, y=0)
    add_output(g, "", node, src_output=1, y=100)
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


def test_only_the_align_outputs_an_output_needs_are_aligned(tmp_path):
    g = Graph()
    node = add_align(g, add_input(g, "A", tone(tmp_path / "a.wav")), add_input(g, "Mix", tone(tmp_path / "mix.wav")))
    g.add_source(add_input(g, "B", tone(tmp_path / "b.wav")), 0, node)
    add_output(g, "Out", node, src_output=1)
    assert [s.label for s in make_plan(g).steps] == [
        "Loading mix.wav", "Loading b.wav", "Aligning B to Mix", "Preparing Out.wav", *finish("Out.wav")]


def test_an_align_outputs_result_key_does_not_depend_on_its_other_inputs(tmp_path):
    files = {name: noise(tmp_path / f"{name}.wav", seed) for seed, name in enumerate(("mix", "a", "b"))}

    def key(with_a: bool) -> str:
        g = Graph()
        node = add_align(g, add_input(g, "A", files["a"]) if with_a else None, add_input(g, "Mix", files["mix"]))
        g.add_source(add_input(g, "B", files["b"]), 0, node)
        mvsep_node = g.add_node("mvsep", 500, 0)
        g.connect(node, 1 if with_a else 0, mvsep_node.id, 0)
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
    align = g.add_node("align", 240, 0).id
    set_alignment(g, align, "whole_sample")
    g.connect(add_input(g, "Later", str(later), y=100), 0, align, 0)
    g.connect(add_input(g, "Stem", stem), 0, align, 1)
    add_output(g, "Out", align)
    ok, _, lines = run(make_plan(g), out)
    assert ok and (plan.INFO, "Moved Stem later by 48 samples (1.000 ms).") in lines
