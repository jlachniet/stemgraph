import itertools
import os
import threading

import numpy as np
import soundfile

from building.build import make_plan
from building.plan import ERROR, INFO
from document.field_values import MVSEP_OPTIONS
from document.graph import Graph
from mvsep.api import mvsep
from mvsep.api.models import resolve_outputs
from mvsep_helpers import add_input, add_mvsep, add_output, run, song_graph, tone
from strings import progress_text


def texts(lines) -> list[str]:
    return [text for _, text in lines]


def test_an_mvsep_job_on_whichever_result_comes_first_is_sent_first(tmp_path, models, cache, fake):
    # Song → A → B and Drums → C → D, where MVSEP takes much longer over A than C: D is sent as soon as C's result
    # is in, without waiting for A's.
    fake.job_polls = [40, 1, 1, 1]
    g = Graph()
    a = add_mvsep(g, models, add_input(g, tone(tmp_path / "song.wav"), "Song"))
    b = add_mvsep(g, models, None)
    g.connect(a, 0, b, 0)
    add_output(g, "B", b, 0)
    c = add_mvsep(g, models, add_input(g, tone(tmp_path / "drums.wav", seed=3), "Drums"))
    d = add_mvsep(g, models, None)
    g.connect(c, 0, d, 0)
    add_output(g, "D", d, 0, y=100)
    plan = make_plan(g, models, cache, True)
    os.makedirs(tmp_path / "out")
    ok, labels, lines = run(plan, tmp_path / "out", fake)
    assert ok, lines
    send_d = progress_text.STEP_SEND.format(source="Drums Vocals", model=models.model("40").name)
    assert labels.index(send_d) < labels.index(progress_text.STEP_COLLECT.format(source="Song"))
    assert sorted(os.listdir(tmp_path / "out")) == ["B.wav", "D.wav"]


def test_a_build_sends_waits_for_and_saves_an_mvsep_job(tmp_path, models, cache, fake):
    g, _, mvsep_node = song_graph(tmp_path, models)
    plan = make_plan(g, models, cache, True)
    os.makedirs(tmp_path / "out")
    ok, labels, lines = run(plan, tmp_path / "out", fake)
    assert ok, lines
    source = soundfile.read(tmp_path / "song.wav", dtype="float32")[0]
    vocals = soundfile.read(tmp_path / "out" / "Vocals.wav", dtype="float32")[0]
    other = soundfile.read(tmp_path / "out" / "Other.wav", dtype="float32")[0]
    np.testing.assert_allclose(vocals, source * 0.25, atol=1e-7)
    np.testing.assert_allclose(other, source * 0.75, atol=1e-7)

    # Each phase is logged, in order.
    logged = texts(lines)
    model = models.model("40").name
    phases = [
        progress_text.LOG_UPLOADING.format(source="Song", model=model, size="0.0")[:30],
        progress_text.LOG_UPLOAD_PROGRESS.format(source="Song", percent=25),
        progress_text.LOG_UPLOAD_PROGRESS.format(source="Song", percent=50),
        progress_text.LOG_UPLOAD_PROGRESS.format(source="Song", percent=75),
        progress_text.LOG_UPLOADED.format(source="Song"),
        progress_text.LOG_QUEUED.format(source="Song", position=2),
        progress_text.LOG_MVSEP_PROCESSING.format(source="Song"),
        progress_text.LOG_MVSEP_PROCESSED.format(source="Song"),
        progress_text.LOG_DOWNLOADING.format(source="Song", output="Vocals", number=1, count=2),
        *(progress_text.LOG_DOWNLOAD_PROGRESS.format(source="Song", output="Vocals", percent=p) for p in (25, 50, 75)),
        progress_text.LOG_DOWNLOADING.format(source="Song", output="Other", number=2, count=2),
        *(progress_text.LOG_DOWNLOAD_PROGRESS.format(source="Song", output="Other", percent=p) for p in (25, 50, 75)),
        progress_text.LOG_DOWNLOADED.format(source="Song", stems="Vocals, Other"),
    ]
    found = [next(i for i, text in enumerate(logged) if text.startswith(phase)) for phase in phases]
    assert found == sorted(found)
    # Waiting is shown as the step, but not logged: it would come between the upload's lines.
    waiting = progress_text.STEP_COLLECT.format(source="Song")
    assert waiting in labels and waiting not in logged

    # It's saved: the next build uses it, and pays nothing.
    key = plan.result_keys[mvsep_node]
    assert cache.get(key).outputs == {"vocals": "Vocals", "other": "Other"}
    assert cache.pending(key) is None
    again = make_plan(g, models, cache, has_key=False)
    assert again.paid == []
    ok, labels, lines = run(again, tmp_path / "out", fake)
    assert ok, lines
    assert progress_text.STEP_CACHED.format(source="Song") in labels
    assert fake.created == 1


