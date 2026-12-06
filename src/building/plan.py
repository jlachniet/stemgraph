"""What a build plan is made of, and the errors a build raises."""

import os
from collections.abc import Callable
from dataclasses import dataclass, field

from alignment.alignments import AlignmentStore
from dsp import formats
from mvsep.api import models
from mvsep.remote import remote
from mvsep.store.records import Result
from mvsep.store.store import ResultStore
from strings import progress_text

# Log line kinds
INFO = "info"
WARNING = "warning"
ERROR = "error"
DONE = "done"  # the line that says the build finished and every file was written

# Step kinds, which decide the order steps run in (see steps/order.py)
SUBMIT = "submit"    # sends audio to MVSEP, or picks up a job sent before
COLLECT = "collect"  # waits for a result and loads its stems


class BuildProblems(Exception):
    """The graph can't be built. `problems` are sentences shown to the user."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


@dataclass
class Context:
    """What the steps of a running build share."""

    folder: str
    cancelled: Callable[[], bool]
    rate: int                                       # the project's sample rate, which every step works at
    store: dict = field(default_factory=dict)      # results so far, by key
    temps: dict = field(default_factory=dict)      # export file name -> temporary file holding it
    prepared: dict = field(default_factory=dict)   # export file name -> temporary float WAV of its audio
    peaks: dict = field(default_factory=dict)      # export file name -> its peak, in dBFS
    # Asked, with (file name, peak) of each file that would clip, how many dB to turn every file down by; None to
    # cancel the build.
    choose_gain: Callable[[list[tuple[str, float]]], float | None] = lambda peaks: 0.0
    gain: float = 0.0                              # dB every file is turned down by
    cache: ResultStore | None = None           # the MVSEP results made on this computer
    runner: remote.MvsepRunner | None = None  # gets results from MVSEP in the background
    alignments: AlignmentStore | None = None       # the alignments found on this computer, which steps use and add to


@dataclass
class Step:
    label: str                                      # shown as the current step and logged when it starts
    action: Callable[[Context], list]               # does the work; returns extra log lines as (kind, text)
    uses: tuple = ()                                # store keys it reads
    notes: tuple = ()                               # log lines as (kind, text), logged as it starts
    makes: tuple | list = ()                        # store keys it writes
    kind: str = ""                                  # SUBMIT, COLLECT or "" for local work
    activity: str = progress_text.ACTIVITY_PROCESSING     # what it waits on, shown next to the step count
    # The key of the MVSEP job it waits for, if it does. Such a step is shown but not logged: it starts while the
    # job may still be uploading, which the runner logs.
    waits_for: str | None = None


@dataclass
class PaidJob:
    """An MVSEP job a build would send, for the user to confirm."""

    source: str                                     # what is processed: "Song"
    model: str                                      # the model's name
    seconds: float                                  # how long the audio is, or at most if not `exact`
    credits: int                                    # what it costs, at most; 0 if an earlier build already paid
    resumed: bool = False                           # an earlier build's job, still running or not downloaded
    exact: bool = True                              # False if the audio may turn out shorter (see Recipes.frames)
    evicted: str | None = None                      # when it was moved to the Recycle Bin, if it was made before


@dataclass
class MvsepNode:
    """What a build does for an MVSEP node: use a saved result, pick up a job, or start one."""

    key: str                                        # see result_key
    cached: Result | None = None
    pending: str | None = None                      # the MVSEP job hash of a job an earlier build started
    evicted: str | None = None                      # when, if `pending` is the job of a result moved to the
                                                    # Recycle Bin, which MVSEP may still have
    model: models.Model | None = None
    chosen: dict[str, str] = field(default_factory=dict)  # the node's option values
    credits: int = 0                                # what a new job was confirmed to cost


@dataclass
class Plan:
    steps: list[Step]
    files: list[str]                                # export file names, in the order they are written
    rate: int                                       # the project's sample rate, which every step works at
    export: formats.Export = field(default_factory=formats.Export)  # the format files are written in
    paid: list[PaidJob] = field(default_factory=list)  # MVSEP jobs to confirm, those already paid for included
    result_keys: dict[int, str] = field(default_factory=dict)  # MVSEP node id -> the key of its result
    cache: ResultStore | None = None
    alignments: AlignmentStore | None = None

    @property
    def credits(self) -> int:
        """What the build costs, in MVSEP credits."""
        return sum(job.credits for job in self.paid)


def file_key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


class BuildError(Exception):
    """A build that failed part way. The message is shown to the user."""
