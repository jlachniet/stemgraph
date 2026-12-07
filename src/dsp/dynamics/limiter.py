"""The processing Match Dynamics gives audio: a drive, a lookahead limiter and a clipper. No Qt.

The limiter works out its whole gain curve with array operations instead of a loop over samples: a sliding maximum
for the lookahead, a running maximum for the release (see _release), and a moving average for the attack. It works
on the level of each frame, that of its louder channel, so both channels get the same gain.
"""

from dataclasses import dataclass

import numpy as np

LOOKAHEAD = 0.0015  # in seconds: how far ahead the limiter starts turning down for a peak
RELEASE = 0.08  # in seconds: the time constant over which its gain reduction dies away
FLOOR = 1e-12  # a level standing in for silence, so its logarithm is finite


@dataclass(frozen=True)
class Chain:
    drive_db: float  # the gain before the limiter
    ceiling_db: float  # the clipper's level: nothing comes out louder
    headroom_db: float  # how far above the ceiling the limiter sits; the clipper takes peaks the rest of the way


def levels_db(x: np.ndarray) -> np.ndarray:
    """The level of each frame of (frames, channels) audio, in dB: that of its louder channel."""
    return 20 * np.log10(np.maximum(np.abs(x).max(axis=1), FLOOR))


def sliding_max(v: np.ndarray, width: int) -> np.ndarray:
    """The maximum of v[n:n + width] for each n, cut short at the end of v."""
    out = v.copy()
    span = 1
    while span < width:
        step = min(span, width - span)
        out[:-step] = np.maximum(out[:-step], out[step:])
        span += step
    return out


def _release(reduction: np.ndarray, rate: float) -> np.ndarray:
    """The gain reduction (in dB, ≥ 0) held at each of its peaks and dying away exponentially after it:
    out[n] = max(reduction[n], out[n − 1]·a). In logarithms, that recurrence is a running maximum once each term is
    tilted by its sample's share of the decay, which undoes afterwards."""
    tilt = np.arange(len(reduction)) / (RELEASE * rate)
    with np.errstate(divide="ignore"):
        logs = np.log(reduction)
    return np.exp(np.maximum.accumulate(logs + tilt) - tilt)


def _moving_average(v: np.ndarray, width: int) -> np.ndarray:
    """The mean of v[n − width + 1:n + 1] for each n, taking v to start with width − 1 more copies of v[0]."""
    padded = np.concatenate((np.full(width - 1, v[0]), v))
    sums = np.concatenate(([0.0], np.cumsum(padded)))
    return (sums[width:] - sums[:-width]) / width


def gain_reduction(levels: np.ndarray, threshold_db: float, rate: float) -> np.ndarray:
    """How much, in dB, a limiter at `threshold_db` turns down each frame of audio whose levels (see levels_db) are
    `levels`. Turned down by it, no frame is louder than the threshold: each window the attack averages over lies
    within the lookahead of any peak in it, so it averages reductions that are all at least that peak's."""
    if not len(levels):
        return np.zeros(0)
    width = max(1, round(LOOKAHEAD * rate))
    needed = np.maximum(levels - threshold_db, 0.0)
    return _moving_average(_release(sliding_max(needed, width), rate), width)


def gain_db(levels: np.ndarray, chain: Chain, rate: float) -> np.ndarray:
    """The gain, in dB, that the chain's drive and limiter give each frame of audio whose levels are `levels`."""
    threshold_db = chain.ceiling_db + chain.headroom_db
    return chain.drive_db - gain_reduction(levels + chain.drive_db, threshold_db, rate)


def output_levels(levels: np.ndarray, chain: Chain, rate: float) -> np.ndarray:
    """The levels of what the chain makes of audio whose levels are `levels`: what `run` would give, worked out
    from the levels alone."""
    return np.minimum(levels + gain_db(levels, chain, rate), chain.ceiling_db)


def run(x: np.ndarray, chain: Chain, rate: int) -> np.ndarray:
    """(frames, channels) audio `x` through `chain`: driven, limited and clipped. `x` is left alone."""
    y = x * 10 ** (gain_db(levels_db(x), chain, rate) / 20)[:, None]
    ceiling = 10 ** (chain.ceiling_db / 20)
    return np.clip(y, -ceiling, ceiling, out=y)
