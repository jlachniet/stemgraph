"""Running MVSEP jobs in the background of a build. No Qt.

A MvsepRunner lives for one build. The build's own thread keeps doing local work while the runner's threads
talk to MVSEP:

- the upload thread sends one file at a time;
- the poller checks on every job MVSEP is working on, all at once (MVSEP runs a premium account's jobs side by
  side);
- the download thread fetches one finished job's files at a time.

Every phase is logged as it starts and ends. A job, once MVSEP has started it (and so charged for it), is recorded
in the store (see mvsep/store) until its files are downloaded, so that a build cancelled or failed meanwhile, or
a crash, leaves it to be picked up by the next build at no further cost. Downloaded stems go into the store, which
then moves what it must to the Recycle Bin to stay within its size limit.
"""

import queue
import threading
import time
from collections.abc import Callable

from dsp.audio import Cancelled
from mvsep.api import mvsep
from mvsep.remote.download import Downloads
from mvsep.remote.jobs import INFO, PHASES, BuildFailure, Job, activity_text, build_error, remove_quietly
from mvsep.remote.reuse import Reuses
from mvsep.remote.upload import Uploads
from mvsep.store.records import Result
from mvsep.store.store import ResultStore
from strings import progress_text


class MvsepRunner(Uploads, Downloads, Reuses):
    """Gets one build's results from MVSEP on threads of its own, while the build does its local work."""

    def __init__(self, token: str, store: ResultStore, log: Callable[[str, str], None],
                 cancelled: Callable[[], bool], client=mvsep,
                 poll_interval: float | None = None) -> None:
        self.token = token
        self.store = store
        self.log = log
        self._cancelled = cancelled
        self.client = client
        self.poll_interval = mvsep.POLL_INTERVAL if poll_interval is None else poll_interval
        self.jobs: dict[str, Job] = {}  # by key; a job used for another key's audio too (see `reuse`) is under both
        self.audio_jobs: dict[str, str] = {}  # audio key -> the key of the job this build sent it with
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
        if job.audio:
            self.audio_jobs[job.audio] = job.key
        job.phase = "upload"
        self._uploads.put(job)

    def resume(self, job: Job) -> None:
        """Pick up a job an earlier build started (its `hash` set)."""
        self.jobs[job.key] = job
        self._poll(job)

    def wait(self, key: str, tick: Callable[[], None] | None = None) -> Result:
        """Block until a job's files are downloaded, and return its result. Raises Cancelled if the build is
        cancelled, or the job's error, or any other job's: one failure fails the build at once. `tick()`, if
        given, is called while it waits."""
        job = self.jobs[key]
        while not job.done.wait(0.1):
            self.check()
            if tick:
                tick()
        if job.error:
            raise job.error
        return job.result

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
        return activity_text(furthest) if furthest else progress_text.ACTIVITY_PROCESSING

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
        for job in {id(job): job for job in self.jobs.values()}.values():
            if job.hash and not job.done.is_set():
                self.log(INFO, progress_text.LOG_MVSEP_LEFT_RUNNING.format(source=job.source))
            if job.wav:
                remove_quietly(job.wav)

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

    def _poll(self, job: Job) -> None:
        job.phase = "queued"
        with self._lock:
            self._polled.append(job)

    def _poll_loop(self) -> None:
        positions: dict[str, int | None] = {}
        last = 0.0
        while not self.cancelled():
            due = last + self.poll_interval - time.monotonic()
            if due > 0:
                time.sleep(min(due, 0.05))  # short naps, to notice a cancel soon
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
                    self._fail(job, build_error(job, error))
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
                self.log(INFO, progress_text.LOG_QUEUED.format(source=job.source, position=found.queue))
        elif found.state in mvsep.WORKING:
            if job.phase != "processing":
                job.phase = "processing"
                self.log(INFO, progress_text.LOG_MVSEP_PROCESSING.format(source=job.source))
        elif found.state == mvsep.DONE:
            self._unpoll(job)
            self.log(INFO, progress_text.LOG_MVSEP_PROCESSED.format(source=job.source))
            job.phase = "download"
            self._downloads.put((job, found.files))
        else:
            self._unpoll(job)
            if found.state == mvsep.FAILED:
                self.store.clear_pending(job.key)  # MVSEP won't finish it: the next build may try again
                reason = found.message or progress_text.MVSEP_NO_REASON
                self._fail(job, BuildFailure(progress_text.MVSEP_FAILED.format(source=job.source, reason=reason)))
            elif job.evicted:  # not found: gone
                self._fail(job, BuildFailure(progress_text.MVSEP_EVICTED_GONE.format(source=job.source,
                                                                                    date=job.evicted[:10])))
            else:  # not found: gone, or never was
                self.store.clear_pending(job.key)
                self._fail(job, BuildFailure(progress_text.MVSEP_RESULT_GONE.format(source=job.source)))
