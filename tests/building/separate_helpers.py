"""Helpers the tests of builds with Separate nodes share: a stand-in for MVSEP, graphs and running a build."""

import os
import threading
import time

import numpy as np
import soundfile

from building import recipes
from building.run import run as run_build
from document.graph import Graph
from dsp import audio
from separation.mvsep import models as mvsep_models
from separation.mvsep import mvsep, web
from separation.store.records import Separation, now
from separation.store.store import SeparationStore
from strings import mvsep_text

TOKEN = "test-token"


STEMS = {"vocals": 0.25, "other": 0.75}  # the stand-in's stems: the audio scaled by these, so they add up to it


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
                raise web.MaybeCharged(mvsep_text.MVSEP_MAYBE_CHARGED)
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
    values = mvsep_models.values(model, chosen or {})
    g.set_value(node.id, "model", model.id)
    g.set_value(node.id, "model_name", model.name)
    for name, value in values.items():
        g.set_value(node.id, name, value)
    g.set_outputs(node.id, mvsep_models.resolve_outputs(model, values))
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


def run(plan, folder, fake, cancelled=lambda: False, started=None, shown=None):
    """Run a build. `shown`, if given, collects the step labels and activities shown, in order."""
    labels, lines = [], []

    def step_started(index, label):
        labels.append(label)
        if shown is not None:
            shown.append(label)
        if started:
            started(label)

    ok = run_build(plan, str(folder), step_started, lambda kind, text: lines.append((kind, text)), cancelled,
                   TOKEN, fake, activity=shown.append if shown is not None else lambda text: None)
    return ok, labels, lines


def save_separation(cache: SeparationStore, g: Graph, node_id: int, model: str = "40") -> Separation:
    """Put a separation of the node's audio in the per-user store, as an earlier build would have."""
    key = recipes.separation_key(g, node_id)
    source = g.nodes[next(c.src for c in g.connections if c.dst == node_id)]
    data, rate = soundfile.read(source.values["file"], dtype="float32")
    folder = cache.begin(key)
    for output, scale in STEMS.items():
        soundfile.write(os.path.join(folder, f"{output}.wav"), data * scale, rate, subtype="FLOAT")
    separation = Separation(key, model, "Old model", {}, "oldjob", now(), {"vocals": "Vocals", "other": "Other"})
    return cache.finish_download(folder, separation)[0]
