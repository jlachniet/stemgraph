import numpy as np

from build_helpers import add_input, add_output, add_split, problems, read, run, tone
from building.build import make_plan
from building.names import output_names
from document.graph import Graph


def add_mix(g: Graph, *sources) -> int:
    """A Mix of the given (node, output) sources."""
    node = g.add_node("mix", 250, 0)
    for index, (source, output) in enumerate(sources):
        g.connect(source, output, node.id, index)
    return node.id


def test_mixed_outputs_are_named_after_their_sources(tmp_path):
    g = Graph()
    song, vocals, drums, bass, keys, pads = (add_input(g, name) for name in
                                             ("Song", "Vocals", "Drums", "Bass", "Keys", "Pads"))
    split = add_split(g, song)
    add_output(g, "", add_mix(g, (drums, 0), (bass, 0), (vocals, 0)), y=100)
    add_output(g, "", add_mix(g, (vocals, 0)), y=200)
    add_output(g, "", add_mix(g, (split, 0), (split, 1)), y=300)
    add_output(g, "", add_mix(g, *((n, 0) for n in (drums, bass, vocals, keys, pads, song))), y=400)
    add_output(g, "", add_mix(g), y=500)
    assert list(output_names(g).values()) == [
        "Drums + Bass + Vocals", "Vocals", "Song center + Song side",
        "Drums + Bass + 4 more", "Mix"]


def test_mix_with_nothing_connected_is_a_problem():
    g = Graph()
    add_output(g, "Out", add_mix(g))
    assert problems(g) == ["A Mix node has nothing connected to it."]


def add_gain(g: Graph, source: int | None, value: str = "") -> int:
    node = g.add_node("gain", 250, 0)
    if source is not None:
        g.connect(source, 0, node.id, 0)
    g.set_value(node.id, "gain", value)
    return node.id


def test_gain_outputs_are_named_after_their_source_and_level(tmp_path):
    g = Graph()
    song = add_input(g, "Song")
    add_output(g, "", add_gain(g, song, "-6"), y=0)
    add_output(g, "", add_gain(g, song, "2.5"), y=100)
    add_output(g, "", add_gain(g, song), y=200)
    assert list(output_names(g).values()) == ["Song −6 dB", "Song +2.5 dB", "Song 0 dB"]


def test_unconnected_gain_is_a_problem(tmp_path):
    g = Graph()
    add_output(g, "Out", add_gain(g, None, "-6"))
    assert "Gain" in " ".join(problems(g))


def test_build_writes_the_audio_at_the_gain(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    path = tone(tmp_path / "song.wav")
    g = Graph()
    song = add_input(g, "Song", path)
    add_output(g, "Quieter", add_gain(g, song, "-6"), y=0)
    add_output(g, "Same", add_gain(g, song), y=100)
    plan = make_plan(g)
    labels = [s.label for s in plan.steps]
    assert "Changing the level of Song by −6 dB" in labels
    assert len([label for label in labels if label.startswith("Changing")]) == 1  # 0 dB needs no step
    assert run(plan, out)[0]
    source = read(path).astype(np.float64)
    assert np.allclose(read(out / "Quieter.wav"), source * 10 ** (-6 / 20), atol=1e-7)
    assert np.array_equal(read(out / "Same.wav"), read(path))


def add_pan(g: Graph, source: int | None, value: str = "") -> int:
    node = g.add_node("pan", 250, 0)
    if source is not None:
        g.connect(source, 0, node.id, 0)
    g.set_value(node.id, "pan", value)
    return node.id


def test_pan_outputs_are_named_after_their_source_and_position(tmp_path):
    g = Graph()
    song = add_input(g, "Song")
    add_output(g, "", add_pan(g, song, "-30"), y=0)
    add_output(g, "", add_pan(g, song, "100"), y=100)
    add_output(g, "", add_pan(g, song), y=200)
    assert list(output_names(g).values()) == [
        "Song panned 30% left", "Song panned 100% right", "Song panned center"]


def test_unconnected_pan_is_a_problem(tmp_path):
    g = Graph()
    add_output(g, "Out", add_pan(g, None, "-30"))
    assert "Pan" in " ".join(problems(g))


def test_build_writes_the_panned_audio(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    path = tone(tmp_path / "song.wav")
    g = Graph()
    song = add_input(g, "Song", path)
    add_output(g, "Left", add_pan(g, song, "-50"), y=0)
    add_output(g, "Center", add_pan(g, song), y=100)
    plan = make_plan(g)
    labels = [s.label for s in plan.steps]
    assert "Panning Song 50% left" in labels
    assert len([label for label in labels if label.startswith("Panning")]) == 1  # center needs no step
    assert run(plan, out)[0]
    source = read(path).astype(np.float64)
    assert np.array_equal(read(out / "Left.wav")[:, 0], read(path)[:, 0])
    assert np.allclose(read(out / "Left.wav")[:, 1], source[:, 1] * np.tan(np.pi / 8), atol=1e-7)
    assert np.array_equal(read(out / "Center.wav"), read(path))


def test_build_writes_the_mix_padding_shorter_tracks(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    paths = [tone(tmp_path / f"{name}.wav", frames=frames)
             for name, frames in [("song", 4410), ("vocals", 2205), ("drums", 3000)]]
    g = Graph()
    names = ("Song", "Vocals", "Drums")
    song, vocals, drums = (add_input(g, name, path) for name, path in zip(names, paths, strict=True))
    add_output(g, "Out", add_mix(g, (song, 0), (vocals, 0), (drums, 0)))
    plan = make_plan(g)
    assert "Mixing Song + Vocals + Drums" in [s.label for s in plan.steps]
    assert run(plan, out)[0]
    song_data, vocals_data, drums_data = (read(path).astype(np.float64) for path in paths)
    expected = song_data.copy()
    expected[:len(vocals_data)] += vocals_data
    expected[:len(drums_data)] += drums_data
    assert np.array_equal(read(out / "Out.wav"), expected.astype(np.float32))
