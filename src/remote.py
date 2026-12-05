"""Running MVSEP separations in the background of a build. No Qt.

A SeparationRunner lives for one build. The build's own thread keeps doing local work while the runner's threads
talk to MVSEP:

- the upload thread sends one file at a time;
- the poller checks on every job MVSEP is working on, all at once (MVSEP runs a premium account's jobs side by
  side);
- the download thread fetches one finished job's files at a time.

Every phase is logged as it starts and ends. A job, once MVSEP has started it (and so charged for it), is recorded
in the store (see separations.py) until its files are downloaded, so that a build cancelled or failed meanwhile, or
a crash, leaves it to be picked up by the next build at no further cost. Downloaded stems go into the store, which
then moves what it must to the Recycle Bin to stay within its size limit.
"""

import os
import queue
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import soundfile

import mvsep
import strings
from audio import Cancelled
from separations import GB, OUTPUT_KEY, NotAudio, Separation, SeparationStore, now

INFO = "info"
WARNING = "warning"


@dataclass
class Job:
    """One separation to get from MVSEP."""

    key: str                       # see build.separation_key
    source: str                    # what is separated, as the log names it: "Song"
    model: str                     # MVSEP's render_id
    model_name: str
    options: dict[str, str]        # as sent
    labels: dict[str, str]         # the node's output key -> label, for naming what comes back
    wav: str | None = None         # the file to send, for a new job
    hash: str | None = None        # MVSEP's job hash, once it has one
    evicted: str | None = None     # when, if this is the job of a separation moved to the Recycle Bin, it was moved
    done: threading.Event = field(default_factory=threading.Event)
    error: Exception | None = None
    separation: Separation | None = None
    phase: str = ""                # where it is: "upload", "queued", "separating", "download" or ""
    position: int | None = None    # its place in MVSEP's queue, while queued, if MVSEP says


PHASES = ("upload", "queued", "separating", "download")  # in order


def _activity(job: Job) -> str:
    """What waiting for a job waits on, as shown next to the step count."""
    if job.phase == "queued":
        if job.position is not None:
            return strings.ACTIVITY_QUEUE_POSITION.format(position=job.position)
        return strings.ACTIVITY_QUEUED
    return {"upload": strings.ACTIVITY_UPLOAD, "separating": strings.ACTIVITY_SEPARATING,
            "download": strings.ACTIVITY_DOWNLOAD}.get(job.phase, strings.ACTIVITY_PROCESSING)


