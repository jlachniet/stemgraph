"""Builds that send audio MVSEP processed before, made by another chain of nodes: the earlier result is used."""

import os

import numpy as np

from building import recipes
from building.build import make_plan
from building.plan import INFO
from document.graph import Graph
from dsp import audio
from mvsep.remote import remote
from mvsep_helpers import add_input, add_mvsep, add_output, result_key, run, song_graph
from strings import progress_text

# The key 0.1.0 saved the result of test_a_result_key_is_worked_out_as_by_the_released_version's graph under
PINNED = "ad5059a203281a58e9c4ac6a95c2cf3bb30f145e7682583e57488bc36607af7c"
# The key 0.1.0 saved the result of test_an_old_match_levels_result_key_is_kept's graph under, made by a Match Level
PINNED_MATCH_LEVEL = "bdbcf5d35cf1f35b9e3feb73bd416a7a6bcd2ecf440db88f6edcbbab3cb9c4e3"
SAME = (INFO, progress_text.LOG_MVSEP_SAME_AUDIO.format(source="Song 0 dB"))  # as the log names a Gain's audio


def gain_graph(tmp_path, models, value: str = ""):
    """The song graph's audio sent through a Gain first: the same audio, unless `value` changes it, made by another
    chain."""
    g, song, _ = song_graph(tmp_path, models)
    for node_id in [n for n in g.nodes if g.nodes[n].type_key != "input"]:
        g.remove_node(node_id)
    gain = g.add_node("gain", 100, 0)
    g.set_value(gain.id, "gain", value)
    g.connect(song, 0, gain.id, 0)
    mvsep_node = add_mvsep(g, models, gain.id)
    add_output(g, "Vocals", mvsep_node, 0, y=0)
    add_output(g, "Other", mvsep_node, 1, y=100)
    return g, mvsep_node


def build(tmp_path, folder: str, plan, fake, cancelled=lambda: False):
    os.makedirs(tmp_path / folder, exist_ok=True)
    return run(plan, tmp_path / folder, fake, cancelled)


def test_the_same_audio_from_another_chain_uses_the_earlier_result(tmp_path, models, cache, fake):
    g, _, _ = song_graph(tmp_path, models)
    assert build(tmp_path, "first", make_plan(g, models, cache, True), fake)[0]
    other, _ = gain_graph(tmp_path, models)
    plan = make_plan(other, models, cache, True)
    assert plan.credits > 0  # only the build can tell it's the same audio
    ok, _, lines = build(tmp_path, "second", plan, fake)
    assert ok, lines
    assert SAME in lines and fake.created == 1
    for name in ("Vocals.wav", "Other.wav"):
        assert (tmp_path / "first" / name).read_bytes() == (tmp_path / "second" / name).read_bytes()

    again = make_plan(other, models, cache, has_key=False)  # known now: nothing to pay, no key needed
    assert again.paid == [] and again.credits == 0
    labels = [step.label for step in again.steps]
    assert progress_text.STEP_CACHED.format(source="Song 0 dB") in labels
    assert not any(label.startswith("Loading song.wav") for label in labels)  # what made the audio isn't needed
    ok, _, lines = build(tmp_path, "third", again, fake)
    assert ok and SAME not in lines and fake.created == 1


def test_two_chains_making_the_same_audio_in_one_build_send_it_once(tmp_path, models, cache, fake):
    g, song, direct = song_graph(tmp_path, models)
    gain = g.add_node("gain", 100, 300)
    g.connect(song, 0, gain.id, 0)
    via_gain = add_mvsep(g, models, gain.id)
    add_output(g, "Vocals 2", via_gain, 0, y=200)
    plan = make_plan(g, models, cache, True)
    assert plan.result_keys[direct] != plan.result_keys[via_gain]
    ok, _, lines = build(tmp_path, "out", plan, fake)
    assert ok, lines
    assert fake.created == 1 and lines.count(SAME) == 1
    first, second = (audio.read(tmp_path / "out" / name)[0] for name in ("Vocals.wav", "Vocals 2.wav"))
    np.testing.assert_array_equal(first, second)
    assert make_plan(g, models, cache, True).credits == 0


