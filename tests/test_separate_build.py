"""Building with Separate (MVSEP) nodes: planning, cache keys, step order, and the background separations, against
a stand-in for MVSEP."""

import itertools
import os
import shutil
import threading
import time

import numpy as np
import pytest
import soundfile

import audio
import build
import drift
import fast_drift
import formats
import mvsep
import strings
from build import BuildProblems, make_plan
from graph import Graph
from separations import Separation, SeparationStore, now


@pytest.fixture(autouse=True)
def float_output(monkeypatch):
    """Builds write 32-bit float WAV unless a test chooses otherwise, so the build's audio reads back exactly."""
    monkeypatch.setattr(formats, "DEFAULT", formats.Export(formats.WAV, {"wav_depth": formats.DEPTH_FLOAT}))

TOKEN = "test-token"
STEMS = {"vocals": 0.25, "other": 0.75}  # the stand-in's stems: the audio scaled by these, so they add up to it


# --- A stand-in for MVSEP ---

class FakeMvsep:
    """Separates by scaling: each stem is the uploaded audio times STEMS[key]. Records what happens and how much of
    it happens at once."""

    def __init__(self, polls: int = 2, upload_time: float = 0.02, download_time: float = 0.01) -> None:
        self.polls = polls                # status checks a job spends processing before it's done
        self.upload_time = upload_time
        self.download_time = download_time
        self.lock = threading.Lock()
        self.jobs: dict[str, dict] = {}
        self.created = 0
        self.uploading = self.max_uploading = 0
        self.downloading = self.max_downloading = 0
        self.max_processing = 0
        self.fail = False                 # jobs fail instead of finishing
        self.lose_reply = False           # create starts the job, then loses the reply
        self.charge: int | None = None    # what history says a job cost
        self.subtype = "FLOAT"
        self.on_upload = None             # called as an upload starts
        self.stems = dict(STEMS)          # what each job returns
        self.job_polls: list[int] = []    # status checks each job takes, in the order they're created, if not polls

    def processing(self) -> int:
        return sum(1 for job in self.jobs.values() if not job["done"])

    def latest_job_id(self, token, cancelled=None) -> int:
        return len(self.jobs)

    def create(self, token, wav, model, options, cancelled=None, progress=None) -> str:
        assert token == TOKEN
        with self.lock:
            self.uploading += 1
            self.max_uploading = max(self.max_uploading, self.uploading)
        try:
            if self.on_upload:
                self.on_upload()
            for part in range(4):
                if cancelled and cancelled():
                    raise audio.Cancelled
                time.sleep(self.upload_time / 4)
                if progress:
                    progress(part + 1, 4)
            data, rate = soundfile.read(wav, dtype="float32", always_2d=True)
            with self.lock:
                self.created += 1
                job = f"job{len(self.jobs) + 1}"
                polls = self.job_polls.pop(0) if self.job_polls else self.polls
                self.jobs[job] = {"id": len(self.jobs) + 1, "model": model, "options": dict(options), "data": data,
                                  "rate": rate, "polls": polls, "first": polls, "done": False,
                                  "subtype": info_subtype(wav)}
                self.max_processing = max(self.max_processing, self.processing())
            if self.lose_reply:
                raise mvsep.MaybeCharged(strings.MVSEP_MAYBE_CHARGED)
            return job
        finally:
            with self.lock:
                self.uploading -= 1

    def recover(self, token, model, after):
        found = [job for job, details in self.jobs.items() if details["id"] > after and details["model"] == model]
        return found[-1] if found else None

    def status(self, job, cancelled=None) -> mvsep.Status:
        details = self.jobs.get(job)
        if details is None:
            return mvsep.Status(mvsep.NOT_FOUND)
        if self.fail:
            details["done"] = True
            return mvsep.Status(mvsep.FAILED, message="The model crashed")
        if details["polls"] > 0:
            details["polls"] -= 1
            if details["polls"] == details["first"] - 1:
                return mvsep.Status("waiting", queue=2)
            return mvsep.Status("processing")
        details["done"] = True
        files = [{"url": f"https://mvsep.com/results/{job}_{key}.wav", "download": f"audio_{key}.wav"}
                 for key in self.stems]
        files.append({"url": f"https://mvsep.com/results/{job}.mid", "download": "audio_notes.mid"})
        return mvsep.Status(mvsep.DONE, files=files)

    def download(self, url, path, cancelled=None) -> None:
        job, key = url.rsplit("/", 1)[1].removesuffix(".wav").split("_")
        details = self.jobs[job]
        with self.lock:
            self.downloading += 1
            self.max_downloading = max(self.max_downloading, self.downloading)
        try:
            time.sleep(self.download_time)
            if cancelled and cancelled():
                raise audio.Cancelled
            soundfile.write(path, details["data"] * self.stems[key], details["rate"], subtype=self.subtype)
        finally:
            with self.lock:
                self.downloading -= 1

    def charged_credits(self, token, job, cancelled=None):
        return self.charge


