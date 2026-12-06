"""Running a build's plan: its steps, in the order they can run, with MVSEP's separations in the background. No Qt."""

import os
from collections.abc import Callable

from building.actions.processing import remove_file
from building.plan import DONE, ERROR, INFO, SUBMIT, BuildError, Context, Plan
from building.steps.order import StepQueue
from dsp import audio
from separation.mvsep import mvsep
from separation.remote import remote
from separation.remote.jobs import BuildFailure
from strings import progress_text


def run(plan: Plan, folder: str, step_started: Callable[[int, str], None], log: Callable[[str, str], None],
        cancelled: Callable[[], bool], token: str | None = None, client=mvsep,
        activity: Callable[[str], None] = lambda text: None,
        choose_gain: Callable[[list[tuple[str, float]]], float | None] = lambda peaks: 0.0) -> bool:
    """Carry out the plan, writing the files into `folder`. Returns True if every file was written.

    `step_started(index, label)` is called as each step starts (index from 0), and also as the build starts waiting
    for MVSEP to finish what the next step needs. `activity(text)` is called whenever what the build waits on
    changes: an ACTIVITY_ string, which follows the awaited separation's phase while waiting for MVSEP.
    `log(kind, text)` is called for each log line. `cancelled()` is checked between steps and during long ones; a
    cancelled build writes nothing.

    Separations are sent to MVSEP with the API key `token`, and got in the background while local steps run (see
    separation/remote), with `client` (the mvsep module, or a stand-in for tests). `log` is then also called from other
    threads. A failed separation fails the build at once. Steps run in the plan's order, except that those waiting
    for MVSEP run as their results arrive.

    Once every file's audio is ready, if any would peak above 0 dBFS, `choose_gain(peaks)` is called with (file
    name, peak in dBFS) of each, and returns how many dB to turn every file down by (0 to let them clip), or None to
    cancel the build.
    """
    runner = None
    if any(step.kind == SUBMIT for step in plan.steps):
        runner = remote.SeparationRunner(token or "", plan.cache, log, cancelled, client)
    build = _Build(plan, folder, step_started, log, cancelled, activity, runner)
    build.ctx.choose_gain = choose_gain
    try:
        for count in range(len(plan.steps)):
            build.run_step(count)
        build.finish()
    except audio.Cancelled:
        if runner and runner.failure and not cancelled():
            log(ERROR, str(runner.failure))
        else:
            log(INFO, progress_text.LOG_CANCELLED)
        return False
    except (BuildError, BuildFailure) as error:
        log(ERROR, str(error))
        return False
    except OSError as error:
        log(ERROR, progress_text.CANT_WRITE_FOLDER.format(reason=error.strerror or error))
        return False
    except MemoryError:
        log(ERROR, progress_text.NO_MEMORY_BUILD)
        return False
    finally:
        build.clean_up()
    count = len(plan.files)
    template = progress_text.LOG_DONE_ONE if count == 1 else progress_text.LOG_DONE_MANY
    log(DONE, template.format(count=count, folder=folder))
    return True


class _Build:
    """A running build: what `run` keeps track of between its steps."""

    def __init__(self, plan: Plan, folder: str, step_started: Callable[[int, str], None],
                 log: Callable[[str, str], None], cancelled: Callable[[], bool], activity: Callable[[str], None],
                 runner: remote.SeparationRunner | None) -> None:
        self.plan = plan
        self.folder = folder
        self.step_started = step_started
        self.log = log
        self.cancelled = cancelled
        self.activity = activity
        self.runner = runner
        self.queue = StepQueue(plan.steps)
        self.shown = None  # the activity last passed on
        self.ctx = Context(folder, self.stopped, plan.rate, cache=plan.cache, runner=runner,
                           alignments=plan.alignments)

    def stopped(self) -> bool:
        """Whether the build was cancelled, or a separation failed."""
        return self.cancelled() or (self.runner is not None and self.runner.failure is not None)

    def check(self) -> None:
        """Raise audio.Cancelled if the build has stopped, or what went wrong in the background."""
        if self.runner:
            self.runner.check()
        if self.stopped():
            raise audio.Cancelled

    def show(self, text: str) -> None:
        if text != self.shown:
            self.shown = text
            self.activity(text)

    def run_step(self, count: int) -> None:
        """Run the most urgent step that can run, the `count`th to run."""
        self.check()
        steps = self.plan.steps
        index = self.queue.most_urgent()
        if steps[index].waits_for is not None and self.runner is not None:
            index = self.first_result(self.queue.as_urgent(index), count)
        step = steps[index]
        self.step_started(count, step.label)
        self.show(step.activity)
        if step.waits_for is None:
            self.log(INFO, step.label)
        for kind, text in step.notes:
            self.log(kind, text)
        for kind, text in step.action(self.ctx):
            self.log(kind, text)
        self.queue.finished(index, self.ctx.store)

    def first_result(self, awaited: list[int], count: int) -> int:
        """Wait for whichever of these steps' MVSEP results comes first, and return that step, so that what it
        unblocks (another separation, say) can start at once."""
        steps = self.plan.steps
        self.step_started(count, steps[awaited[0]].label if len(awaited) == 1 else progress_text.STEP_WAITING_MVSEP)
        keys = [steps[index].waits_for for index in awaited]
        key = self.runner.wait_any(keys, tick=lambda: self.show(self.runner.activity(keys)))
        return next(index for index in awaited if steps[index].waits_for == key)

    def finish(self) -> None:
        """Move every file written into place, once all of them have been."""
        self.check()
        for file_name, temp in list(self.ctx.temps.items()):
            os.replace(temp, os.path.join(self.folder, file_name))
            del self.ctx.temps[file_name]

    def clean_up(self) -> None:
        """Stop the background work, keep the alignments found, and delete the temporary files left."""
        if self.runner:
            self.runner.stop()
        if self.plan.alignments:
            try:
                self.plan.alignments.save()
            except OSError:
                pass  # they can be searched for again
        for temp in [*self.ctx.temps.values(), *self.ctx.prepared.values()]:
            remove_file(temp)
