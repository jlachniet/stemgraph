"""What a SeparationRunner works with: the jobs it gets from MVSEP, and the errors and sizes it logs. No Qt."""

import os
import threading
from dataclasses import dataclass, field

from dsp.audio import Cancelled
from separation.mvsep import web
from separation.store.eviction import GB
from separation.store.records import Separation
from strings import progress_text

INFO = "info"
WARNING = "warning"


@dataclass
class Job:
    """One separation to get from MVSEP."""

    key: str                       # see build_separations.separation_key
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


def activity_text(job: Job) -> str:
    """What waiting for a job waits on, as shown next to the step count."""
    if job.phase == "queued":
        if job.position is not None:
            return progress_text.ACTIVITY_QUEUE_POSITION.format(position=job.position)
        return progress_text.ACTIVITY_QUEUED
    return {"upload": progress_text.ACTIVITY_UPLOAD, "separating": progress_text.ACTIVITY_SEPARATING,
            "download": progress_text.ACTIVITY_DOWNLOAD}.get(job.phase, progress_text.ACTIVITY_PROCESSING)


class BuildFailure(Exception):
    """A separation that failed. The message is shown to the user."""


def build_error(job: Job, error: Exception) -> Exception:
    if isinstance(error, (BuildFailure, Cancelled)):
        return error
    if isinstance(error, web.MvsepError):
        return BuildFailure(progress_text.SEPARATION_FAILED.format(source=job.source, reason=error))
    if isinstance(error, OSError):
        return BuildFailure(progress_text.SEPARATION_FAILED.format(source=job.source, reason=error.strerror or error))
    return BuildFailure(progress_text.SEPARATION_FAILED.format(source=job.source, reason=error))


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
