"""Cuts as steps in the lags of the stem's windows, from a fraction of a frame up (see window_lags and fine_cuts)."""

import math
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from alignment.cuts.limits import Grid, jump_prior
from alignment.fast_drift.windows import correlations

MARGIN = 2           # a window whose peak is this near either end of its search is left out: there's no peak there
LEAST_SIGMA = 1e-6   # the least spread of the lags' standardised errors counted, as exact copies have none
OUTLIER = 5.0        # standardised errors past this many times their spread are gross errors
BATCH = 32           # windows whose correlations are taken at once: each holds every lag in reach
MOST_DRIFT = 1e-3    # the most two clocks drift apart, as a share of the time: 1000 ppm, far more than any do
BAND = 2.0           # frames from its piece's offset within which a lag always counts in the drift test


@dataclass(frozen=True)
class Lags:
    """Windows' fine lags (see window_lags), each with its variance up to a common scale (see lag_variances)."""

    windows: np.ndarray
    lags: np.ndarray
    variances: np.ndarray

    @staticmethod
    def joined(parts: list["Lags"]) -> "Lags":
        return Lags(*(np.concatenate([getattr(part, name) for part in parts]) if parts else np.zeros(0)
                      for name in ("windows", "lags", "variances")))


def window_lags(y: np.ndarray, b: np.ndarray, windows: np.ndarray, offset: float, reach: int, phat: bool,
                grid: Grid, cancelled: Callable[[], bool] | None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(windows, lags, sharpness): the lag of each of `windows` against b within `reach` of `offset`, to a fraction
    of a frame by a parabola through its peak, and how sharp that peak is (minus its second difference), for those
    whose peak isn't at the search's edge. Each is measured over `grid.gap` windows about it, as long as the
    shortest piece: a single window searched that far finds the song's beats and bars repeating within reach."""
    if not len(windows):
        return windows, np.zeros(0), np.zeros(0)
    whole = round(offset)
    length = min(grid.gap * grid.window, len(y))
    starts = np.clip(windows * grid.window - (length - grid.window) // 2, 0, len(y) - length)
    peaks, sides = [], []
    for first in range(0, len(windows), BATCH):
        chosen = starts[first:first + BATCH]
        magnitude = np.abs(correlations(y, b, chosen, length, whole, reach, (1.0 if phat else 0.0,), False,
                                        cancelled)[0])
        peak = np.argmax(magnitude, axis=1)
        rows = np.arange(len(chosen))
        peaks.append(peak)
        sides.append(np.stack([magnitude[rows, np.clip(peak + step, 0, 2 * reach)] for step in (-1, 0, 1)]))
    peak, (left, middle, right) = np.concatenate(peaks), np.concatenate(sides, axis=1)
    rows = np.flatnonzero((peak >= MARGIN) & (peak <= 2 * reach - MARGIN))
    left, middle, right = left[rows], middle[rows], right[rows]
    bend = left - 2 * middle + right
    rows, left, right, bend = rows[bend < 0], left[bend < 0], right[bend < 0], bend[bend < 0]
    fraction = np.clip(0.5 * (left - right) / bend, -0.5, 0.5)
    return windows[rows], whole - reach + peak[rows] + fraction, -bend


def lag_variances(sharpness: np.ndarray, noise: np.ndarray) -> np.ndarray:
    """Each window's lag variance, up to a common scale: the noise beside its peak over the peak's sharpness. Noise
    o in the mix moves a correlation peak by o's correlation slope over the peak's curvature, so its variance is
    the noise power over the curvature (after the Cramér–Rao bound for a delay)."""
    return noise / np.maximum(sharpness, np.finfo(float).tiny)


def _weights(lags: np.ndarray, variances: np.ndarray, reach: int) -> np.ndarray:
    """Each lag's weight, 1/variance at the scale the lags' own spread shows; 0 for gross errors (a wrong peak), more
    than OUTLIER of that spread from the running median of the lags within `reach` points, which keeps steps."""
    middle = np.array([np.median(lags[max(i - reach, 0):i + reach + 1]) for i in range(len(lags))])
    z = (lags - middle) / np.sqrt(variances)
    scale = max(1.4826 * float(np.median(np.abs(z))), LEAST_SIGMA)
    return np.where(np.abs(z) <= OUTLIER * scale, 1 / (variances * scale ** 2), 0.0)


def fine_cuts(measured: Lags, low: int, high: int, grid: Grid) -> list[tuple[int, float]]:
    """The runs of a piece's window lags between steps, as (first window, lag), the first from the piece's first
    window; none if there are no steps. They're found by optimal partitioning (Jackson et al.)
    of the lags into runs of one mean each, with Gaussian noise of each lag's variance (see _weights), each step
    paying the Bayesian information criterion's ln n and jump_prior of a frame. Steps are only allowed at windows
    low … high, `grid.gap` windows apart.

    If a straight line through all the lags explains them better than the steps do, they drift rather than step,
    and there are none: drift correction is what lines that up."""
    if len(measured.lags) < 3:
        return []
    weights = _weights(measured.lags, measured.variances, max(grid.gap // 2, 1))
    keep = weights > 0
    windows, lags, weights = measured.windows[keep], measured.lags[keep], weights[keep]
    count = len(lags)
    if count < 3:
        return []
    penalty = math.log(count) + jump_prior(1.0)
    w, wl, wll = (np.concatenate(([0.0], np.cumsum(values))) for values in (weights, weights * lags,
                                                                             weights * lags ** 2))

    def cost(starts: np.ndarray, end: int) -> np.ndarray:
        total = w[end] - w[starts]
        mean = (wl[end] - wl[starts]) ** 2 / np.where(total > 0, total, 1.0)
        return (wll[end] - wll[starts] - mean) / 2

    allowed = (windows >= low) & (windows <= high)
    best = np.full(count + 1, np.inf)
    best[0] = -penalty
    came = np.zeros(count + 1, dtype=np.int64)
    for end in range(1, count + 1):
        starts = np.arange(end)
        ok = (starts == 0) | allowed[np.minimum(starts, count - 1)]
        if end < count:
            ok &= allowed[end] & ((starts == 0) | (windows[end] - windows[np.minimum(starts, count - 1)] >= grid.gap))
        totals = np.where(ok, best[:end] + cost(starts, end) + penalty, np.inf)
        came[end] = int(np.argmin(totals))
        best[end] = totals[came[end]]
    steps = _steps(came, count)
    if not steps or _line_cost(windows, lags, weights) + math.log(count) / 2 <= best[count]:
        return []
    bounds = [0, *steps, count]
    return [(int(windows[first]), float(np.average(lags[first:end], weights=weights[first:end])))
            for first, end in zip(bounds, bounds[1:], strict=False)]


def _steps(came: np.ndarray, count: int) -> list[int]:
    steps, end = [], count
    while end > 0:
        end = int(came[end])
        if end > 0:
            steps.append(end)
    return steps[::-1]


def _line_cost(windows: np.ndarray, lags: np.ndarray, weights: np.ndarray) -> float:
    """The cost of the weighted least-squares line through the lags."""
    slope, intercept = np.polyfit(windows.astype(np.float64), lags, 1, w=np.sqrt(weights))
    return float(np.sum(weights * (lags - (slope * windows + intercept)) ** 2)) / 2


def drifts(measured: Lags, pieces: list[tuple[int, float]], grid: Grid) -> bool:
    """Whether the windows' lags drift rather than step, each piece given as (first window, offset): whether they
    slope within the pieces, all alike, and a straight line through them all explains them as well as the pieces
    so sloped do, both by the Bayesian information criterion. A staircase that stands for drift slopes on every
    tread; a stem with a cut has flat ones, however well a line would fit the few lags after it.

    Drift moves a lag by at most MOST_DRIFT of the time it takes, so a step bigger than that over the two pieces
    beside it is a cut whatever the others do, and then there's no drift. In a staircase that stands for drift, a
    piece's lags stay within the steps beside it of its offset: one further off (and BAND frames at least) is a
    gross error, a look-alike's peak, however many of those the piece has."""
    firsts = np.array([first for first, _ in pieces])
    offsets = np.array([offset for _, offset in pieces])
    lengths = np.diff(np.append(firsts, grid.count)) * grid.window
    jumps = np.abs(np.diff(offsets))
    if len(measured.lags) < 3 or (jumps > MOST_DRIFT * (lengths[:-1] + lengths[1:])).any():
        return False
    weights = _weights(measured.lags, measured.variances, max(grid.gap // 2, 1))
    keep = weights > 0
    windows, lags, weights = measured.windows[keep], measured.lags[keep], weights[keep]
    piece = np.searchsorted(firsts, windows, side="right") - 1
    beside = np.maximum(np.append(0.0, jumps), np.append(jumps, 0.0))
    near = np.abs(lags - offsets[piece]) <= np.maximum(beside[piece], BAND)
    windows, lags, weights, piece = windows[near], lags[near], weights[near], piece[near]
    if len(lags) < 3:
        return False
    totals = np.bincount(piece, weights, len(pieces))
    totals = np.where(totals > 0, totals, 1.0)
    own = (np.bincount(piece, weights * lags, len(pieces)) / totals)[piece]
    along = windows - (np.bincount(piece, weights * windows, len(pieces)) / totals)[piece]
    spread = float(np.sum(weights * along ** 2))
    slope = float(np.sum(weights * along * (lags - own))) / spread if spread > 0 else 0.0
    flat = float(np.sum(weights * (lags - own) ** 2)) / 2
    sloped = float(np.sum(weights * (lags - own - slope * along) ** 2)) / 2
    log_n, levels = math.log(len(lags)), np.count_nonzero(totals)
    # The sloped pieces have a level each, the cuts between them and the slope: 2·levels numbers to the line's 2.
    return sloped + log_n / 2 < flat and _line_cost(windows, lags, weights) + log_n <= sloped + levels * log_n