def test_the_same_audio_as_a_job_still_running_picks_that_job_up(tmp_path, models, cache, fake, monkeypatch):
    """Even when the build that found it is cancelled at once, the next one knows it costs nothing."""
    fake.polls = 1000
    g, _, _ = song_graph(tmp_path, models)
    assert not build(tmp_path, "out", make_plan(g, models, cache, True), fake, lambda: bool(fake.jobs))[0]
    found = []
    reuse = remote.MvsepRunner.reuse
    monkeypatch.setattr(remote.MvsepRunner, "reuse", lambda runner, job: found.append(reuse(runner, job)) or found[-1])
    other, _ = gain_graph(tmp_path, models)
    assert not build(tmp_path, "out", make_plan(other, models, cache, True), fake, lambda: bool(found))[0]
    assert found == [True] and fake.created == 1

    fake.jobs["job1"]["polls"] = 0
    again = make_plan(other, models, cache, has_key=False)
    assert [(job.credits, job.resumed) for job in again.paid] == [(0, True)]
    ok, labels, lines = build(tmp_path, "out", again, fake)
    assert ok, lines
    assert progress_text.STEP_RESUME.format(source="Song 0 dB") in labels and fake.created == 1


def test_different_audio_is_sent(tmp_path, models, cache, fake):
    g, _, _ = song_graph(tmp_path, models)
    assert build(tmp_path, "first", make_plan(g, models, cache, True), fake)[0]
    louder, _ = gain_graph(tmp_path, models, "1")
    ok, _, lines = build(tmp_path, "second", make_plan(louder, models, cache, True), fake)
    assert ok, lines
    assert fake.created == 2


def test_what_follows_the_same_audio_from_another_chain_is_known_to_be_the_same(tmp_path, models, cache, fake):
    g, _, direct = song_graph(tmp_path, models)
    other, via_gain = gain_graph(tmp_path, models)
    assert build(tmp_path, "first", make_plan(g, models, cache, True), fake)[0]
    assert build(tmp_path, "second", make_plan(other, models, cache, True), fake)[0]
    keys = [result_key(graph, add_mvsep(graph, models, node_id), cache)
            for graph, node_id in ((g, direct), (other, via_gain))]
    assert keys[0] == keys[1]


def test_the_audio_key_depends_on_everything_sent():
    samples = np.random.default_rng(0).uniform(-1, 1, (100, 2)).astype(np.float32)
    key = recipes.audio_key("40", {"add_opt1": "1"}, 44100, samples)
    assert key == recipes.audio_key("40", {"add_opt1": "1", "add_opt2": ""}, 44100, samples.copy())
    changed = samples.copy()
    changed[50, 1] = np.nextafter(changed[50, 1], np.float32(2))
    assert len({key, recipes.audio_key("41", {"add_opt1": "1"}, 44100, samples),
                recipes.audio_key("40", {"add_opt1": "2"}, 44100, samples),
                recipes.audio_key("40", {"add_opt1": "1"}, 48000, samples),
                recipes.audio_key("40", {"add_opt1": "1"}, 44100, changed),
                recipes.audio_key("40", {"add_opt1": "1"}, 44100, samples.reshape(200, 1))}) == 6


def test_a_result_key_is_worked_out_as_by_the_released_version(tmp_path, models):
    """0.1.0 saved results under these keys: a change to how they're worked out would lose every one of them."""
    path = str(tmp_path / "song.wav")
    audio.write_wav(path, np.linspace(-0.5, 0.5, 2000, dtype=np.float32).reshape(1000, 2), 44100)
    g = Graph()
    mvsep_node = add_mvsep(g, models, add_input(g, path, "Song"))
    feeds = {(c.dst, c.dst_input): (c.src, c.src_output) for c in g.connections}
    file_info = {recipes.file_key(path): (path, 44100, 2, 1000)}
    assert recipes.Recipes(g, feeds, file_info).key(mvsep_node) == PINNED


def test_an_old_match_levels_result_key_is_kept(tmp_path, models):
    """0.1.0's Match Levels load as Match Stems to Mix nodes that take the stem as already aligned (see
    old_nodes.py): what they send keeps the key 0.1.0 saved its result under."""
    paths = []
    for name, scale in (("song", 0.5), ("stem", 0.25)):
        path = str(tmp_path / f"{name}.wav")
        audio.write_wav(path, np.linspace(-scale, scale, 2000, dtype=np.float32).reshape(1000, 2), 44100)
        paths.append(path)
    g = Graph()
    song, stem = add_input(g, paths[0], "Song"), add_input(g, paths[1], "Stem")
    subtract = g.add_node("match_stems", 100, 0).id
    g.set_value(subtract, "alignment", "aligned")
    g.connect(song, 0, subtract, 0)
    g.connect(stem, 0, subtract, 1)
    mvsep_node = add_mvsep(g, models, None)
    g.connect(subtract, 1, mvsep_node, 0)
    feeds = {(c.dst, c.dst_input): (c.src, c.src_output) for c in g.connections}
    file_info = {recipes.file_key(p): (p, 44100, 2, 1000) for p in paths}
    assert recipes.Recipes(g, feeds, file_info).key(mvsep_node) == PINNED_MATCH_LEVEL
