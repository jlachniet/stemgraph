import os

import numpy as np
import pytest
import soundfile

from alignment.drift import geometry
from alignment.fast_drift import fast_drift
from building import separate_checks
from building.build import make_plan
from building.plan import COLLECT, SUBMIT, BuildProblems, PaidJob
from document.graph import Graph
from dsp import audio
from separate_helpers import add_input, add_output, add_separate, run, save_separation, song_graph, tone
from strings import build_text, node_text


def plan_problems(g, models=None, cache=None, has_key=True) -> list[str]:
    with pytest.raises(BuildProblems) as raised:
        make_plan(g, models, cache, has_key)
    return raised.value.problems


def test_a_separate_node_without_a_model_is_a_problem(tmp_path, models, cache):
    g = Graph()
    song = add_input(g, tone(tmp_path / "song.wav"))
    node = g.add_node("mvsep", 0, 0)
    g.connect(song, 0, node.id, 0)
    out = g.add_node("output", 0, 0)
    g.set_value(out.id, "name", "Out")
    g.set_outputs(node.id, [("vocals", "Vocals")])
    g.connect(node.id, 0, out.id, 0)
    assert plan_problems(g, models, cache) == [build_text.SEPARATE_NO_MODEL.format(node=node_text.NODE_MVSEP)]


def test_a_new_separation_needs_an_api_key(tmp_path, models, cache):
    g, _, _ = song_graph(tmp_path, models)
    assert plan_problems(g, models, cache, has_key=False) == [build_text.SEPARATE_NO_KEY]


def test_a_removed_model_is_a_problem_unless_its_separation_is_saved(tmp_path, models, cache):
    g, _, separate = song_graph(tmp_path, models)
    g.set_value(separate, "model", "999")
    g.set_value(separate, "model_name", "Gone Model")
    expected = build_text.SEPARATE_MODEL_REMOVED.format(model="Gone Model", source="Song.wav".removesuffix(".wav"))
    assert plan_problems(g, models, cache) == [expected.replace('"Song"', '"Song"')]

    save_separation(cache, g, separate, model="999")
    plan = make_plan(g, models, cache, has_key=False)  # nothing to pay for, so no key needed
    assert plan.paid == []
    assert [step.kind for step in plan.steps] == [COLLECT] + [""] * 5  # prepare 2, check levels, write 2


def test_an_unknown_list_of_models_is_a_problem_unless_the_separation_is_saved(tmp_path, models, cache):
    g, _, separate = song_graph(tmp_path, models)
    expected = build_text.SEPARATE_NO_CATALOG.format(source="Song", model=models.model("40").name)
    assert plan_problems(g, None, cache) == [expected]
    save_separation(cache, g, separate)
    make_plan(g, None, cache)


def test_options_and_outputs_the_model_no_longer_has_are_problems(tmp_path, models, cache):
    g, _, separate = song_graph(tmp_path, models)
    g.set_value(separate, "add_opt2", "77")
    model = models.model("40")
    option = next(f for f in model.fields if f.name == "add_opt2").label.rstrip(":")
    assert plan_problems(g, models, cache) == [build_text.SEPARATE_OPTION_REMOVED.format(option=option,
                                                                                         model=model.name)]
    g.set_value(separate, "add_opt2", "2")
    g.set_outputs(separate, [("vocals", "Vocals"), ("drums", "Drums")])  # the wire to "other" goes
    other_output = next(n.id for n in g.nodes.values() if n.values.get("name") == "Other")
    g.connect(separate, 1, other_output, 0)
    assert plan_problems(g, models, cache) == [build_text.SEPARATE_OUTPUT_GONE.format(model=model.name,
                                                                                      output="Drums")]


def test_audio_past_mvseps_limits_is_a_problem(tmp_path, models, cache, monkeypatch):
    g, _, _ = song_graph(tmp_path, models)
    monkeypatch.setattr(separate_checks, "MAX_MEGABYTES", 0)
    assert plan_problems(g, models, cache) == [build_text.SEPARATE_TOO_BIG.format(source="Song", size=0)]
    monkeypatch.setattr(separate_checks, "MAX_MINUTES", 0)
    assert plan_problems(g, models, cache) == [build_text.SEPARATE_TOO_LONG.format(source="Song", minutes=0)]


def test_the_plan_lists_what_each_separation_costs_at_most(tmp_path, models, cache):
    g, _, separate = song_graph(tmp_path, models, frames=44100 * 121)  # 2 whole minutes
    plan = make_plan(g, models, cache, has_key=True)
    assert plan.paid == [PaidJob("Song", models.model("40").name, 121.0, 2)]
    assert plan.credits == 2


