import re

import numpy as np
import pytest

from build_helpers import add_input, add_output, finish, noise, problems, read, run, tone
from building import names
from building.build import make_plan
from building.plan import INFO
from document.graph import Graph

EQ_STEP = "Matching the EQ of Stem to Master"
DYNAMICS_STEP = "Matching the dynamics of Stem to Master"


def add_mastering_match(g: Graph, reference: int | None, source: int | None, **values) -> int:
    node = g.add_node("mastering_match", 250, 0)
    for name, value in values.items():
        g.set_value(node.id, name, value)
    if reference is not None:
        g.connect(reference, 0, node.id, 0)
    if source is not None:
        g.connect(source, 0, node.id, 1)
    return node.id


def hits(seconds: float, seed: int) -> np.ndarray:
    """Noise with a loud hit every quarter second."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * 44100)) / 44100
    return rng.normal(0, 0.03, (len(t), 2)) * (0.3 + np.exp(-(t % 0.25) / 0.03))[:, None]


def build(tmp_path, **values):
    """Build a Match Mastering of a stem to a clipped, brighter master and, with only Match EQ checked, a Match EQ of
    the same beside it. Returns the step labels, the lines the build logged and the outputs, by name."""
    out = tmp_path / "out"
    out.mkdir()
    g = Graph()
    loud = hits(12, 1) * 8
    loud[1:] -= 0.5 * loud[:-1]  # cuts the lows
    master = add_input(g, "Master", noise(tmp_path / "master.wav", 0, data=np.clip(loud, -0.9, 0.9)))
    stem = add_input(g, "Stem", noise(tmp_path / "stem.wav", 0, data=hits(10, 2)))
    add_output(g, "Out", add_mastering_match(g, master, stem, **values))
    if values.get("dynamics") == "off" and values.get("eq") != "off":
        eq = g.add_node("eq_match", 250, 200)
        g.connect(master, 0, eq.id, 0)
        g.connect(stem, 0, eq.id, 1)
        add_output(g, "EQ", eq.id, y=200)
    plan = make_plan(g)
    ok, _, lines = run(plan, out)
    assert ok
    outputs = {path.stem: read(path) for path in out.glob("*.wav")}
    return [s.label for s in plan.steps], lines, outputs


def test_match_mastering_matches_the_eq_then_the_dynamics(tmp_path):
    labels, lines, outputs = build(tmp_path)
    assert labels == ["Loading master.wav", "Loading stem.wav", EQ_STEP, DYNAMICS_STEP, "Preparing Out.wav",
                      *finish("Out.wav")]
    logged = [text for _, text in lines]
    eq_line = next(i for i, text in enumerate(logged) if text.startswith("Matched the EQ of Stem to Master"))
    dynamics_line = next(i for i, text in enumerate(logged) if text.startswith("Matched the dynamics of Stem"))
    assert eq_line < dynamics_line
    assert np.abs(outputs["Out"]).max() <= 0.9 + 1e-6  # the clipper's ceiling holds, after the EQ


def test_match_mastering_with_only_match_eq_does_what_match_eq_does(tmp_path):
    labels, _, outputs = build(tmp_path, dynamics="off")
    assert labels.count(EQ_STEP) == 2 and DYNAMICS_STEP not in labels
    assert np.array_equal(outputs["Out"], outputs["EQ"])


def test_match_mastering_with_only_match_dynamics_matches_the_dynamics(tmp_path):
    labels, lines, _ = build(tmp_path, eq="off")
    assert labels == ["Loading master.wav", "Loading stem.wav", DYNAMICS_STEP, "Preparing Out.wav",
                      *finish("Out.wav")]
    pattern = r"Matched the dynamics of Stem to Master: .*"
    assert any(level == INFO and re.fullmatch(pattern, text) for level, text in lines)


def test_match_mastering_with_nothing_checked_leaves_the_audio_alone_without_loading_the_reference(tmp_path):
    labels, _, outputs = build(tmp_path, eq="off", dynamics="off")
    assert labels == ["Loading stem.wav", "Preparing Out.wav", *finish("Out.wav")]
    assert np.array_equal(outputs["Out"], hits(10, 2).astype(np.float32))


@pytest.mark.parametrize("eq, dynamics, name", [
    ("", "", "Instrumental mastering matched"),
    ("", "off", "Instrumental EQ matched"),
    ("off", "", "Instrumental dynamics matched"),
    ("off", "off", "Instrumental"),
])
def test_mastering_matched_outputs_are_named_for_what_they_match(tmp_path, eq, dynamics, name):
    g = Graph()
    stem = add_input(g, "Instrumental", tone(tmp_path / "instrumental.wav"))
    song = add_input(g, "Song", tone(tmp_path / "song.wav"))
    add_output(g, "", add_mastering_match(g, song, stem, eq=eq, dynamics=dynamics))
    assert list(names.output_names(g).values()) == [name]


def test_unconnected_match_mastering_inputs_are_named(tmp_path):
    g = Graph()
    add_output(g, "Out", add_mastering_match(g, add_input(g, "Song", tone(tmp_path / "song.wav")), None))
    assert problems(g) == ["The audio input of Match Mastering has nothing connected to it."]