def info_subtype(path) -> str:
    return soundfile.info(path).subtype


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setattr(mvsep, "POLL_INTERVAL", 0.01)
    return FakeMvsep()


@pytest.fixture
def cache(tmp_path):
    return SeparationStore(str(tmp_path / "store"))


# --- Graphs ---

def tone(path, frames=4410, rate=44100, seed=1) -> str:
    data = np.random.default_rng(seed).uniform(-0.5, 0.5, (frames, 2)).astype(np.float32)
    soundfile.write(path, data, rate, subtype="FLOAT")
    return str(path)


def add_input(g: Graph, file: str, name: str = "") -> int:
    node = g.add_node("input", 0, 0)
    g.set_value(node.id, "file", file)
    if name:
        g.set_value(node.id, "name", name)
    return node.id


def add_separate(g: Graph, models, source: int | None, model_id: str = "40", chosen: dict | None = None) -> int:
    node = g.add_node("mvsep", 200, 0)
    model = models.model(model_id)
    values = mvsep.values(model, chosen or {})
    g.set_value(node.id, "model", model.id)
    g.set_value(node.id, "model_name", model.name)
    for name, value in values.items():
        g.set_value(node.id, name, value)
    g.set_outputs(node.id, mvsep.resolve_outputs(model, values))
    if source is not None:
        g.connect(source, 0, node.id, 0)
    return node.id


def add_output(g: Graph, name: str, source: int, output: int = 0, y: int = 0) -> int:
    node = g.add_node("output", 500, y)
    g.set_value(node.id, "name", name)
    g.connect(source, output, node.id, 0)
    return node.id


def song_graph(tmp_path, models, frames=4410):
    """Song → Separate (vocals, other) → two Outputs."""
    g = Graph()
    song = add_input(g, tone(tmp_path / "song.wav", frames), "Song")
    separate = add_separate(g, models, song)
    add_output(g, "Vocals", separate, 0, y=0)
    add_output(g, "Other", separate, 1, y=100)
    return g, song, separate


def plan_problems(g, models=None, cache=None, has_key=True) -> list[str]:
    with pytest.raises(BuildProblems) as raised:
        make_plan(g, models, cache, has_key)
    return raised.value.problems


def run(plan, folder, fake, cancelled=lambda: False, started=None, shown=None):
    """Run a build. `shown`, if given, collects the step labels and activities shown, in order."""
    labels, lines = [], []

    def step_started(index, label):
        labels.append(label)
        if shown is not None:
            shown.append(label)
        if started:
            started(label)

    ok = build.run(plan, str(folder), step_started, lambda kind, text: lines.append((kind, text)), cancelled,
                   TOKEN, fake, activity=shown.append if shown is not None else lambda text: None)
    return ok, labels, lines


def texts(lines) -> list[str]:
    return [text for _, text in lines]


# --- Planning ---

def test_a_separate_node_without_a_model_is_a_problem(tmp_path, models, cache):
    g = Graph()
    song = add_input(g, tone(tmp_path / "song.wav"))
    node = g.add_node("mvsep", 0, 0)
    g.connect(song, 0, node.id, 0)
    out = g.add_node("output", 0, 0)
    g.set_value(out.id, "name", "Out")
    g.set_outputs(node.id, [("vocals", "Vocals")])
    g.connect(node.id, 0, out.id, 0)
    assert plan_problems(g, models, cache) == [strings.SEPARATE_NO_MODEL.format(node=strings.NODE_MVSEP)]


def test_a_new_separation_needs_an_api_key(tmp_path, models, cache):
    g, _, _ = song_graph(tmp_path, models)
    assert plan_problems(g, models, cache, has_key=False) == [strings.SEPARATE_NO_KEY]


