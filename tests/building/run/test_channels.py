import os

import numpy as np
import pytest
import soundfile

from build_helpers import add_input, add_output, add_split, problems, read, run, tone
from building import names
from building.build import make_plan
from building.plan import DONE, INFO
from document.graph import Graph
from dsp import mid_side


def test_chained_splits_are_described_by_their_source(tmp_path):
    g = Graph()
    first = add_split(g, add_input(g, "Song", tone(tmp_path / "song.wav")))
    second = g.add_node("split_mid_side", 0, 0).id
    g.connect(first, 1, second, 0)
    add_output(g, "Out", second, 0)
    assert "Splitting Song side into center and side" in [s.label for s in make_plan(g).steps]


def add_invert(g: Graph, source: int | None, src_output=0, channels="") -> int:
    node = g.add_node("invert", 250, 0)
    g.set_value(node.id, "channels", channels)
    if source is not None:
        g.connect(source, src_output, node.id, 0)
    return node.id


def test_inverted_outputs_are_named_after_their_source(tmp_path):
    g = Graph()
    song = add_input(g, "Song", tone(tmp_path / "song.wav"))
    add_output(g, "", add_invert(g, song), y=0)
    add_output(g, "", add_invert(g, add_split(g, song), 0), y=100)
    add_output(g, "", add_invert(g, None), y=200)
    assert list(names.output_names(g).values()) == ["Song inverted", "Song center inverted", "Invert inverted"]


def test_unconnected_invert_is_a_problem(tmp_path):
    g = Graph()
    add_output(g, "Out", add_invert(g, None))
    assert "Invert" in " ".join(problems(g))


def test_build_writes_the_split(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    path = tone(tmp_path / "song.wav")
    g = Graph()
    split = add_split(g, add_input(g, "Song", path))
    add_output(g, "Mid", split, 0, y=0)
    add_output(g, "Side", split, 1, y=100)

    ok, labels, lines = run(make_plan(g), out)
    assert ok
    assert [i for i, _ in labels] == [0, 1, 2, 3, 4, 5, 6]
    assert lines[-1] == (DONE, f"Done. Wrote 2 files to {out}.")
    assert sorted(os.listdir(out)) == ["Mid.wav", "Side.wav"]  # and no temporary files left

    source = soundfile.read(path, dtype="float64")[0]
    mid, side = read(out / "Mid.wav"), read(out / "Side.wav")
    expected_mid, expected_side = mid_side.split_paulus_torcoli(source)
    assert np.array_equal(mid, expected_mid.astype(np.float32))
    assert np.array_equal(side, expected_side.astype(np.float32))


@pytest.mark.parametrize("channels, signs", [("", (-1, -1)), ("left", (-1, 1)), ("right", (1, -1))])
def test_build_writes_the_inverted_audio(tmp_path, channels, signs):
    out = tmp_path / "out"
    out.mkdir()
    path = tone(tmp_path / "song.wav")
    g = Graph()
    add_output(g, "Out", add_invert(g, add_input(g, "Song", path), channels=channels))
    plan = make_plan(g)
    assert "Inverting Song" in [s.label for s in plan.steps]
    assert run(plan, out)[0]
    source = read(path)
    assert np.array_equal(read(out / "Out.wav"), source * np.array(signs, dtype=np.float32))


def add_map_channels(g: Graph, source: int | None, left: str = "", right: str = "") -> int:
    node = g.add_node("map_channels", 250, 0)
    if source is not None:
        g.connect(source, 0, node.id, 0)
    g.set_value(node.id, "left", left)
    g.set_value(node.id, "right", right)
    return node.id


def test_map_channels_outputs_are_named_after_their_source_and_routing(tmp_path):
    g = Graph()
    song = add_input(g, "Song")
    for y, (left, right) in enumerate([("right", "left"), ("", "left"), ("right", ""), ("mono", "mono"),
                                       ("mono", ""), ("", "")]):
        add_output(g, "", add_map_channels(g, song, left, right), y=100 * y)
    assert list(names.output_names(g).values()) == [
        "Song channels swapped", "Song left channel", "Song right channel", "Song mono", "Song channels rerouted",
        "Song"]


def test_unconnected_map_channels_is_a_problem(tmp_path):
    g = Graph()
    add_output(g, "Out", add_map_channels(g, None, "mono", "mono"))
    assert "Map Channels" in " ".join(problems(g))


@pytest.mark.parametrize("left, right, label, expected", [
    ("right", "left", "Swapping the channels of Song", lambda x: x[:, [1, 0]]),
    ("", "left", "Copying the left channel of Song to both channels", lambda x: x[:, [0, 0]]),
    ("right", "", "Copying the right channel of Song to both channels", lambda x: x[:, [1, 1]]),
    ("mono", "mono", "Mixing Song down to mono", lambda x: np.column_stack([(x[:, 0] + x[:, 1]) / 2] * 2)),
    ("", "mono", "Rerouting the channels of Song", lambda x: np.column_stack([x[:, 0], (x[:, 0] + x[:, 1]) / 2])),
])
def test_build_writes_the_rerouted_channels(tmp_path, left, right, label, expected):
    out = tmp_path / "out"
    out.mkdir()
    path = tone(tmp_path / "song.wav")
    g = Graph()
    song = add_input(g, "Song", path)
    add_output(g, "Out", add_map_channels(g, song, left, right), y=0)
    add_output(g, "Same", add_map_channels(g, song), y=100)
    plan = make_plan(g)
    labels = [s.label for s in plan.steps]
    assert [step for step in labels if "Song" in step] == [label]  # left as it is needs no step of its own
    assert run(plan, out)[0]
    source = read(path).astype(np.float64)
    assert np.allclose(read(out / "Out.wav"), expected(source), atol=1e-7)
    assert np.array_equal(read(out / "Same.wav"), read(path))


def test_mono_input_is_logged_and_copied(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    g = Graph()
    add_output(g, "Out", add_input(g, "Mono", tone(tmp_path / "mono.wav", channels=1)))
    ok, _, lines = run(make_plan(g), out)
    assert ok and (INFO, "mono.wav is mono; using it on both channels.") in lines
    data = read(out / "Out.wav")
    assert np.array_equal(data[:, 0], data[:, 1])