def test_stems_at_another_rate_are_resampled_to_the_projects(tmp_path, models, cache, fake):
    g, _, _ = song_graph(tmp_path, models)
    g.set_setting("rate", "48000")
    plan = make_plan(g, models, cache, True)
    os.makedirs(tmp_path / "out")
    fake_rate = fake.create

    def create_at_44100(token, wav, *args, **kwargs):  # MVSEP may send stems back at another rate
        data, _ = soundfile.read(wav, dtype="float32")
        soundfile.write(wav, data[:4410], 44100, subtype="FLOAT")
        return fake_rate(token, wav, *args, **kwargs)

    fake.create = create_at_44100
    ok, _, lines = run(plan, tmp_path / "out", fake)
    assert ok, lines
    assert soundfile.info(tmp_path / "out" / "Vocals.wav").samplerate == 48000


def test_what_a_build_waits_on_follows_the_mvsep_job(tmp_path, models, cache, fake, monkeypatch):
    # Each phase lasts several of the build's checks on it, which come every 50 ms.
    monkeypatch.setattr(mvsep, "POLL_INTERVAL", 0.2)
    fake.upload_time = 0.4
    fake.download_time = 0.2
    g, _, _ = song_graph(tmp_path, models)
    plan = make_plan(g, models, cache, True)
    os.makedirs(tmp_path / "out")
    shown = []
    ok, labels, lines = run(plan, tmp_path / "out", fake, shown=shown)
    assert ok, lines
    # Waiting is shown as the step waited for, with the job's phase next to the count; then the stems are
    # read and the files written.
    expected = [progress_text.STEP_COLLECT.format(source="Song"), progress_text.ACTIVITY_UPLOAD,
                progress_text.ACTIVITY_QUEUE_POSITION.format(position=2), progress_text.ACTIVITY_MVSEP_PROCESSING,
                progress_text.ACTIVITY_DOWNLOAD, progress_text.ACTIVITY_READING, progress_text.ACTIVITY_WRITING]
    remaining = iter(shown)
    assert all(text in remaining for text in expected), shown  # in this order
    assert shown[0] == progress_text.STEP_LOAD.format(file="song.wav") and shown[1] == progress_text.ACTIVITY_READING
    activities = [text for text in shown if text not in labels]
    assert all(a != b for a, b in itertools.pairwise(activities))  # each change is passed on once


def test_mvsep_jobs_run_side_by_side_with_one_upload_and_one_download_at_a_time(tmp_path, models, cache, fake):
    fake.polls = 6
    fake.upload_time = 0.05
    fake.download_time = 0.05
    g = Graph()
    for number in range(3):
        song = add_input(g, tone(tmp_path / f"song{number}.wav", seed=number), f"Song {number}")
        mvsep_node = add_mvsep(g, models, song)
        add_output(g, f"Vocals {number}", mvsep_node, 0, y=number * 100)
        add_output(g, f"Other {number}", mvsep_node, 1, y=number * 100 + 50)
    other = add_input(g, tone(tmp_path / "drums.wav", seed=9), "Drums")
    invert = g.add_node("invert", 0, 0)
    g.connect(other, 0, invert.id, 0)
    add_output(g, "Drums inverted", invert.id, y=-100)
    plan = make_plan(g, models, cache, True)
    os.makedirs(tmp_path / "out")
    busy_during_local_work = []

    def started(label):
        if label == progress_text.STEP_INVERT.format(source="Drums"):
            busy_during_local_work.append(fake.processing() + fake.uploading)

    ok, _, lines = run(plan, tmp_path / "out", fake, started=started)
    assert ok, lines
    assert fake.created == 3
    assert fake.max_uploading == 1
    assert fake.max_downloading == 1
    assert fake.max_processing >= 2
    assert busy_during_local_work and busy_during_local_work[0] > 0


