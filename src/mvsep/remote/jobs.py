"""What a MvsepRunner works with: the jobs it gets from MVSEP, and the errors and sizes it logs. No Qt."""

import os
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from dsp.audio import Cancelled
from mvsep.api import web
from mvsep.store.eviction import GB
from mvsep.store.records import Result
from strings import progress_text

INFO = "info"
WARNING = "warning"


@dataclass
class Job:
    """One job to get from MVSEP."""

    key: str                       # see recipes.Recipes.key
    source: str                    # what is processed, as the log names it: "Song"
    model: str                     # MVSEP's render_id
    model_name: str
    options: dict[str, str]        # as sent
    labels: dict[str, str]         # the node's output key -> label, for naming what comes back
    wav: str | None = None         # the file to send, for a new job
    audio: str | None = None       # the key of the audio sent, for a new job (see recipes.audio_key)
    hash: str | None = None        # MVSEP's job hash, once it has one
    evicted: str | None = None     # when, if this is the job of a result moved to the Recycle Bin, it was moved
    done: threading.Event = field(default_factory=threading.Event)
    error: Exception | None = None
    result: Result | None = None
    phase: str = ""                # where it is: "upload", "queued", "processing", "download" or ""
    position: int | None = None    # its place in MVSEP's queue, while queued, if MVSEP says


PHASES = ("upload", "queued", "processing", "download")  # in order


def activity_text(job: Job) -> str:
    """What waiting for a job waits on, as shown next to the step count."""
    if job.phase == "queued":
        if job.position is not None:
            return progress_text.ACTIVITY_QUEUE_POSITION.format(position=job.position)
        return progress_text.ACTIVITY_QUEUED
    return {"upload": progress_text.ACTIVITY_UPLOAD, "processing": progress_text.ACTIVITY_MVSEP_PROCESSING,
            "download": progress_text.ACTIVITY_DOWNLOAD}.get(job.phase, progress_text.ACTIVITY_PROCESSING)


class BuildFailure(Exception):
    """An MVSEP job that failed. The message is shown to the user."""


def build_error(job: Job, error: Exception) -> Exception:
    if isinstance(error, (BuildFailure, Cancelled)):
        return error
    if isinstance(error, web.MvsepError):
        return BuildFailure(progress_text.MVSEP_FAILED.format(source=job.source, reason=error))
    if isinstance(error, OSError):
        return BuildFailure(progress_text.MVSEP_FAILED.format(source=job.source, reason=error.strerror or error))
    return BuildFailure(progress_text.MVSEP_FAILED.format(source=job.source, reason=error))


def quarters(log: Callable[[int], None]) -> Callable[[int, int], None]:
    """A `progress(done, total)` callback that calls `log(percent)` with 25, 50 or 75 as each is reached, at most once
    each. Not with 100: what finishes logs that itself."""
    logged = [0]

    def progress(done: int, total: int) -> None:
        quarter = 4 * done // total if total else 0
        if logged[0] < quarter < 4:
            logged[0] = quarter
            log(25 * quarter)
    return progress


def gigabytes(size: int) -> str:
    """A size in GB, as "3.2" or, from 10, "12"."""
    return f"{size / GB:.0f}" if size >= 10 * GB else f"{size / GB:.1f}"


def megabytes(size: int) -> str:
    return f"{size / 1e6:.0f}" if size >= 10e6 else f"{size / 1e6:.1f}"


def remove_quietly(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass
