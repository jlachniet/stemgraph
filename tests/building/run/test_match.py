import re

import numpy as np
import pytest

from build_helpers import add_input, add_output, finish, noise, problems, read, run, tone
from building import names
from building.build import make_plan
from building.plan import INFO, WARNING
from document.graph import Graph
from dsp import audio
from dsp.loudness import integrated_loudness


def add_match(g: Graph, reference: int | None, source: int | None) -> int:
    node = g.add_node("level_match", 250, 0)
    if reference is not None:
        g.connect(reference, 0, node.id, 0)
    if source is not None:
        g.connect(source, 0, node.id, 1)
    return node.id


def loudness(data: np.ndarray) -> float:
    return integrated_loudness(data.astype(np.float64), audio.RATE)


@pytest.mark.parametrize("sign", [1, -1])
def test_match_level_gives_unrelated_audio_the_loudness_of_the_reference(tmp_path, sign):
    """The reference and the audio needn't be alike, lined up or as long as each other; the audio is only scaled."""
    out = tmp_path / "out"
    out.mkdir()
    song = noise(tmp_path / "song.wav", 1, frames=88200)
    hum = np.sin(2 * np.pi * 220 * np.arange(30000) / audio.RATE)[:, None] * [0.05, 0.03] * sign
    quiet = noise(tmp_path / "quiet.wav", 0, data=hum)
    g = Graph()
    add_output(g, "Out", add_match(g, add_input(g, "Song", song), add_input(g, "Quiet", quiet)))
    plan = make_plan(g)
    assert [s.label for s in plan.steps] == [
        "Loading song.wav", "Loading quiet.wav", "Matching the level of Quiet to Song", "Preparing Out.wav",
        *finish("Out.wav")]
    ok, _, lines = run(plan, out)
    result, original = read(out / "Out.wav"), read(quiet)
    assert ok and loudness(result) == pytest.approx(loudness(read(song)), abs=0.05)
    gain = np.vdot(original, result) / np.vdot(original, original)
    assert gain > 1 and np.allclose(result, original * gain, atol=1e-5)
    pattern = r"Changed the level of Quiet by \+\d+\.\d\d dB to match the loudness of Song \(−\d+\.\d LUFS\)\."
    assert ok and any(kind == INFO and re.fullmatch(pattern, text) for kind, text in lines)


def test_match_level_leaves_audio_alone_if_either_is_silent(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    song = tone(tmp_path / "song.wav")
    silence = noise(tmp_path / "silence.wav", 0, data=np.zeros((4410, 2)))
    g = Graph()
    add_output(g, "Out", add_match(g, add_input(g, "Silence", silence), add_input(g, "Song", song)))
    ok, _, lines = run(make_plan(g), out)
    assert ok and (WARNING, "Song or Silence is silent, so Song was left as it is.") in lines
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