def test_a_failed_mvsep_job_fails_the_build(tmp_path, models, cache, fake):
    fake.fail = True
    g, _, mvsep_node = song_graph(tmp_path, models)
    plan = make_plan(g, models, cache, True)
    os.makedirs(tmp_path / "out")
    ok, _, lines = run(plan, tmp_path / "out", fake)
    assert not ok
    failed = progress_text.MVSEP_FAILED.format(source="Song", reason="The model crashed")
    assert lines[-1] == (ERROR, failed)
    assert os.listdir(tmp_path / "out") == []
    assert cache.pending(plan.result_keys[mvsep_node]) is None  # it may be tried again


def test_cancelling_an_upload_sends_nothing(tmp_path, models, cache, fake):
    cancel = threading.Event()
    fake.on_upload = cancel.set
    g, _, mvsep_node = song_graph(tmp_path, models)
    plan = make_plan(g, models, cache, True)
    os.makedirs(tmp_path / "out")
    ok, _, lines = run(plan, tmp_path / "out", fake, cancel.is_set)
    assert not ok
    assert (INFO, progress_text.LOG_CANCELLED) in lines
    assert fake.created == 0
    assert cache.pending(plan.result_keys[mvsep_node]) is None


def test_outputs_mvsep_returns_but_the_node_doesnt_list_are_kept_and_logged(tmp_path, models, cache, fake):
    fake.stems = {"vocals": 0.25, "other": 0.5, "vocals-max-fft": 0.25}
    g, _, mvsep_node = song_graph(tmp_path, models)
    plan = make_plan(g, models, cache, True)
    os.makedirs(tmp_path / "out")
    ok, _, lines = run(plan, tmp_path / "out", fake)
    assert ok, lines
    assert (INFO, progress_text.LOG_MORE_OUTPUTS.format(source="Song", stems="Vocals max fft")) in lines
    result = cache.get(plan.result_keys[mvsep_node])
    assert result.outputs == {"vocals": "Vocals", "other": "Other", "vocals-max-fft": "Vocals max fft"}


def test_after_a_build_a_node_has_the_outputs_mvsep_really_returned(qapp, tmp_path, models, fake):
    from mvsep.api import catalog
    from ui.window.window import MainWindow

    fake.stems = {"vocals": 0.25, "vocals-max-fft": 0.75}  # no "other", which the node lists, and one it doesn't
    catalog.catalog().returned_path = str(tmp_path / "outputs.json")
    w = MainWindow()
    try:
        g = Graph()
        mvsep_node = add_mvsep(g, models, add_input(g, tone(tmp_path / "song.wav"), "Song"))
        add_output(g, "Vocals", mvsep_node, 0)
        w.view.set_graph(g, w.view.view_state())
        graph = w.view.scene().graph
        plan = make_plan(graph, models, w.store, True)
        os.makedirs(tmp_path / "out")
        ok, _, lines = run(plan, tmp_path / "out", fake)
        assert ok, lines
        w._use_results(plan)

        node = graph.nodes[mvsep_node]
        assert node.outputs == (("vocals", "Vocals"), ("vocals-max-fft", "Vocals max fft"))
        assert any(c.src == mvsep_node and c.src_output == 0 for c in graph.connections)  # the Vocals wire stays
        # The same model and options list them at once from now on, here and after a restart.
        model = models.model("40")
        chosen = {name: node.values.get(name, "") for name in MVSEP_OPTIONS}
        assert models.outputs(model, chosen) == list(node.outputs)
        assert make_plan(graph, models, w.store, True).paid == []  # and it builds from the saved result
        restarted = catalog.Catalog()
        restarted.load_saved(str(tmp_path / "no catalog.json"), str(tmp_path / "outputs.json"))
        assert restarted.returned == models.returned
        w.view.scene().undo()
        assert graph.nodes[mvsep_node].outputs == tuple(resolve_outputs(model, chosen))  # one undo step
    finally:
        w._saved = None
        w.is_modified = lambda: False
        w.close()
