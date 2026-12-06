import os
import threading

from building import recipes
from building.build import make_plan
from building.plan import ERROR, INFO, WARNING, PaidJob
from separate_helpers import run, song_graph, tone
from strings import progress_text


def test_a_separation_cancelled_while_mvsep_works_is_picked_up_by_the_next_build(tmp_path, models, cache, fake):
    fake.polls = 1000
    g, _, separate = song_graph(tmp_path, models)
    plan = make_plan(g, models, cache, True)
    os.makedirs(tmp_path / "out")
    cancel = threading.Event()

    def cancelled():
        if fake.jobs and any(job["polls"] < 990 for job in fake.jobs.values()):
            cancel.set()
        return cancel.is_set()

    ok, _, lines = run(plan, tmp_path / "out", fake, cancelled)
    assert not ok
    assert (INFO, progress_text.LOG_SEPARATION_LEFT_RUNNING.format(source="Song")) in lines
    key = plan.separations[separate]
    assert cache.pending(key) == "job1"

    fake.jobs["job1"]["polls"] = 0
    again = make_plan(g, models, cache, has_key=False)  # nothing new to pay for
    assert again.paid == [PaidJob("Song", models.model("40").name, 0.1, 0, resumed=True)]
    ok, labels, lines = run(again, tmp_path / "out", fake)
    assert ok, lines
    assert progress_text.STEP_RESUME.format(source="Song") in labels
    assert fake.created == 1
    assert cache.pending(key) is None


def test_a_separation_whose_reply_was_lost_is_found_in_the_history(tmp_path, models, cache, fake):
    fake.lose_reply = True
    g, _, _ = song_graph(tmp_path, models)
    plan = make_plan(g, models, cache, True)
    os.makedirs(tmp_path / "out")
    ok, _, lines = run(plan, tmp_path / "out", fake)
    assert ok, lines
    assert fake.created == 1


def test_audio_longer_than_confirmed_is_not_sent(tmp_path, models, cache, fake):
    g, song, separate = song_graph(tmp_path, models)
    plan = make_plan(g, models, cache, True)
    assert plan.credits == 1
    tone(tmp_path / "song.wav", frames=44100 * 121)  # replaced after confirming: 2 credits
    os.makedirs(tmp_path / "out")
    ok, _, lines = run(plan, tmp_path / "out", fake)
    assert not ok
    longer = progress_text.SEPARATE_LONGER_THAN_CONFIRMED.format(source="Song", credits=2, confirmed=1)
    assert lines[-1] == (ERROR, longer)
    assert fake.created == 0


def test_audio_found_longer_than_estimated_is_estimated_at_that_length_next_time(tmp_path, models, cache,
                                                                                 monkeypatch):
    g, _, separate = song_graph(tmp_path, models)
    monkeypatch.setitem(recipes.measured_frames, recipes.separation_key(g, separate), 44100 * 121)
    assert make_plan(g, models, cache, True).credits == 2


def test_what_mvsep_charged_is_logged(tmp_path, models, cache, fake):
    fake.charge = 3
    fake.subtype = "PCM_16"
    g, _, _ = song_graph(tmp_path, models)
    plan = make_plan(g, models, cache, True)
    os.makedirs(tmp_path / "out")
    ok, _, lines = run(plan, tmp_path / "out", fake)
    assert ok, lines
    assert (INFO, progress_text.LOG_CHARGED.format(source="Song", credits=3)) in lines
    not_float = progress_text.LOG_NOT_FLOAT.format(source="Song", stem="Vocals", subtype="PCM_16")
    assert (WARNING, not_float) in lines
