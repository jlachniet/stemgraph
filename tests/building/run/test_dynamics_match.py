import re

import numpy as np
import pytest

from build_helpers import add_input, add_output, finish, noise, problems, read, run, tone
from building import names
from building.build import make_plan
from building.plan import INFO, WARNING
from document.graph import Graph


def add_dynamics_match(g: Graph, reference: int | None, source: int | None) -> int:
    node = g.add_node("dynamics_match", 250, 0)
    if reference is not None:
        g.connect(reference, 0, node.id, 0)
    if source is not None:
        g.connect(source, 0, node.id, 1)
    return node.id


def build(tmp_path, reference: np.ndarray, audio: np.ndarray):
    """Build a Match Dynamics of `audio` (named Stem) to `reference` (named Master). Returns the step labels, the
    lines its step logged and the output."""
    out = tmp_path / "out"
    out.mkdir()
    g = Graph()
    master = add_input(g, "Master", noise(tmp_path / "master.wav", 0, data=reference))
    stem = add_input(g, "Stem", noise(tmp_path / "stem.wav", 0, data=audio))
    add_output(g, "Out", add_dynamics_match(g, master, stem))
    plan = make_plan(g)
    ok, _, lines = run(plan, out)
    assert ok
    start = lines.index((INFO, "Matching the dynamics of Stem to Master")) + 1
    end = lines.index((INFO, "Preparing Out.wav"))
    return [s.label for s in plan.steps], lines[start:end], read(out / "Out.wav")


def hits(seconds: float, seed: int) -> np.ndarray:
    """Noise with a loud hit every quarter second."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * 44100)) / 44100
    return rng.normal(0, 0.03, (len(t), 2)) * (0.3 + np.exp(-(t % 0.25) / 0.03))[:, None]


def test_match_dynamics_limits_the_audio_as_the_reference_was_and_says_how(tmp_path):
    reference = np.clip(hits(12, 1) * 8, -0.9, 0.9)  # clipped hard
    labels, lines, y = build(tmp_path, reference, hits(10, 2))
    assert labels == ["Loading master.wav", "Loading stem.wav", "Matching the dynamics of Stem to Master",
                      "Preparing Out.wav", *finish("Out.wav")]
    pattern = (r"Matched the dynamics of Stem to Master: \+\d+\.\d dB of drive, peaks at −0\.9 dB, up to \d+\.\d dB "
               r"of limiting and \d+\.\d dB of clipping; its loud parts are \+\d+\.\d dB louder\.")
    assert len(lines) == 1 and lines[0][0] == INFO and re.fullmatch(pattern, lines[0][1])
    assert y.shape == (441000, 2) and np.abs(y).max() <= 0.9 + 1e-6


def test_match_dynamics_only_brings_audio_to_the_peak_level_of_a_reference_that_isnt_limited(tmp_path):
    _, lines, _ = build(tmp_path, 0.1 * hits(10, 1), np.clip(hits(10, 2) * 8, -0.5, 0.5))
    pattern = (r"Master doesn't look more limited than Stem, so Stem was only brought to its peak level "
               r"\(−\d+\.\d dB\)\.")
    assert len(lines) == 1 and lines[0][0] == INFO and re.fullmatch(pattern, lines[0][1])


@pytest.mark.parametrize("silent", ["reference", "audio"])
def test_match_dynamics_leaves_audio_alone_when_either_is_silent(tmp_path, silent):
    x = hits(1, 5).astype(np.float32)
    zeros = np.zeros_like(x)
    _, lines, y = build(tmp_path, zeros if silent == "reference" else x, zeros if silent == "audio" else x)
    assert lines == [(WARNING, "Stem or Master is silent, so Stem was left as it is.")]
    assert np.array_equal(y, zeros if silent == "audio" else x)


def test_dynamics_matched_outputs_are_named_after_their_audio(tmp_path):
    g = Graph()
    stem = add_input(g, "Instrumental", tone(tmp_path / "instrumental.wav"))
    add_output(g, "", add_dynamics_match(g, add_input(g, "Song", tone(tmp_path / "song.wav")), stem))
    assert list(names.output_names(g).values()) == ["Instrumental dynamics matched"]


def test_unconnected_match_dynamics_inputs_are_named(tmp_path):
    g = Graph()
    add_output(g, "Out", add_dynamics_match(g, add_input(g, "Song", tone(tmp_path / "song.wav")), None))
    assert problems(g) == ["The audio input of Match Dynamics has nothing connected to it."]