def test_a_removed_model_is_a_problem_unless_its_separation_is_saved(tmp_path, models, cache):
    g, _, separate = song_graph(tmp_path, models)
    g.set_value(separate, "model", "999")
    g.set_value(separate, "model_name", "Gone Model")
    expected = strings.SEPARATE_MODEL_REMOVED.format(model="Gone Model", source="Song.wav".removesuffix(".wav"))
    assert plan_problems(g, models, cache) == [expected.replace('"Song"', '"Song"')]

    save_separation(cache, g, separate, model="999")
    plan = make_plan(g, models, cache, has_key=False)  # nothing to pay for, so no key needed
    assert plan.paid == []
    assert [step.kind for step in plan.steps] == [build.COLLECT] + [""] * 5  # prepare 2, check levels, write 2


def test_an_unknown_list_of_models_is_a_problem_unless_the_separation_is_saved(tmp_path, models, cache):
    g, _, separate = song_graph(tmp_path, models)
    expected = strings.SEPARATE_NO_CATALOG.format(source="Song", model=models.model("40").name)
    assert plan_problems(g, None, cache) == [expected]
    save_separation(cache, g, separate)
    make_plan(g, None, cache)


def test_options_and_outputs_the_model_no_longer_has_are_problems(tmp_path, models, cache):
    g, _, separate = song_graph(tmp_path, models)
    g.set_value(separate, "add_opt2", "77")
    model = models.model("40")
    option = next(f for f in model.fields if f.name == "add_opt2").label.rstrip(":")
    assert plan_problems(g, models, cache) == [strings.SEPARATE_OPTION_REMOVED.format(option=option,
                                                                                         model=model.name)]
    g.set_value(separate, "add_opt2", "2")
    g.set_outputs(separate, [("vocals", "Vocals"), ("drums", "Drums")])  # the wire to "other" goes
    other_output = next(n.id for n in g.nodes.values() if n.values.get("name") == "Other")
    g.connect(separate, 1, other_output, 0)
    assert plan_problems(g, models, cache) == [strings.SEPARATE_OUTPUT_GONE.format(model=model.name,
                                                                                      output="Drums")]


def test_audio_past_mvseps_limits_is_a_problem(tmp_path, models, cache, monkeypatch):
    g, _, _ = song_graph(tmp_path, models)
    monkeypatch.setattr(build, "MAX_MEGABYTES", 0)
    assert plan_problems(g, models, cache) == [strings.SEPARATE_TOO_BIG.format(source="Song", size=0)]
    monkeypatch.setattr(build, "MAX_MINUTES", 0)
    assert plan_problems(g, models, cache) == [strings.SEPARATE_TOO_LONG.format(source="Song", minutes=0)]


def test_the_plan_lists_what_each_separation_costs_at_most(tmp_path, models, cache):
    g, _, separate = song_graph(tmp_path, models, frames=44100 * 121)  # 2 whole minutes
    plan = make_plan(g, models, cache, has_key=True)
    assert plan.paid == [build.PaidJob("Song", models.model("40").name, 121.0, 2)]
    assert plan.credits == 2


def aligned_graph(tmp_path, models, alignment: str = "", mode: str = "", frames=4410, stem_frames=4410):
    """Song and Stem → Align (Stem to Song) → Separate → Output."""
    g = Graph()
    song = add_input(g, tone(tmp_path / "song.wav", frames), "Song")
    stem = add_input(g, tone(tmp_path / "stem.wav", stem_frames, seed=2), "Stem")
    align = g.add_node("align", 300, 0).id
    g.set_value(align, "alignment", alignment)
    g.set_value(align, "drift", mode)
    g.connect(song, 0, align, 0)
    g.connect(stem, 0, align, 1)
    separate = add_separate(g, models, None)
    g.connect(align, 0, separate, 0)
    add_output(g, "Vocals", separate, 0)
    return g


