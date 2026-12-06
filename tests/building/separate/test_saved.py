import os
import shutil

import numpy as np
import soundfile

from building.build import make_plan
from building.plan import ERROR, INFO
from document.graph import Graph
from separate_helpers import add_input, add_separate, run, save_separation, song_graph, tone
from separation.store.store import SeparationStore
from strings import progress_text


def test_a_later_build_from_the_saved_separation_gets_exactly_the_same_audio(tmp_path, models, cache, fake):
    """Even after MVSEP stops offering the model: what was paid for stays usable. A build reads the stored stems
    whether it just downloaded them or they were saved long ago, so the two builds write the same files."""
    import json
    from pathlib import Path

    from separation.mvsep import catalog

    g, _, separate = song_graph(tmp_path, models)
    first = tmp_path / "first"
    os.makedirs(first)
    ok, _, lines = run(make_plan(g, models, cache, True), first, fake)
    assert ok, lines

    # MVSEP no longer offers the model, and stemgraph has restarted.
    data = json.loads((Path(__file__).parents[2] / "fixtures" / "mvsep_algorithms.json").read_text(encoding="utf-8"))
    without = catalog.Catalog()
    without.set_data([entry for entry in data if str(entry.get("render_id")) != "40"])
    assert without.model("40") is None and without.models
    again = make_plan(g, without, SeparationStore(cache.folder), has_key=False)  # no key needed: nothing to pay
    assert again.paid == []
    second = tmp_path / "second"
    os.makedirs(second)
    ok, labels, lines = run(again, second, fake)
    assert ok, lines
    assert progress_text.STEP_CACHED.format(source="Song") in labels
    assert fake.created == 1  # only the first build sent anything
    for name in ("Vocals.wav", "Other.wav"):
        assert (first / name).read_bytes() == (second / name).read_bytes()
    source = soundfile.read(tmp_path / "song.wav", dtype="float32")[0]
    vocals = soundfile.read(second / "Vocals.wav", dtype="float32")[0]
    np.testing.assert_allclose(vocals, source * 0.25, atol=0.125 / 2**23)  # within half a 24-bit step of its peak


def test_a_separation_is_kept_as_flac_and_the_size_limit_is_kept(tmp_path, models, fake):
    trash_folder = tmp_path / "bin"
    os.makedirs(trash_folder)
    moved = []

    def trash(path, size):
        moved.append(os.path.basename(path))
        os.rename(path, trash_folder / os.path.basename(path))
        return True

    store = SeparationStore(str(tmp_path / "store"), trash, limit=1)  # nothing fits, but what's in use stays
    old = SeparationStore(store.folder)
    earlier = Graph()  # a separation made before, of other audio, which this build doesn't use
    key = save_separation(old, earlier, add_separate(earlier, models, add_input(
        earlier, tone(tmp_path / "other.wav", seed=5), "Other song")))
    g, _, separate = song_graph(tmp_path, models)
    fake.charge = 7
    plan = make_plan(g, models, store, True)
    os.makedirs(tmp_path / "out")
    ok, _, lines = run(plan, tmp_path / "out", fake)
    assert ok, lines
    made = plan.separations[separate]
    assert sorted(os.listdir(os.path.join(store.folder, made))) == ["manifest.json", "other.flac", "vocals.flac"]
    assert store.get(made).credits == 7
    assert moved == [key.key]  # the one not used since stemgraph started
    assert store.evicted(key.key)["job"] == "oldjob"
    assert any(kind == INFO and text.startswith("Moved the saved MVSEP result") for kind, text in lines)


def test_an_evicted_separation_is_downloaded_again_free_if_mvsep_still_has_it(tmp_path, models, fake):
    store = SeparationStore(str(tmp_path / "store"), lambda path, size: shutil.rmtree(path) or True, limit=1)
    g, _, separate = song_graph(tmp_path, models)
    os.makedirs(tmp_path / "out")
    assert run(make_plan(g, models, store, True), tmp_path / "out", fake)[0]
    key = next(iter(store.protected))
    store.protected.clear()  # stemgraph restarted
    store.enforce()
    assert store.get(key) is None and store.evicted(key)["job"] == "job1"

    plan = make_plan(g, models, store, True)
    assert [(job.credits, job.resumed) for job in plan.paid] == [(0, True)]
    ok, _, lines = run(plan, tmp_path / "out", fake)
    assert ok, lines
    assert fake.created == 1 and store.get(key) and store.evicted(key) is None


def test_an_evicted_separation_mvsep_no_longer_has_is_paid_for_again_once_confirmed(tmp_path, models, fake):
    store = SeparationStore(str(tmp_path / "store"), lambda path, size: shutil.rmtree(path) or True, limit=1)
    g, _, separate = song_graph(tmp_path, models)
    os.makedirs(tmp_path / "out")
    assert run(make_plan(g, models, store, True), tmp_path / "out", fake)[0]
    key = next(iter(store.protected))
    store.protected.clear()
    store.enforce()
    fake.jobs.clear()  # MVSEP has deleted it

    ok, _, lines = run(make_plan(g, models, store, True), tmp_path / "out", fake)
    assert not ok
    date = store.evicted(key)["date"][:10]
    assert (ERROR, progress_text.SEPARATION_EVICTED_GONE.format(source="Song", date=date)) in lines
    plan = make_plan(g, models, store, True)  # the next build pays, and says where the old result went
    assert [job.credits > 0 for job in plan.paid] == [True] and plan.paid[0].evicted
    assert run(plan, tmp_path / "out", fake)[0] and store.get(key)
