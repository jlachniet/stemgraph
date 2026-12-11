"""For the align step: finding cuts in a stem it has aligned, applying them, and logging them (see alignment/cuts)."""

import math
from collections.abc import Callable

import numpy as np

from alignment.alignments import Alignment, Cut
from alignment.cuts.cuts import find_cuts
from alignment.cuts.stitch import piece_starts, stitch
from alignment.drift import drift, geometry
from alignment.drift.geometry import drift_geometry
from alignment.fast_drift import fast_drift
from building.plan import INFO
from document.field_values import EXHAUSTIVE
from dsp import audio
from strings import progress_text


def with_cuts(x: np.ndarray, b: np.ndarray, y: np.ndarray, found: Alignment, phat: bool, subsample: bool,
              mode: str | None, quality: str | None, rate: int, cancelled: Callable[[], bool]) -> Alignment:
    """`found`, the alignment that made y from x, with the cuts in y (see find_cuts). With drift correction (`mode`
    isn't None), every piece shares one speed: if there are cuts, it's measured again on the longest piece, which
    they can't have thrown off, and the cuts found again at that speed if it differs."""
    subsample = subsample or mode is not None  # a change of speed interpolates every sample anyway
    first, cuts = find_cuts(y, b, rate, phat, subsample, found.sign, cancelled)
    result = _with(found, first, cuts)
    if not cuts or mode is None:
        return result
    again = _speed_of_longest(x, b, result, len(y), phat, mode, cancelled)
    if again is None or again.speed == found.speed or again.sign != found.sign:
        return result
    y = drift.warps(x, again.speed, [again.lag], quality, cancelled)[0]
    first, cuts = find_cuts(y, b, rate, phat, subsample, again.sign, cancelled)
    return _with(again, first, cuts) if cuts else result


def _with(found: Alignment, first: float, cuts: list[tuple[int, float]]) -> Alignment:
    """`found` moved by `first`, with `cuts` (each as (position, offset from found's lag))."""
    return Alignment(found.speed, found.lag + first, found.sign, found.sure,
                     tuple(Cut(position, found.lag + offset) for position, offset in cuts))


def _speed_of_longest(x: np.ndarray, b: np.ndarray, found: Alignment, length: int, phat: bool, mode: str,
                      cancelled) -> Alignment | None:
    """The speed and lag of x's longest piece, by the drift search `mode`, with the lag as one for all of x about
    its pivot (see drift.warp); None if the search can't measure it."""
    starts = piece_starts(found.lag, found.cuts)
    ends = [cut.position for cut in found.cuts] + [length]
    lags = [found.lag] + [cut.lag for cut in found.cuts]
    index = max(range(len(starts)), key=lambda i: ends[i] - starts[i])
    pivot, _, _ = drift_geometry(len(x))
    # Output frame n holds x's frame pivot + speed·(n − pivot − lag).
    first, last = (pivot + found.speed * (n - pivot - lags[index]) for n in (starts[index], ends[index]))
    first, last = max(math.floor(first), 0), min(math.ceil(last), len(x))
    if last - first < 2:
        return None
    part = x[first:last]
    if mode == EXHAUSTIVE:
        speed, lag, sign = drift.find_speed_and_offset(part, b, phat, cancelled)
    else:
        speed, lag, sign, sure = fast_drift.find_speed_and_offset_fast(part, b, phat, cancelled)
        if not sure:
            return None
    if sign == 0:
        return None
    # part's frame i lands at p + lag + (i − p)/speed about its own pivot p; x's frame first + i lands there too.
    own, _, _ = drift_geometry(len(part))
    return Alignment(speed, own + lag - pivot + (pivot - own - first) / speed, sign, found.sure)


def longest(frames: int, reference_frames: int, mode: str | None) -> int:
    """The longest the align step's output can be (see StepPlanner.frames): what the search `mode` can make, which
    cuts are kept within."""
    if mode is None:
        return audio.longest_aligned(frames, reference_frames)
    if mode == EXHAUSTIVE:
        return geometry.longest_aligned(frames, reference_frames)
    return fast_drift.longest_aligned(frames, reference_frames)


def apply(x: np.ndarray, found: Alignment, quality: str | None, longest: int,
          cancelled: Callable[[], bool]) -> np.ndarray:
    """x aligned by `found`, cuts and all, no longer than `longest` frames: each piece is the whole of x moved by
    its lag (see drift.warps), switched to where its cut is."""
    lags = [found.lag] + [cut.lag for cut in found.cuts]
    placed = drift.warps(x, found.speed, lags, quality, cancelled)
    if not found.cuts:
        return placed[0]
    return stitch(placed, found.lag, found.cuts, min(len(placed[-1]), longest))


def lines(name: str, found: Alignment, rate: int) -> list[tuple]:
    """The log's lines for the cuts in `found`, one for each, or one that says there are none."""
    if not found.cuts:
        return [(INFO, progress_text.LOG_NO_CUTS.format(source=name))]
    out, before = [], found.lag
    for cut in found.cuts:
        change = cut.lag - before
        text = progress_text.LOG_CUT_ADDED if change > 0 else progress_text.LOG_CUT_REMOVED
        jump = round(abs(change), 3)  # as written, so that 22049.9998 is 22050 samples
        out.append((INFO, text.format(source=name, samples=samples(jump), ms=abs(change) * 1000 / rate,
                                      time=_time(cut.position / rate))))
        before = cut.lag
    return out


def samples(count: float) -> str:
    """A count of samples as the log writes it: "1 sample", "12 samples", "0.230 samples"."""
    if count == 1:
        return progress_text.LOG_ALIGN_ONE_SAMPLE
    if count == int(count):
        return progress_text.LOG_ALIGN_SAMPLES.format(count=int(count))
    return progress_text.LOG_ALIGN_SAMPLES.format(count=f"{count:.3f}")


def _time(seconds: float) -> str:
    """A time in the mix: "1:23.456"."""
    minutes, milliseconds = divmod(round(seconds * 1000), 60_000)
    return f"{minutes}:{milliseconds / 1000:06.3f}"