@pytest.mark.parametrize("alignment, mode, longest", [
    ("correlation", "", audio.longest_aligned),
    ("drift", "", fast_drift.longest_aligned),
    ("drift", "exhaustive", drift.longest_aligned),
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
    monkeypatch.setattr(build, "MAX_MINUTES", 1)  # the longest it can be is past it, but it may not be
    [job] = make_plan(g, models, cache, has_key=True).paid
    assert job.seconds == 60.0 and job.credits == 1


def test_a_separation_of_audio_aligned_past_the_references_end_costs_what_was_confirmed(tmp_path, models, cache,
                                                                                       fake):
    # The stem starts with the song's last 5 seconds, so aligned it ends 2:05 in, past either file's 1:05.
    g = aligned_graph(tmp_path, models, "correlation")
    song = np.random.default_rng(1).uniform(-0.5, 0.5, (44100 * 65, 2)).astype(np.float32)
    rest = np.random.default_rng(2).uniform(-0.5, 0.5, (44100 * 60, 2)).astype(np.float32)
    soundfile.write(tmp_path / "song.wav", song, 44100, subtype="FLOAT")
    soundfile.write(tmp_path / "stem.wav", np.concatenate((song[-44100 * 5:], rest)), 44100, subtype="FLOAT")
    align = next(n.id for n in g.nodes.values() if n.type_key == "align")
    g.set_value(align, "precision", "whole_sample")
    plan = make_plan(g, models, cache, has_key=True)
    assert plan.credits == 2  # 2:10 at most
    os.makedirs(tmp_path / "out")
    ok, _, lines = run(plan, tmp_path / "out", fake)
    assert ok, lines
    [job] = fake.jobs.values()
    assert len(job["data"]) == 44100 * 125


def test_nodes_separating_the_same_audio_the_same_way_share_one_separation(tmp_path, models, cache):
    g, song, first = song_graph(tmp_path, models)
    second = add_separate(g, models, song)
    add_output(g, "Vocals again", second, 0, y=200)
    plan = make_plan(g, models, cache, True)
    assert len(plan.paid) == 1
    assert plan.separations[first] == plan.separations[second]
    assert [step.kind for step in plan.steps].count(build.SUBMIT) == 1


# --- Keys ---

def test_keys_follow_what_decides_the_result_and_nothing_else(tmp_path, models):
    g, song, separate = song_graph(tmp_path, models)
    key = build.separation_key(g, separate)
    assert key and len(key) == 64

    g.set_value(song, "name", "Renamed")
    g.move_node(separate, 999, 999) if hasattr(g, "move_node") else None
    tone(tmp_path / "copy.wav")  # the same audio in another file
    g.set_value(song, "file", str(tmp_path / "copy.wav"))
    assert build.separation_key(g, separate) == key

    g.set_value(separate, "add_opt3", "1")
    assert build.separation_key(g, separate) != key
    g.set_value(separate, "add_opt3", "0")
    g.set_setting("rate", "48000")
    assert build.separation_key(g, separate) != key
    g.set_setting("rate", "")
    edited = tmp_path / "copy.wav"
    modified = os.stat(edited).st_mtime_ns
    tone(edited, seed=2)
    # Hashes are remembered by size and modification time, and this file keeps its size: date the edit a second
    # later, so that it doesn't land in the same tick of the file system's clock.
    os.utime(edited, ns=(modified + 1_000_000_000, modified + 1_000_000_000))
    assert build.separation_key(g, separate) != key


def test_keys_cover_the_processing_before_the_separation(tmp_path, models):
    g = Graph()
    song = add_input(g, tone(tmp_path / "song.wav"))
    invert = g.add_node("invert", 100, 0)
    g.connect(song, 0, invert.id, 0)
    separate = add_separate(g, models, invert.id)
    key = build.separation_key(g, separate)
    g.set_value(invert.id, "channels", "left")
    assert build.separation_key(g, separate) != key


# --- Step order ---

def test_separations_start_first_and_local_work_runs_while_mvsep_separates(tmp_path, models, cache):
    g, _, separate = song_graph(tmp_path, models)
    other = add_input(g, tone(tmp_path / "other.wav", seed=3), "Drums")
    invert = g.add_node("invert", 100, 300)
    g.connect(other, 0, invert.id, 0)
    add_output(g, "A Drums inverted", invert.id, y=-100)  # first in build order, before the separation's outputs
    plan = make_plan(g, models, cache, True)
    assert [step.label for step in plan.steps] == [
        strings.STEP_LOAD.format(file="song.wav"),
        strings.STEP_SEND.format(source="Song", model=models.model("40").name),
        strings.STEP_LOAD.format(file="other.wav"),
        strings.STEP_INVERT.format(source="Drums"),
        strings.STEP_PREPARE.format(file="A Drums inverted.wav"),
        strings.STEP_COLLECT.format(source="Song"),
        strings.STEP_PREPARE.format(file="Vocals.wav"),
        strings.STEP_PREPARE.format(file="Other.wav"),
        strings.STEP_LEVELS,
        strings.STEP_WRITE.format(file="A Drums inverted.wav"),
        strings.STEP_WRITE.format(file="Vocals.wav"),
        strings.STEP_WRITE.format(file="Other.wav"),
    ]


def test_a_separation_of_a_separation_waits_for_the_first(tmp_path, models, cache):
    g, _, first = song_graph(tmp_path, models)
    second = add_separate(g, models, None, "20")
    g.connect(first, 0, second, 0)
    add_output(g, "Drums", second, 1, y=300)
    plan = make_plan(g, models, cache, True)
    kinds = [(step.kind, step.label) for step in plan.steps]
    first_collect = kinds.index((build.COLLECT, strings.STEP_COLLECT.format(source="Song")))
    second_send = [i for i, (kind, _) in enumerate(kinds) if kind == build.SUBMIT][1]
    assert first_collect < second_send
    assert [kind for kind, _ in kinds][-1] == ""  # a write
    assert len(plan.paid) == 2


def test_waiting_for_a_separation_doesnt_hold_up_sending_others(tmp_path, models, cache):
    # Song → A → B, a separation of A's result, and Drums → C: C is sent before waiting for A, which B needs.
    g, _, first = song_graph(tmp_path, models)
    second = add_separate(g, models, None, "20")
    g.connect(first, 0, second, 0)
    add_output(g, "B Drums", second, 1, y=300)
    third = add_separate(g, models, add_input(g, tone(tmp_path / "drums.wav", seed=3), "Drums"))
    add_output(g, "Z Drums vocals", third, 0, y=400)  # last in build order
    plan = make_plan(g, models, cache, True)
    labels = [step.label for step in plan.steps]
    sent_third = labels.index(strings.STEP_SEND.format(source="Drums", model=models.model("40").name))
    assert sent_third < labels.index(strings.STEP_COLLECT.format(source="Song"))


# --- Running ---

def test_a_separation_of_whichever_result_comes_first_is_sent_first(tmp_path, models, cache, fake):
    # Song → A → B and Drums → C → D, where MVSEP takes much longer over A than C: D is sent as soon as C's result
    # is in, without waiting for A's.
    fake.job_polls = [40, 1, 1, 1]
    g = Graph()
    a = add_separate(g, models, add_input(g, tone(tmp_path / "song.wav"), "Song"))
    b = add_separate(g, models, None)
    g.connect(a, 0, b, 0)
    add_output(g, "B", b, 0)
    c = add_separate(g, models, add_input(g, tone(tmp_path / "drums.wav", seed=3), "Drums"))
    d = add_separate(g, models, None)
    g.connect(c, 0, d, 0)
    add_output(g, "D", d, 0, y=100)
    plan = make_plan(g, models, cache, True)
    os.makedirs(tmp_path / "out")
    ok, labels, lines = run(plan, tmp_path / "out", fake)
    assert ok, lines
    send_d = strings.STEP_SEND.format(source="Drums Vocals", model=models.model("40").name)
    assert labels.index(send_d) < labels.index(strings.STEP_COLLECT.format(source="Song"))
    assert sorted(os.listdir(tmp_path / "out")) == ["B.wav", "D.wav"]


def test_a_build_sends_waits_for_and_saves_a_separation(tmp_path, models, cache, fake):
    g, _, separate = song_graph(tmp_path, models)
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
        strings.LOG_UPLOADING.format(source="Song", model=model, size="0.0")[:30],
        strings.LOG_UPLOAD_PROGRESS.format(source="Song", percent=25),
        strings.LOG_UPLOAD_PROGRESS.format(source="Song", percent=50),
        strings.LOG_UPLOAD_PROGRESS.format(source="Song", percent=75),
        strings.LOG_UPLOADED.format(source="Song"),
        strings.LOG_QUEUED.format(source="Song", position=2),
        strings.LOG_SEPARATING.format(source="Song"),
        strings.LOG_SEPARATED.format(source="Song"),
        strings.LOG_DOWNLOADING.format(source="Song", output="Vocals", number=1, count=2),
        strings.LOG_DOWNLOADING.format(source="Song", output="Other", number=2, count=2),
        strings.LOG_DOWNLOADED.format(source="Song", stems="Vocals, Other"),
    ]
    found = [next(i for i, text in enumerate(logged) if text.startswith(phase)) for phase in phases]
    assert found == sorted(found)
    # Waiting is shown as the step, but not logged: it would come between the upload's lines.
    waiting = strings.STEP_COLLECT.format(source="Song")
    assert waiting in labels and waiting not in logged

    # It's saved: the next build uses it, and pays nothing.
    key = plan.separations[separate]
    assert cache.get(key).outputs == {"vocals": "Vocals", "other": "Other"}
    assert cache.pending(key) is None
    again = make_plan(g, models, cache, has_key=False)
    assert again.paid == []
    ok, labels, lines = run(again, tmp_path / "out", fake)
    assert ok, lines
    assert strings.STEP_CACHED.format(source="Song") in labels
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


def test_what_a_build_waits_on_follows_the_separation(tmp_path, models, cache, fake, monkeypatch):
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
    # Waiting is shown as the step waited for, with the separation's phase next to the count; then the stems are
    # read and the files written.
    expected = [strings.STEP_COLLECT.format(source="Song"), strings.ACTIVITY_UPLOAD,
                strings.ACTIVITY_QUEUE_POSITION.format(position=2), strings.ACTIVITY_SEPARATING,
                strings.ACTIVITY_DOWNLOAD, strings.ACTIVITY_READING, strings.ACTIVITY_WRITING]
    remaining = iter(shown)
    assert all(text in remaining for text in expected), shown  # in this order
    assert shown[0] == strings.STEP_LOAD.format(file="song.wav") and shown[1] == strings.ACTIVITY_READING
    activities = [text for text in shown if text not in labels]
    assert all(a != b for a, b in itertools.pairwise(activities))  # each change is passed on once


def test_separations_run_side_by_side_with_one_upload_and_one_download_at_a_time(tmp_path, models, cache, fake):
    fake.polls = 6
    fake.upload_time = 0.05
    fake.download_time = 0.05
    g = Graph()
    for number in range(3):
        song = add_input(g, tone(tmp_path / f"song{number}.wav", seed=number), f"Song {number}")
        separate = add_separate(g, models, song)
        add_output(g, f"Vocals {number}", separate, 0, y=number * 100)
        add_output(g, f"Other {number}", separate, 1, y=number * 100 + 50)
    other = add_input(g, tone(tmp_path / "drums.wav", seed=9), "Drums")
    invert = g.add_node("invert", 0, 0)
    g.connect(other, 0, invert.id, 0)
    add_output(g, "Drums inverted", invert.id, y=-100)
    plan = make_plan(g, models, cache, True)
    os.makedirs(tmp_path / "out")
    busy_during_local_work = []

    def started(label):
        if label == strings.STEP_INVERT.format(source="Drums"):
            busy_during_local_work.append(fake.processing() + fake.uploading)

    ok, _, lines = run(plan, tmp_path / "out", fake, started=started)
    assert ok, lines
    assert fake.created == 3
    assert fake.max_uploading == 1
    assert fake.max_downloading == 1
    assert fake.max_processing >= 2
    assert busy_during_local_work and busy_during_local_work[0] > 0


def test_a_failed_separation_fails_the_build(tmp_path, models, cache, fake):
    fake.fail = True
    g, _, separate = song_graph(tmp_path, models)
    plan = make_plan(g, models, cache, True)
    os.makedirs(tmp_path / "out")
    ok, _, lines = run(plan, tmp_path / "out", fake)
    assert not ok
    assert lines[-1] == (build.ERROR, strings.SEPARATION_FAILED.format(source="Song", reason="The model crashed"))
    assert os.listdir(tmp_path / "out") == []
    assert cache.pending(plan.separations[separate]) is None  # it may be tried again


def test_cancelling_an_upload_sends_nothing(tmp_path, models, cache, fake):
    cancel = threading.Event()
    fake.on_upload = cancel.set
    g, _, separate = song_graph(tmp_path, models)
    plan = make_plan(g, models, cache, True)
    os.makedirs(tmp_path / "out")
    ok, _, lines = run(plan, tmp_path / "out", fake, cancel.is_set)
    assert not ok
    assert (build.INFO, strings.LOG_CANCELLED) in lines
    assert fake.created == 0
    assert cache.pending(plan.separations[separate]) is None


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
    assert (build.INFO, strings.LOG_SEPARATION_LEFT_RUNNING.format(source="Song")) in lines
    key = plan.separations[separate]
    assert cache.pending(key) == "job1"

    fake.jobs["job1"]["polls"] = 0
    again = make_plan(g, models, cache, has_key=False)  # nothing new to pay for
    assert again.paid == [build.PaidJob("Song", models.model("40").name, 0.1, 0, resumed=True)]
    ok, labels, lines = run(again, tmp_path / "out", fake)
    assert ok, lines
    assert strings.STEP_RESUME.format(source="Song") in labels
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
    assert lines[-1] == (build.ERROR, strings.SEPARATE_LONGER_THAN_CONFIRMED.format(source="Song", credits=2,
                                                                                     confirmed=1))
    assert fake.created == 0


def test_audio_found_longer_than_estimated_is_estimated_at_that_length_next_time(tmp_path, models, cache,
                                                                                 monkeypatch):
    g, _, separate = song_graph(tmp_path, models)
    monkeypatch.setitem(build._measured, build.separation_key(g, separate), 44100 * 121)
    assert make_plan(g, models, cache, True).credits == 2


def test_what_mvsep_charged_is_logged(tmp_path, models, cache, fake):
    fake.charge = 3
    fake.subtype = "PCM_16"
    g, _, _ = song_graph(tmp_path, models)
    plan = make_plan(g, models, cache, True)
    os.makedirs(tmp_path / "out")
    ok, _, lines = run(plan, tmp_path / "out", fake)
    assert ok, lines
    assert (build.INFO, strings.LOG_CHARGED.format(source="Song", credits=3)) in lines
    assert (build.WARNING, strings.LOG_NOT_FLOAT.format(source="Song", stem="Vocals", subtype="PCM_16")) in lines


# --- Outputs MVSEP doesn't describe ---

def test_outputs_mvsep_returns_but_the_node_doesnt_list_are_kept_and_logged(tmp_path, models, cache, fake):
    fake.stems = {"vocals": 0.25, "other": 0.5, "vocals-max-fft": 0.25}
    g, _, separate = song_graph(tmp_path, models)
    plan = make_plan(g, models, cache, True)
    os.makedirs(tmp_path / "out")
    ok, _, lines = run(plan, tmp_path / "out", fake)
    assert ok, lines
    assert (build.INFO, strings.LOG_MORE_OUTPUTS.format(source="Song", stems="Vocals max fft")) in lines
    separation = cache.get(plan.separations[separate])
    assert separation.outputs == {"vocals": "Vocals", "other": "Other", "vocals-max-fft": "Vocals max fft"}


def test_after_a_build_a_node_has_the_outputs_mvsep_really_returned(qapp, tmp_path, models, fake):
    import catalog
    from window import MainWindow

    fake.stems = {"vocals": 0.25, "vocals-max-fft": 0.75}  # no "other", which the node lists, and one it doesn't
    catalog.catalog().returned_path = str(tmp_path / "outputs.json")
    w = MainWindow()
    try:
        g = Graph()
        separate = add_separate(g, models, add_input(g, tone(tmp_path / "song.wav"), "Song"))
        add_output(g, "Vocals", separate, 0)
        w.view.set_graph(g, w.view.view_state())
        graph = w.view.scene().graph
        plan = make_plan(graph, models, w.store, True)
        os.makedirs(tmp_path / "out")
        ok, _, lines = run(plan, tmp_path / "out", fake)
        assert ok, lines
        w._use_separations(plan)

        node = graph.nodes[separate]
        assert node.outputs == (("vocals", "Vocals"), ("vocals-max-fft", "Vocals max fft"))
        assert any(c.src == separate and c.src_output == 0 for c in graph.connections)  # the Vocals wire stays
        # The same model and options list them at once from now on, here and after a restart.
        model = models.model("40")
        chosen = {name: node.values.get(name, "") for name in build.SEPARATE_OPTIONS}
        assert models.outputs(model, chosen) == list(node.outputs)
        assert make_plan(graph, models, w.store, True).paid == []  # and it builds from the saved result
        restarted = catalog.Catalog()
        restarted.load_saved(str(tmp_path / "no catalog.json"), str(tmp_path / "outputs.json"))
        assert restarted.returned == models.returned
        w.view.scene().undo()
        assert graph.nodes[separate].outputs == tuple(mvsep.resolve_outputs(model, chosen))  # one undo step
    finally:
        w._saved = None
        w.is_modified = lambda: False
        w.close()


# --- Helpers that need the graph ---

def save_separation(cache: SeparationStore, g: Graph, node_id: int, model: str = "40") -> Separation:
    """Put a separation of the node's audio in the per-user store, as an earlier build would have."""
    key = build.separation_key(g, node_id)
    source = g.nodes[next(c.src for c in g.connections if c.dst == node_id)]
    data, rate = soundfile.read(source.values["file"], dtype="float32")
    folder = cache.begin(key)
    for output, scale in STEMS.items():
        soundfile.write(os.path.join(folder, f"{output}.wav"), data * scale, rate, subtype="FLOAT")
    separation = Separation(key, model, "Old model", {}, "oldjob", now(), {"vocals": "Vocals", "other": "Other"})
    return cache.finish_download(folder, separation)[0]


def test_a_later_build_from_the_saved_separation_gets_exactly_the_same_audio(tmp_path, models, cache, fake):
    """Even after MVSEP stops offering the model: what was paid for stays usable. A build reads the stored stems
    whether it just downloaded them or they were saved long ago, so the two builds write the same files."""
    import json
    from pathlib import Path

    import catalog

    g, _, separate = song_graph(tmp_path, models)
    first = tmp_path / "first"
    os.makedirs(first)
    ok, _, lines = run(make_plan(g, models, cache, True), first, fake)
    assert ok, lines

    # MVSEP no longer offers the model, and stemgraph has restarted.
    data = json.loads((Path(__file__).parent / "fixtures" / "mvsep_algorithms.json").read_text(encoding="utf-8"))
    without = catalog.Catalog()
    without.set_data([entry for entry in data if str(entry.get("render_id")) != "40"])
    assert without.model("40") is None and without.models
    again = make_plan(g, without, SeparationStore(cache.folder), has_key=False)  # no key needed: nothing to pay
    assert again.paid == []
    second = tmp_path / "second"
    os.makedirs(second)
    ok, labels, lines = run(again, second, fake)
    assert ok, lines
    assert strings.STEP_CACHED.format(source="Song") in labels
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
    assert any(kind == build.INFO and text.startswith("Moved the saved MVSEP result") for kind, text in lines)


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
    assert (build.ERROR, strings.SEPARATION_EVICTED_GONE.format(source="Song", date=date)) in lines
    plan = make_plan(g, models, store, True)  # the next build pays, and says where the old result went
    assert [job.credits > 0 for job in plan.paid] == [True] and plan.paid[0].evicted
    assert run(plan, tmp_path / "out", fake)[0] and store.get(key)


# --- Outputs left out of the build ---

def test_a_separation_only_a_skipped_output_needs_is_not_planned_or_paid_for(tmp_path, models, cache):
    g, song, _ = song_graph(tmp_path, models)
    add_output(g, "Song", song, y=200)
    for node in g.nodes.values():
        if node.values.get("name") in ("Vocals", "Other"):
            g.set_value(node.id, "build", "off")
    plan = make_plan(g, models, cache, has_key=False)  # nothing to pay for, so no key needed
    assert plan.paid == [] and plan.separations == {} and plan.files == ["Song.wav"]
    assert not any(step.kind for step in plan.steps)


def test_a_separation_feeding_only_an_unused_row_of_an_align_is_not_planned(tmp_path, models, cache):
    g = Graph()
    song = add_input(g, tone(tmp_path / "song.wav"), "Song")
    stem = add_input(g, tone(tmp_path / "stem.wav", seed=2), "Stem")
    separate = add_separate(g, models, song)
    unfinished = g.add_node("mvsep", 200, 200).id  # no model: a problem only if it's needed
    g.connect(song, 0, unfinished, 0)
    g.set_outputs(unfinished, [("vocals", "Vocals")])
    align = g.add_node("align", 300, 0).id
    g.connect(song, 0, align, 0)
    g.connect(stem, 0, align, 1)
    g.add_source(separate, 0, align)
    g.add_source(unfinished, 0, align)
    add_output(g, "Stem aligned", align, 0)
    plan = make_plan(g, models, cache, has_key=False)
    assert plan.paid == [] and plan.separations == {}

    add_output(g, "Vocals aligned", align, 1, y=100)  # the separation's row, but not the unfinished node's
    assert [job.source for job in make_plan(g, models, cache, has_key=True).paid] == ["Song"]