def aligned_graph(tmp_path, models, alignment: str = "", mode: str = "", frames=4410, stem_frames=4410,
                  model_id: str = "40"):
    """Song and Stem → Align (Stem to Song) → Separate → Output."""
    g = Graph()
    song = add_input(g, tone(tmp_path / "song.wav", frames), "Song")
    stem = add_input(g, tone(tmp_path / "stem.wav", stem_frames, seed=2), "Stem")
    align = g.add_node("align", 300, 0).id
    g.set_value(align, "alignment", alignment)
    g.set_value(align, "drift", mode)
    g.connect(song, 0, align, 0)
    g.connect(stem, 0, align, 1)
    separate = add_separate(g, models, None, model_id)
    g.connect(align, 0, separate, 0)
    add_output(g, "Vocals", separate, 0)
    return g


@pytest.mark.parametrize("alignment, mode, longest", [
    ("correlation", "", audio.longest_aligned),
    ("drift", "", fast_drift.longest_aligned),
    ("drift", "exhaustive", geometry.longest_aligned),
])
def test_a_separation_after_an_align_is_paid_for_at_the_longest_the_alignment_can_make_it(
        tmp_path, models, cache, alignment, mode, longest):
    # Aligned, the stem can start as late as the song's end: longer than either.
    g = aligned_graph(tmp_path, models, alignment, mode, frames=44100 * 50, stem_frames=44100 * 40)
    [job] = make_plan(g, models, cache, has_key=True).paid
    assert job.seconds == longest(44100 * 40, 44100 * 50) / 44100 and job.seconds > 89
    assert job.credits == 1 and not job.exact


def test_a_separation_after_a_subtract_is_paid_for_at_the_longest_its_aligned_minus_can_make_it(tmp_path, models,
                                                                                               cache):
    g = Graph()
    song = add_input(g, tone(tmp_path / "song.wav", 44100 * 50), "Song")
    stem = add_input(g, tone(tmp_path / "stem.wav", 44100 * 40, seed=2), "Stem")
    subtract = g.add_node("subtract", 300, 0).id
    g.set_value(subtract, "alignment", "correlation")
    g.connect(song, 0, subtract, 0)
    g.connect(stem, 0, subtract, 1)
    separate = add_separate(g, models, None)
    g.connect(subtract, 0, separate, 0)
    add_output(g, "Vocals", separate, 0)
    other = add_separate(g, models, None)
    g.connect(subtract, 1, other, 0)  # what was subtracted: the aligned stem
    add_output(g, "Removed", other, 0, y=100)
    longest = audio.longest_aligned(44100 * 40, 44100 * 50) / 44100
    assert [(job.seconds, job.exact) for job in make_plan(g, models, cache, has_key=True).paid] == [
        (longest, False), (longest, False)]

    g.set_value(subtract, "align", "off")  # nothing moves: as long as the longer input, exactly
    assert [(job.seconds, job.exact) for job in make_plan(g, models, cache, has_key=True).paid] == [
        (50.0, True), (40.0, True)]


def test_audio_that_may_turn_out_too_long_for_mvsep_is_paid_for_at_its_limit(tmp_path, models, cache,
                                                                            monkeypatch):
    g = aligned_graph(tmp_path, models, "correlation", frames=44100 * 50, stem_frames=44100 * 40)
    monkeypatch.setattr(separate_checks, "MAX_MINUTES", 1)  # the longest it can be is past it, but it may not be
    [job] = make_plan(g, models, cache, has_key=True).paid
    assert job.seconds == 60.0 and job.credits == 1


def test_a_separation_of_audio_aligned_past_the_references_end_costs_what_was_confirmed(tmp_path, models, cache,
                                                                                       fake):
    # The stem starts with the song's last 3 seconds, so aligned it ends 1:03 in, past either file's 0:33. The
    # model costs twice as much a minute as most, so that this takes 2 credits.
    g = aligned_graph(tmp_path, models, "correlation", model_id="26")
    song = np.random.default_rng(1).uniform(-0.5, 0.5, (44100 * 33, 2)).astype(np.float32)
    rest = np.random.default_rng(2).uniform(-0.5, 0.5, (44100 * 30, 2)).astype(np.float32)
    soundfile.write(tmp_path / "song.wav", song, 44100, subtype="FLOAT")
    soundfile.write(tmp_path / "stem.wav", np.concatenate((song[-44100 * 3:], rest)), 44100, subtype="FLOAT")
    align = next(n.id for n in g.nodes.values() if n.type_key == "align")
    g.set_value(align, "precision", "whole_sample")
    plan = make_plan(g, models, cache, has_key=True)
    assert plan.credits == 2  # 1:06 at most
    os.makedirs(tmp_path / "out")
    ok, _, lines = run(plan, tmp_path / "out", fake)
    assert ok, lines
    [job] = fake.jobs.values()
    assert len(job["data"]) == 44100 * 63


def test_nodes_separating_the_same_audio_the_same_way_share_one_separation(tmp_path, models, cache):
    g, song, first = song_graph(tmp_path, models)
    second = add_separate(g, models, song)
    add_output(g, "Vocals again", second, 0, y=200)
    plan = make_plan(g, models, cache, True)
    assert len(plan.paid) == 1
    assert plan.separations[first] == plan.separations[second]
    assert [step.kind for step in plan.steps].count(SUBMIT) == 1
