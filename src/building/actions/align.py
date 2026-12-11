"""The build steps that line a stem up with its mix: aligning it, and matching its level."""

import math

import numpy as np

from alignment.alignments import Alignment
from alignment.drift import drift
from alignment.fast_drift import fast_drift
from alignment.lag import search
from building.actions import align_cuts
from building.actions.log_numbers import signed_db
from building.plan import INFO, WARNING, BuildError, Context
from document.field_values import EXHAUSTIVE
from dsp.matching_gain import matching_gain
from strings import progress_text


def match(source: tuple, reference: tuple, key: tuple, name: str, reference_name: str):
    """Scale source by the gain that matches it to reference, keeping its polarity (see dsp.matching_gain)."""
    def action(ctx: Context) -> list:
        x = ctx.store[source]
        try:
            g, sign = matching_gain(x, ctx.store[reference], ctx.rate, ctx.cancelled)
            ctx.store[key] = x * g if sign else x
        except MemoryError:
            raise BuildError(progress_text.NO_MEMORY_MATCH.format(source=name)) from None
        if sign == 0:
            return [(WARNING, progress_text.LOG_MATCH_NOTHING_IN_COMMON.format(source=name, reference=reference_name))]
        gain = signed_db(20 * math.log10(g), 2)
        lines = [(INFO, progress_text.LOG_MATCH.format(source=name, gain=gain, reference=reference_name))]
        if sign < 0:
            lines.append((INFO, progress_text.LOG_MATCH_OPPOSITE.format(source=name, reference=reference_name)))
        return lines
    return action


def align(source: tuple, reference: tuple, key: tuple, name: str, reference_name: str, phat: bool,
          subsample: bool, match: bool, mode: str | None, quality: str | None, found: str | None = None,
          cuts: bool = False):
    """Align source to reference. `mode` is the Drift mode choice, None without drift correction; a change of speed
    is done by soxr at `quality`, or exactly for None (see SOXR_QUALITY). With `cuts`, pieces of it are moved apart
    where audio was added or removed (see alignment/cuts).

    `found` is the alignment's key: one found before under that key is applied without searching, and the one used
    is kept under it (see alignment/alignments.py). None if it can't be known."""
    def action(ctx: Context) -> list:
        x, b = ctx.store[source], ctx.store[reference]
        known = ctx.alignments.get(found) if found and ctx.alignments else None
        try:
            y, result = (None, known) if known else _search(x, b, phat, subsample, mode, quality, ctx.cancelled)
            if cuts and not known and result.sign != 0:
                if y is None:
                    y = drift.warps(x, result.speed, [result.lag], quality, ctx.cancelled)[0]
                result = align_cuts.with_cuts(x, b, y, result, phat, subsample, mode, quality, ctx.rate,
                                              ctx.cancelled)
            if y is None or result.cuts:
                y = align_cuts.apply(x, result, quality, align_cuts.longest(len(x), len(b), mode), ctx.cancelled)
            if match and result.sign < 0:
                y *= -1
        except MemoryError:
            raise BuildError(progress_text.NO_MEMORY_ALIGN.format(source=name)) from None
        ctx.store[key] = y
        if found and ctx.alignments:
            ctx.alignments.use(found, result)
        lines = [(INFO, progress_text.LOG_ALIGN_SAVED.format(source=name, reference=reference_name))] if known else []
        lines += _lines(result, name, reference_name, match, ctx.rate)
        if cuts and result.sign != 0:
            lines += align_cuts.lines(name, result, ctx.rate)
        return lines
    return action


def _search(x, b, phat: bool, subsample: bool, mode: str | None, quality: str | None,
            cancelled) -> tuple[np.ndarray | None, Alignment]:
    """(aligned x if the search made it, else None; what it found)."""
    if mode is None:
        lag, sign = search.find_offset(x, b, phat, cancelled, subsample)
        return None, Alignment(1.0, float(lag), int(sign))
    if mode == EXHAUSTIVE and quality is None:
        y, speed, lag, sign = drift.align(x, b, phat, cancelled)  # reuses the search's warp of x
        return y, Alignment(float(speed), float(lag), int(sign))
    if mode == EXHAUSTIVE:
        speed, lag, sign = drift.find_speed_and_offset(x, b, phat, cancelled)
        return None, Alignment(float(speed), float(lag), int(sign))
    speed, lag, sign, sure = fast_drift.find_speed_and_offset_fast(x, b, phat, cancelled)
    return None, Alignment(float(speed), float(lag), int(sign), sure)


def _lines(found: Alignment, name: str, reference_name: str, match: bool, rate: int) -> list[tuple]:
    """The log's lines for how `found` moved the source."""
    speed, lag, sign = found.speed, found.lag, found.sign
    if sign == 0:
        return [(WARNING, progress_text.LOG_ALIGN_NOTHING_IN_COMMON.format(source=name, reference=reference_name))]
    lines = []
    if not found.sure:
        lines.append((WARNING, progress_text.LOG_DRIFT_UNSURE.format(source=name, reference=reference_name)))
    if speed != 1:
        text = progress_text.LOG_ALIGN_FASTER if speed > 1 else progress_text.LOG_ALIGN_SLOWER
        lines.append((INFO, text.format(source=name, reference=reference_name, ppm=abs(speed - 1) * 1e6)))
    if lag == 0:
        if speed == 1:
            lines.append((INFO, progress_text.LOG_ALIGN_ALREADY.format(source=name, reference=reference_name)))
    else:
        samples = align_cuts.samples(abs(lag))
        if speed == 1:
            moved = progress_text.LOG_ALIGN_LATER if lag > 0 else progress_text.LOG_ALIGN_EARLIER
        else:  # the lag is that of the source's pivot, its middle
            moved = progress_text.LOG_ALIGN_MIDDLE_LATER if lag > 0 else progress_text.LOG_ALIGN_MIDDLE_EARLIER
        lines.append((INFO, moved.format(source=name, samples=samples, ms=abs(lag) * 1000 / rate)))
    if sign < 0:
        text = progress_text.LOG_ALIGN_INVERTED if match else progress_text.LOG_ALIGN_OPPOSITE
        lines.append((INFO, text.format(source=name, reference=reference_name)))
    return lines
