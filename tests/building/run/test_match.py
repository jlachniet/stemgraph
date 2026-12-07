import numpy as np
import pytest

from build_helpers import add_input, add_output, finish, noise, problems, read, run, tone
from building import names
from building.build import make_plan
from building.plan import INFO, WARNING
from document.graph import Graph


def add_match(g: Graph, reference: int | None, source: int | None) -> int:
    node = g.add_node("match", 250, 0)
    if reference is not None:
        g.connect(reference, 0, node.id, 0)
    if source is not None:
        g.connect(source, 0, node.id, 1)
    return node.id


@pytest.mark.parametrize("sign", [1, -1])
def test_match_level_scales_the_audio_to_the_reference_keeping_its_polarity(tmp_path, sign):
    out = tmp_path / "out"
    out.mkdir()
    loud = read(tone(tmp_path / "loud.wav")).astype(np.float64)
    quiet = noise(tmp_path / "quiet.wav", 0, data=loud * 0.5 * sign)
    g = Graph()
    add_output(g, "Out", add_match(g, add_input(g, "Loud", str(tmp_path / "loud.wav")), add_input(g, "Quiet", quiet)))
    plan = make_plan(g)
    assert [s.label for s in plan.steps] == [
        "Loading loud.wav", "Loading quiet.wav", "Matching the level of Quiet to Loud", "Preparing Out.wav",
        *finish("Out.wav")]
    ok, _, lines = run(plan, out)
    assert ok and (INFO, "Changed the level of Quiet by +6.02 dB to match Loud.") in lines
    assert ((INFO, "Quiet has the opposite polarity to Loud; left as it is.") in lines) == (sign < 0)
    assert np.allclose(read(out / "Out.wav"), loud * sign, atol=1e-6)


def test_match_level_leaves_audio_with_nothing_in_common_alone(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    song = tone(tmp_path / "song.wav")
    silence = noise(tmp_path / "silence.wav", 0, data=np.zeros((4410, 2)))
    g = Graph()
    add_output(g, "Out", add_match(g, add_input(g, "Silence", silence), add_input(g, "Song", song)))
    ok, _, lines = run(make_plan(g), out)
    warning = "Song is silent or has nothing in common with Silence, so its level was left as it is."
    assert ok and (WARNING, warning) in lines
    assert np.array_equal(read(out / "Out.wav"), read(song))


def test_matched_outputs_are_named_after_their_audio(tmp_path):
    g = Graph()
    stem = add_input(g, "Vocals", tone(tmp_path / "vocals.wav"))
    add_output(g, "", add_match(g, add_input(g, "Song", tone(tmp_path / "song.wav")), stem))
    assert list(names.output_names(g).values()) == ["Vocals level matched"]


def test_unconnected_match_level_inputs_are_named(tmp_path):
    g = Graph()
    add_output(g, "Out", add_match(g, add_input(g, "Song", tone(tmp_path / "song.wav")), None))
    assert problems(g) == ["The audio input of Match Level has nothing connected to it."]
