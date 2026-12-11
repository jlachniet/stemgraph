"""The limits on cuts, which decide whether one exists at all, and the grid of windows the search measures on.

They're fixed rather than settings: tuned on the test corpus (see tests/corpus_cuts.py).
"""

import math
from dataclasses import dataclass

SHORTEST = 1 / 192000  # seconds: the shortest cut with sub-sample precision; whole-sample cuts are at least 1 frame
MAX_CUT = 1.0          # seconds: the longest cut looked for, and how far any piece may be from where the stem as a
#                        whole lines up. Longer ones are left to an alignment that can follow them, as matching
#                        pieces further off finds the song's repeats as readily as the right place
EDGE = 2.0             # seconds at either end of the stem where no cut can be
MIN_GAP = 1.0          # seconds cuts must be apart: every piece is at least this long
WINDOW = 0.2           # seconds per window measured, rounded to a power of 2 frames
REFINE_REACH = 0.001   # seconds about a piece's offset from its windows that its own search looks within
MIN_GAIN_DB = 0.1      # how much quieter a moved piece's residual must get where it's heard for its cut to be kept:
#                        low, as a false cut too small to hear does less harm than a real one missed
TRADE_DB = 0.5         # a move that makes any band this much louder trades one band for another, and isn't kept
CLEAR_DB = 12.0        # and in all, for it to be kept whatever fake cuts gain: only where the mix holds little but
#                        the stem do they gain as much, from tiny refits of a residual that's near silent anyway
NULLS = 12             # fake cuts, on stretches with none, that a cut must do better than
NULL_LONGEST = 20.0    # seconds: the longest stretch a fake cut is tried on
NULL_REACH = MAX_CUT   # seconds: the furthest a fake cut may move its stretch, as far as a real one may


@dataclass(frozen=True)
class Grid:
    """The stem cut into windows of `window` frames, `count` of them; `edge` and `gap` are EDGE and MIN_GAP in
    windows, and `rate` the frames per second."""

    window: int
    count: int
    edge: int
    gap: int
    rate: int


def grid(frames: int, rate: int) -> Grid:
    """The grid of a stem of `frames` frames at `rate`."""
    window = 1 << max(round(math.log2(WINDOW * rate)), 4)
    return Grid(window, frames // window, math.ceil(EDGE * rate / window), math.ceil(MIN_GAP * rate / window), rate)


def shortest(rate: int, subsample: bool, measured: bool = True) -> float:
    """The shortest jump that counts as a cut, in frames at `rate`. A cut of SHORTEST must pass however its size
    was measured, so jumps somewhat shorter count: down to ¾ of it as found exactly, by the alignment's own search,
    and ½ as the windows' fine lags see it, which a parabola through their peaks pulls towards whole frames. Whole-
    sample offsets jump at least 1 frame either way."""
    if not subsample:
        return 1.0
    return SHORTEST * rate * (0.75 if measured else 0.5)


def jump_prior(frames: float) -> float:
    """The penalty, in log-likelihood, that a jump of `frames` adds to a cut's: short cuts are more common than long
    ones, so a prior falling as 1/(1 + |jump|) makes a long one need more evidence."""
    return math.log1p(abs(frames))