class SeparationRunner:
    def __init__(self, token: str, store: SeparationStore, log: Callable[[str, str], None],
                 cancelled: Callable[[], bool], client=mvsep,
                 poll_interval: float | None = None) -> None:
        self.token = token
        self.store = store
        self.log = log
        self._cancelled = cancelled
        self.client = client
        self.poll_interval = mvsep.POLL_INTERVAL if poll_interval is None else poll_interval
        self.jobs: dict[str, Job] = {}
        self.failure: Exception | None = None
        self._stopping = threading.Event()
        self._uploads: queue.Queue = queue.Queue()
        self._downloads: queue.Queue = queue.Queue()
        self._polled: list[Job] = []
        self._lock = threading.Lock()
        self._threads = [threading.Thread(target=target, daemon=True)
                         for target in (self._upload_loop, self._poll_loop, self._download_loop)]
        for thread in self._threads:
            thread.start()

    # --- Called by the build ---

    def cancelled(self) -> bool:
        return self._stopping.is_set() or self._cancelled()

    def upload(self, job: Job) -> None:
        """Send a new job (its `wav` written) once the uploads before it have gone."""
        self.jobs[job.key] = job
        job.phase = "upload"
        self._uploads.put(job)

    def resume(self, job: Job) -> None:
        """Pick up a job an earlier build started (its `hash` set)."""
        self.jobs[job.key] = job
        self._poll(job)

    def wait(self, key: str, tick: Callable[[], None] | None = None) -> Separation:
        """Block until a job's files are downloaded, and return its separation. Raises Cancelled if the build is
        cancelled, or the job's error, or any other job's: one failure fails the build at once. `tick()`, if
        given, is called while it waits."""
        job = self.jobs[key]
        while not job.done.wait(0.1):
            self.check()
            if tick:
                tick()
        if job.error:
            raise job.error
        return job.separation

    def wait_any(self, keys: list[str], tick: Callable[[], None] | None = None) -> str:
        """Block until any of these jobs is done (or has failed), and return its key: the first listed, if several
        are. Raises Cancelled if the build is cancelled, or any job's error. `tick()`, if given, is called while
        it waits."""
        while True:
            for key in keys:
                if self.jobs[key].done.is_set():
                    return key
            self.check()
            if tick:
                tick()
            time.sleep(0.05)

    def activity(self, keys: list[str]) -> str:
        """What waiting for any of these jobs waits on: the phase of whichever is furthest along."""
        jobs = [job for job in (self.jobs[key] for key in keys) if not job.done.is_set()]
        furthest = max(jobs, key=lambda job: PHASES.index(job.phase) if job.phase in PHASES else -1, default=None)
        return _activity(furthest) if furthest else strings.ACTIVITY_PROCESSING

    def check(self) -> None:
        """Raise the first failure of any job, or Cancelled once the build is cancelled."""
        if self.failure:
            raise self.failure
        if self._cancelled():
            raise Cancelled

    def stop(self) -> None:
        """End the runner's threads, aborting uploads and downloads under way. Jobs MVSEP has started keep their
        records, and the next build picks them up."""
        self._stopping.set()
        for thread in self._threads:
            thread.join(timeout=30)
        for job in self.jobs.values():
            if job.hash and not job.done.is_set():
                self.log(INFO, strings.LOG_SEPARATION_LEFT_RUNNING.format(source=job.source))
            if job.wav:
                _remove(job.wav)

    # --- Threads ---

    def _fail(self, job: Job, error: Exception) -> None:
        if isinstance(error, Cancelled):
            return
        if job.evicted:
            self.store.forget_job(job.key)  # the next build pays for it again, once the user confirms
        job.error = error
        job.phase = ""
        with self._lock:
            if self.failure is None:
                self.failure = error
        job.done.set()

    def _upload_loop(self) -> None:
        while not self.cancelled():
            try:
                job = self._uploads.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                self._upload(job)
            except Cancelled:
                return
            except Exception as error:  # reported on the build's thread, by `check`
                self._fail(job, _build_error(job, error))
            finally:
                if job.wav:
                    _remove(job.wav)
                    job.wav = None

    def _upload(self, job: Job) -> None:
        size = os.path.getsize(job.wav)
        self.log(INFO, strings.LOG_UPLOADING.format(source=job.source, model=job.model_name,
                                                    size=_megabytes(size)))
        try:
            newest = self.client.latest_job_id(self.token, self.cancelled)
        except mvsep.MvsepError:
            newest = None  # then a lost reply can't be recovered, but the upload can still go ahead
        try:
            job.hash = self.client.create(self.token, job.wav, job.model, job.options, self.cancelled,
                                          self._upload_progress(job))
        except mvsep.MaybeCharged:
            found = self.client.recover(self.token, job.model, newest) if newest is not None else None
            if not found:
                raise
            job.hash = found
        self.store.set_pending(job.key, job.hash)
        self.log(INFO, strings.LOG_UPLOADED.format(source=job.source))
        self._poll(job)

    def _upload_progress(self, job: Job):
        """Logs how much of a job's audio has been sent, at each quarter: "Uploaded 25% of Song…"."""
        logged = [0]

        def progress(sent: int, total: int) -> None:
            quarter = 4 * sent // total if total else 0
            if 0 < quarter < 4 and quarter > logged[0]:  # all of it is logged as uploaded, once MVSEP has it
                logged[0] = quarter
                self.log(INFO, strings.LOG_UPLOAD_PROGRESS.format(source=job.source, percent=25 * quarter))
        return progress

    def _poll(self, job: Job) -> None:
        job.phase = "queued"
        with self._lock:
            self._polled.append(job)

    def _poll_loop(self) -> None:
        positions: dict[str, int | None] = {}
        last = 0.0
        while not self.cancelled():
            if time.monotonic() - last < self.poll_interval:
                time.sleep(0.05)
                continue
            last = time.monotonic()
            with self._lock:
                jobs = list(self._polled)
            for job in jobs:
                if self.cancelled():
                    return
                try:
                    found = self.client.status(job.hash, self.cancelled)
                except Cancelled:
                    return
                except Exception as error:
                    self._unpoll(job)
                    self._fail(job, _build_error(job, error))
                    continue
                self._follow(job, found, positions)

    def _unpoll(self, job: Job) -> None:
        with self._lock:
            if job in self._polled:
                self._polled.remove(job)

    def _follow(self, job: Job, found: mvsep.Status, positions: dict) -> None:
        """Log and act on what a poll found."""
        if found.state in mvsep.WAITING:
            job.position = found.queue
            if found.queue is not None and positions.get(job.key) != found.queue:
                positions[job.key] = found.queue
                self.log(INFO, strings.LOG_QUEUED.format(source=job.source, position=found.queue))
        elif found.state in mvsep.WORKING:
            if job.phase != "separating":
                job.phase = "separating"
                self.log(INFO, strings.LOG_SEPARATING.format(source=job.source))
        elif found.state == mvsep.DONE:
            self._unpoll(job)
            self.log(INFO, strings.LOG_SEPARATED.format(source=job.source))
            job.phase = "download"
            self._downloads.put((job, found.files))
        else:
            self._unpoll(job)
            if found.state == mvsep.FAILED:
                self.store.clear_pending(job.key)  # MVSEP won't finish it: the next build may try again
                reason = found.message or strings.MVSEP_NO_REASON
                self._fail(job, BuildFailure(strings.SEPARATION_FAILED.format(source=job.source, reason=reason)))
            elif job.evicted:  # not found: gone
                self._fail(job, BuildFailure(strings.SEPARATION_EVICTED_GONE.format(source=job.source,
                                                                                    date=job.evicted[:10])))
            else:  # not found: gone, or never was
                self.store.clear_pending(job.key)
                self._fail(job, BuildFailure(strings.SEPARATION_GONE.format(source=job.source)))

    def _download_loop(self) -> None:
        while not self.cancelled():
            try:
                job, files = self._downloads.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                self._download(job, files)
            except Cancelled:
                return
            except Exception as error:
                self._fail(job, _build_error(job, error))

    def _download(self, job: Job, files: list[dict]) -> None:
        wanted = [(mvsep.output_key(f), f) for f in files]
        wanted = [(key, f) for key, f in wanted if key and OUTPUT_KEY.fullmatch(key)]
        if not wanted:
            self.store.clear_pending(job.key)
            raise BuildFailure(strings.SEPARATION_NO_AUDIO.format(source=job.source))
        folder = self.store.begin(job.key)
        try:
            outputs = {}
            for number, (key, file) in enumerate(wanted, start=1):
                label = job.labels.get(key) or mvsep.output_label(file, key)
                self.log(INFO, strings.LOG_DOWNLOADING.format(source=job.source, output=label, number=number,
                                                              count=len(wanted)))
                path = os.path.join(folder, f"{key}.wav")
                self.client.download(str(file.get("url") or ""), path, self.cancelled)
                outputs[key] = label
                self._check_format(job, path, outputs[key])
            separation = Separation(job.key, job.model, job.model_name, dict(job.options), job.hash, now(), outputs)
            try:
                separation, bad = self.store.finish_download(folder, separation)
            except NotAudio as error:
                raise BuildFailure(strings.SEPARATION_UNREADABLE.format(source=job.source,
                                                                        stem=outputs[error.args[0]])) from None
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        self.store.clear_pending(job.key)
        self.log(INFO, strings.LOG_DOWNLOADED.format(source=job.source, stems=", ".join(outputs.values())))
        for output in bad:
            self.log(WARNING, strings.LOG_NOT_FINITE.format(source=job.source, stem=outputs[output]))
        more = [label for key, label in outputs.items() if key not in job.labels]
        if more:
            self.log(INFO, strings.LOG_MORE_OUTPUTS.format(source=job.source, stems=", ".join(more)))
        self._log_charge(job)
        job.separation = separation
        job.phase = ""
        job.done.set()
        self._keep_within_limit()

    def _check_format(self, job: Job, path: str, label: str) -> None:
        try:
            details = soundfile.info(path)
        except (soundfile.LibsndfileError, RuntimeError, OSError):
            raise BuildFailure(strings.SEPARATION_UNREADABLE.format(source=job.source, stem=label)) from None
        if details.subtype != "FLOAT":
            self.log(WARNING, strings.LOG_NOT_FLOAT.format(source=job.source, stem=label, subtype=details.subtype))

    def _log_charge(self, job: Job) -> None:
        """Log what MVSEP charged for a job, if its history says."""
        try:
            charged = self.client.charged_credits(self.token, job.hash, self.cancelled)
        except Cancelled:
            return
        if charged is not None:
            text = strings.LOG_CHARGED_ONE if charged == 1 else strings.LOG_CHARGED
            self.log(INFO, text.format(source=job.source, credits=charged))
            self.store.set_credits(job.key, charged)

    def _keep_within_limit(self) -> None:
        """Move what the store must to the Recycle Bin to stay within its limit, and warn if the drive is running
        out of space."""
        evicted = self.store.enforce()
        if evicted.count:
            text = strings.LOG_EVICTED_ONE if evicted.count == 1 else strings.LOG_EVICTED
            self.log(INFO, text.format(count=evicted.count, size=gigabytes(evicted.size),
                                       limit=gigabytes(self.store.limit)))
        if evicted.failed:
            self.log(WARNING, strings.LOG_EVICT_FAILED.format(count=evicted.failed))
        low = self.store.low_disk()
        if low:
            self.log(WARNING, strings.LOG_LOW_DISK.format(free=gigabytes(low[0]), size=gigabytes(low[1])))


class BuildFailure(Exception):
    """A separation that failed. The message is shown to the user."""


def _build_error(job: Job, error: Exception) -> Exception:
    if isinstance(error, (BuildFailure, Cancelled)):
        return error
    if isinstance(error, mvsep.MvsepError):
        return BuildFailure(strings.SEPARATION_FAILED.format(source=job.source, reason=error))
    if isinstance(error, OSError):
        return BuildFailure(strings.SEPARATION_FAILED.format(source=job.source, reason=error.strerror or error))
    return BuildFailure(strings.SEPARATION_FAILED.format(source=job.source, reason=error))


def gigabytes(size: int) -> str:
    """A size in GB, as "3.2" or, from 10, "12"."""
    return f"{size / GB:.0f}" if size >= 10 * GB else f"{size / GB:.1f}"


def _megabytes(size: int) -> str:
    return f"{size / 1e6:.0f}" if size >= 10e6 else f"{size / 1e6:.1f}"


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass
