"""Where exactly a cut is, once it's known to be there (see locate)."""

import numpy as np

from alignment.cuts.placements import Placements

TIES = 1e-12  # of the costs' scale: positions whose cost is this close to the least are tied
ORDER = 16    # of the whitening filter


def locate(placements: Placements, b: np.ndarray, before: float, after: float, low: int, high: int,
           gain: float) -> int:
    """The mix frame, from low to high, at which the piece at offset `before` ends: the least-squares changepoint,
    where switching to the piece at offset `after` leaves the least residual energy, with the stem at `gain`.

    A piece moved earlier (stem audio removed) starts where the one before ends. One moved later by g frames
    (silence added) starts g frames after, rounded, with silence between. Where the cost is flat, in silence,
    the middle of the tied positions is taken, so that the answer doesn't depend on rounding.

    The residual is whitened first (see _whitener): least squares is the most likely place only if what's left is
    white, and a mix's other parts are mostly low, where a short jump changes least. The filter is run both ways
    and the costs added, so that its reach into the frames after a switch doesn't move it."""
    silence = max(0, round(after - before))
    span = high - low + 1 + silence
    mix = np.zeros((span, b.shape[1]))
    first, last = max(low, 0), min(low + span, len(b))
    if first < last:
        mix[first - low:last - low] = b[first:last]
    one, other = (gain * placements.frames(offset, low, low + span) for offset in (before, after))
    middle = (high - low) // 2
    whitener = _whitener(np.concatenate(((mix - one)[:middle], (mix - other)[middle + silence:])))
    cost = sum(_cost(*(_filtered(x, whitener, backward) for x in (mix, one, other)), high - low + 1, silence)
               for backward in (False, True))
    least = float(cost.min())
    tied = np.flatnonzero(cost <= least + TIES * max(float(np.abs(cost).max()), 1e-300))
    return low + int(tied[len(tied) // 2])


def _whitener(residual: np.ndarray) -> np.ndarray:
    """The prediction-error filter of order ORDER that whitens `residual`, from its autocorrelation summed over
    channels, by the Levinson–Durbin recursion: [1] if it's silent."""
    r = np.array([float(np.sum(residual[:len(residual) - lag] * residual[lag:])) for lag in range(ORDER + 1)])
    if not r[0] > 0:
        return np.ones(1)
    r[0] *= 1 + 1e-9  # a little white noise, so that the recursion stays stable
    a, error = np.zeros(ORDER + 1), r[0]
    a[0] = 1.0
    for i in range(1, ORDER + 1):
        k = -float(np.dot(a[:i], r[i:0:-1])) / error
        a[1:i + 1] = a[1:i + 1] + k * a[i - 1::-1]
        error *= 1 - k * k
        if error <= 0:
            break
    return a


def _cost(mix: np.ndarray, one: np.ndarray, other: np.ndarray, count: int, silence: int) -> np.ndarray:
    """The residual energy of switching from `one` to `other` at each of the first `count` frames, with `silence`
    frames of nothing between."""
    a = np.concatenate(([0.0], np.cumsum(np.sum((mix - one) ** 2, axis=1))))
    m = np.concatenate(([0.0], np.cumsum(np.sum(mix ** 2, axis=1))))
    c = np.concatenate(([0.0], np.cumsum(np.sum((mix - other) ** 2, axis=1))))
    t = np.arange(count)
    return a[t] + m[t + silence] - m[t] + c[-1] - c[t + silence]


def _filtered(x: np.ndarray, a: np.ndarray, backward: bool) -> np.ndarray:
    """x through the filter `a`, or through it backwards in time."""
    if backward:
        return _filtered(x[::-1], a, False)[::-1]
    return np.stack([np.convolve(x[:, channel], a)[:len(x)] for channel in range(x.shape[1])], axis=1)
