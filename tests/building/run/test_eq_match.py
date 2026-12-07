import re

import numpy as np
import pytest

from build_helpers import add_input, add_output, finish, noise, problems, read, run, tone
from building import names
from building.build import make_plan
from building.plan import INFO, WARNING
from document.graph import Graph


def add_eq_match(g: Graph, reference: int | None, source: int | None, **values) -> int:
    node = g.add_node("eq_match", 250, 0)
    for name, value in values.items():
        g.set_value(node.id, name, value)
    if reference is not None:
        g.connect(reference, 0, node.id, 0)
    if source is not None:
        g.connect(source, 0, node.id, 1)
    return node.id


def build(tmp_path, reference: np.ndarray, audio: np.ndarray, **values):
    """Build a Match EQ of `audio` (named Official) to `reference` (named AI). Returns the step labels, the lines its
    step logged and the output."""
    out = tmp_path / "out"
    out.mkdir()
    g = Graph()
    ai = add_input(g, "AI", noise(tmp_path / "ai.wav", 0, data=reference))
    official = add_input(g, "Official", noise(tmp_path / "official.wav", 0, data=audio))
    add_output(g, "Out", add_eq_match(g, ai, official, **values))
    plan = make_plan(g)
    ok, _, lines = run(plan, out)
    assert ok
    start = lines.index((INFO, "Matching the EQ of Official to AI")) + 1
    end = lines.index((INFO, "Preparing Out.wav"))
    return [s.label for s in plan.steps], lines[start:end], read(out / "Out.wav")


def test_match_eq_matches_a_level_change_exactly_and_says_its_eq_already_matched(tmp_path):
    x = np.random.default_rng(1).uniform(-0.25, 0.25, (20000, 2)).astype(np.float32)
    labels, lines, y = build(tmp_path, -0.5 * x, x, phase="bands")
    assert labels == ["Loading ai.wav", "Loading official.wav", "Matching the EQ of Official to AI",
                      "Preparing Out.wav", *finish("Out.wav")]
    assert lines == [(INFO, "Changed the level of Official by −6.02 dB to match AI; its EQ already matched.")]
    assert np.allclose(y, -0.5 * x, atol=1e-6)  # its polarity too, as the phase is matched


def test_match_eq_on_auto_reports_the_curve_it_applied_without_needing_the_audio_aligned(tmp_path):
    x = np.random.default_rng(2).uniform(-0.25, 0.25, (88200, 2))
    reference = x.copy()
    reference[1:] += 0.5 * x[:-1]  # boosts the lows, cuts the highs
    _, lines, _ = build(tmp_path, np.roll(reference, 30000, axis=0), x)
    pattern = (r"Matched the EQ of Official to AI: \+\d\.\d\d dB overall, up to \+\d\.\d dB near \d+ Hz and down to "
               r"−\d+\.\d dB near \d+(\.\d)? kHz\.")
    assert len(lines) == 1 and re.fullmatch(pattern, lines[0][1]) and lines[0][0] == INFO


def test_match_eq_says_when_it_limited_a_boost(tmp_path):
    x = np.random.default_rng(3).uniform(-0.25, 0.25, (88200, 2))
    dull = x.copy()
    dull[1:] += x[:-1]
    dull[2:] += x[:-2]  # nulls at a third of the sample rate
    _, lines, _ = build(tmp_path, x, dull / 3, phase="linear", max_boost="6")
    assert (INFO, "Limited some boosts to +6 dB, where Official is much quieter than AI.") in lines


def test_match_eq_warns_when_the_phase_has_little_to_match(tmp_path):
    rng = np.random.default_rng(4)
    _, lines, _ = build(tmp_path, rng.uniform(-0.25, 0.25, (44100, 2)), rng.uniform(-0.25, 0.25, (44100, 2)),
                        phase="bands")
    warning = "Official and AI have little in common, so the phase may not match well. Are they aligned?"
    assert (WARNING, warning) in lines


@pytest.mark.parametrize("silent", ["reference", "audio"])
def test_match_eq_leaves_audio_alone_when_either_is_silent(tmp_path, silent):
    x = np.random.default_rng(5).uniform(-0.25, 0.25, (4410, 2)).astype(np.float32)
    zeros = np.zeros_like(x)
    _, lines, y = build(tmp_path, zeros if silent == "reference" else x, zeros if silent == "audio" else x)
    assert (WARNING, "Official or AI is silent, so Official was left as it is.") in lines
    assert np.array_equal(y, zeros if silent == "audio" else x)


def test_match_eq_output_is_as_long_as_its_audio(tmp_path):
    rng = np.random.default_rng(6)
    _, _, y = build(tmp_path, rng.uniform(-0.25, 0.25, (9000, 2)), rng.uniform(-0.25, 0.25, (5000, 2)),
                    phase="linear", resolution="finest", max_boost="none")
    assert y.shape == (5000, 2)


def test_eq_matched_outputs_are_named_after_their_audio(tmp_path):
    g = Graph()
    stem = add_input(g, "Instrumental", tone(tmp_path / "instrumental.wav"))
    add_output(g, "", add_eq_match(g, add_input(g, "Song", tone(tmp_path / "song.wav")), stem))
    assert list(names.output_names(g).values()) == ["Instrumental EQ matched"]


def test_unconnected_match_eq_inputs_are_named(tmp_path):
    g = Graph()
    add_output(g, "Out", add_eq_match(g, add_input(g, "Song", tone(tmp_path / "song.wav")), None))
    assert problems(g) == ["The audio input of Match EQ has nothing connected to it."]
