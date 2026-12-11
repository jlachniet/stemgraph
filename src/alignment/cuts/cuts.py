"""Finding cuts: places where audio was added to or removed from a stem compared with its mix, so that one offset
can't line it all up (see find_cuts)."""

import math
from collections.abc import Callable

import numpy as np

from alignment.cuts import limits
from alignment.cuts.fine import Lags, drifts, fine_cuts, lag_variances, window_lags
from alignment.cuts.limits import Grid
from alignment.cuts.locate import locate
from alignment.cuts.looks import measure
from alignment.cuts.placements import Placements
from alignment.cuts.verify import Span, chance_gain, gain, keeps, null_length, refine


def find_cuts(y: np.ndarray, b: np.ndarray, rate: int, phat: bool, subsample: bool, sign: int,
              cancelled: Callable[[], bool] | None = None) -> tuple[float, list[tuple[int, float]]]:
    """(offset, cuts): the cuts in `y`, a stem already lined up with its mix `b` as well as one offset can, as (mix
    frame, offset), from which frame on y is moved `offset` frames later instead; and the offset of the piece before
    the first. With no cuts that is 0: y stays exactly as it is. `phat` and `subsample` are the alignment's own
    (with `subsample` False, every offset is whole); `sign` the polarity it found, which every piece keeps. Only
    cuts of up to limits.MAX_CUT are looked for, and no piece is further than that from where y is.

    Whether a cut exists at all is decided with care, against overfitting; where it is, once it does, isn't:
    1. Each short window of y is lined up with the mix on its own, within limits.MAX_CUT of where it is, to a
       fraction of a frame (see fine.window_lags).
    2. The windows' lags are split into runs where they step, each step paying a price (see fine.fine_cuts),
       within the limits: none near the ends, and steps at least limits.MIN_GAP apart. If a straight line through
       the lags explains them better than the steps do, the stem drifts rather than steps, and there are no cuts:
       drift correction is what lines that up.
    3. Each piece's offset is found exactly, by the alignment's own search over that piece, and each cut is kept
       only if the piece it moves sounds better for it, by more than chance (see verify), from left to right.
    4. Each cut that's kept is placed at the frame where switching pieces leaves the least residual (see locate).

    Raises Cancelled if `cancelled` returns True while it runs."""
    grid = limits.grid(len(y), rate)
    if sign == 0 or grid.count < 2 * grid.edge + grid.gap:
        return 0.0, []
    placements = Placements(y, cancelled)
    looks = measure(placements, b, [0.0], grid, sign)
    # A window past the longest cut, as a lag at the very edge of the search is taken for no peak at all.
    windows, lags, sharpness = window_lags(y, b, np.flatnonzero(looks.active), 0.0, _most(grid) + grid.window, phat,
                                           grid, cancelled)
    measured = Lags(windows, lags, lag_variances(sharpness, looks.noise[windows]))
    spans = _spans(fine_cuts(measured, grid.edge, grid.count - grid.edge, grid), grid, len(y), subsample)
    if len(spans) < 2:
        return 0.0, []
    spans = _verified(y, b, spans, grid, phat, subsample, sign, cancelled)
    pieces = [(span.start // grid.window, span.offset) for span in spans]
    if len(spans) == 1 or drifts(measured, pieces, grid):
        return 0.0, []
    cuts = _located(placements, b, spans, grid, looks.gain, limits.shortest(rate, subsample))
    return (spans[0].offset, cuts) if cuts else (0.0, [])


def _most(grid: Grid) -> int:
    """limits.MAX_CUT in frames."""
    return math.ceil(limits.MAX_CUT * grid.rate)


def _reach(grid: Grid) -> int:
    """How far from a piece's offset from its windows its own search looks, in frames."""
    return max(round(limits.REFINE_REACH * grid.rate), 1) + 8


def _spans(runs: list[tuple[int, float]], grid: Grid, frames: int, subsample: bool) -> list[Span]:
    """fine_cuts' runs as spans of y's frames, the first from 0: each run's lag whole without `subsample`, a run
    that steps by less than the shortest cut joined to the one before, and each span ending where the stem audio
    dropped before the next starts."""
    spans: list[Span] = []
    for window, lag in runs:
        lag = lag if subsample else float(round(lag))
        if not spans:
            spans.append(Span(0, frames, lag))
        elif abs(lag - spans[-1].offset) >= limits.shortest(grid.rate, subsample, measured=False):
            spans.append(Span(window * grid.window, frames, lag))
    return [_ended(span, after) for span, after in zip(spans, spans[1:], strict=False)] + spans[-1:]


def _verified(y, b, spans: list[Span], grid: Grid, phat: bool, subsample: bool, sign: int,
              cancelled) -> list[Span]:
    """The spans with exact offsets, the cuts between them kept only where verify.keeps says to, from left to right,
    and none that moves a piece by more than limits.MAX_CUT: a piece whose cut isn't kept joins the one before it,
    at that one's offset, as it doesn't sound better at its own. A piece that others joined has its offset found
    again over all of it, which measures it better than the part it was first found over.

    The first piece goes back to 0, the offset that lines y up as a whole, unless it's heard to fit better where it
    is (see verify.gain): otherwise every cut after it would be judged against an offset that was never shown to be
    any good. Only heard: before the speed is measured again with drift correction, fake cuts gain as much as a
    real one by chance, and a cut after the first piece is still checked against them."""
    spans = [_refined(y, b, span, grid, phat, subsample, sign, cancelled) for span in spans]
    chances: dict[int, float | None] = {}
    reach = round(limits.NULL_REACH * grid.rate)

    def move(start: int, end: int, offset: float) -> float | None:
        return refine(y, b, start, end, offset, reach, phat, subsample, sign, cancelled)

    def chance(length: int) -> float | None:
        key = null_length(length, grid.rate)
        if key not in chances:
            chances[key] = chance_gain(y, b, spans, length, sign, grid.rate, move)
        return chances[key]

    def cut(before: Span, after: Span) -> bool:
        jump = abs(after.offset - before.offset)
        # A frame over the longest cut still counts: a jump measured to a fraction of one can come out just over.
        return limits.shortest(grid.rate, subsample) <= jump <= _most(grid) + 1 and keeps(y, b, before, after,
                                                                                           chance, sign)

    first = spans[0]
    heard = gain(y, b, Span(first.start, first.end, 0.0), first.offset, sign).heard >= limits.MIN_GAIN_DB
    kept = [first if heard else Span(first.start, first.end, 0.0)]
    for span in spans[1:]:
        if cut(kept[-1], span):
            kept.append(span)
        else:
            kept[-1] = Span(kept[-1].start, span.end, kept[-1].offset)
    kept = [span if span in spans else _refined(y, b, span, grid, phat, subsample, sign, cancelled) for span in kept]
    return [_ended(span, after) for span, after in zip(kept, kept[1:], strict=False)] + kept[-1:]


def _ended(span: Span, after: Span) -> Span:
    """`span`, ending where the stem audio dropped between it and `after` starts (none if `after` is moved later),
    for their offsets now."""
    return Span(span.start, max(span.start, after.start - max(0, round(span.offset - after.offset))), span.offset)


def _refined(y, b, span: Span, grid: Grid, phat: bool, subsample: bool, sign: int, cancelled) -> Span:
    """The span at the offset near its own that its search finds, leaving out half the stretch each window's lag is
    measured over and a window more at each end (see fine.window_lags), where the cut beside it is only known to
    within that."""
    margin = (grid.gap // 2 + 1) * grid.window
    inner = (span.start + margin, span.end - margin)
    start, end = inner if inner[1] - inner[0] >= grid.window else (span.start, span.end)
    found = refine(y, b, start, end, span.offset, _reach(grid), phat, subsample, sign, cancelled)
    return span if found is None else Span(span.start, span.end, found)


def _located(placements: Placements, b, spans: list[Span], grid: Grid, gain: float,
             shortest: float) -> list[tuple[int, float]]:
    """Each cut between the spans, placed exactly: within two limits.MIN_GAP of where the spans put it, which the
    gap between pieces can have pushed it, but not past the cuts beside it. A piece between two cuts closer than
    limits.MIN_GAP is too short to be one: it goes, and the piece before it jumps straight to the one after. A cut
    within limits.EDGE of either end of the stem isn't a cut at all."""
    gap, edge = grid.gap * grid.window, grid.edge * grid.window
    nominal = [round(before.end + before.offset) for before in spans[:-1]] + [len(b)]
    pieces = [(0, spans[0].offset)]  # (where it starts, offset); the first starts at 0
    for index, after in enumerate(spans[1:]):
        high = max(min(nominal[index] + 2 * gap, nominal[index + 1]), 1)
        low = min(max(nominal[index] - 2 * gap, pieces[-1][0] + 1, 0), high)
        found = locate(placements, b, pieces[-1][1], after.offset, low, high, gain)
        while len(pieces) > 1 and found - pieces[-1][0] < gap:
            low = max(min(low, pieces.pop()[0] - 2 * gap), pieces[-1][0] + 1, 0)
            found = locate(placements, b, pieces[-1][1], after.offset, low, high, gain)
        inside = edge <= found - pieces[-1][1] <= len(placements.y) - edge
        if inside and abs(after.offset - pieces[-1][1]) >= shortest:
            pieces.append((found, after.offset))
    return pieces[1:]
