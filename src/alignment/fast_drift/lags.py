"""Stage B of the fast drift search: the lags of many short windows, and the line through them that most agree with."""

from dataclasses import dataclass

import numpy as np

from alignment.drift.drift import speed_soxr
from alignment.fast_drift.windows import QUALITY, active_windows, correlations, energies, window_size

WINDOW_B = 1 << 15    # frames per window of the windowed lags
WINDOWS_B = 128       # windows whose lags are measured, at most
REACH_B = 4096        # frames either side of the envelope search's lag that a window's lag is searched over
MARGIN_B = 32         # a peak this near either end of its search isn't counted: there's no peak there
BETAS_B = (0.6, 1.0)  # partial whitenings of the windowed lags (see correlations): the line with more support wins
TOLERANCE_B = 1.0     # frames from the line within which a window's lag agrees with it
LEAST_INLIERS = 4     # windows that must agree with the line
LEAST_SHARE = 0.25    # share of the measured windows' weight that must agree with the line
CONTENDER = 0.25      # a different line with at least this fraction of the best one's agreeing windows contends
SAME = 4.0            # frames within which two lines land x's content for them to count as the same


@dataclass
class _Line:
    speed: float
    lag: float
    share: float       # the share of the measured windows' weight that agrees with the line
    inliers: int       # how many windows agree with it
    content: float     # the largest distance of x's measured content from the pivot, in x's frames
    rival: "_Line | None" = None  # the line most of the windows that disagree agree on


def same(one, other) -> bool:
    """Whether two lines (_Line or _Joint) land x's content within SAME frames of each other."""
    content = max(one.content, other.content)
    return abs(one.lag - other.lag) + abs(1 / one.speed - 1 / other.speed) * content <= SAME


def _pick(active: np.ndarray, most: int) -> np.ndarray:
    """At most `most` of the sorted `active`, spread evenly over them."""
    if len(active) <= most:
        return active
    return active[np.unique(np.round(np.linspace(0, len(active) - 1, most)).astype(np.int64))]


def _ransac(positions: np.ndarray, lags: np.ndarray, weights: np.ndarray, centre: float,
            reach: float) -> tuple[float, float, np.ndarray]:
    """(offset, slope, inliers) of the line lag = offset + slope·position that the most weight agrees with, within
    TOLERANCE_B, from every pair of points whose line stays within `reach` of `centre` over the points, refined by
    weighted least squares over the points that agree."""
    count = len(positions)
    if count < 2:
        return float(lags[0]), 0.0, np.ones(count, dtype=bool)
    i, j = np.triu_indices(count, 1)
    keep = positions[i] != positions[j]
    i, j = i[keep], j[keep]
    slopes = (lags[j] - lags[i]) / (positions[j] - positions[i])
    offsets = lags[i] - slopes * positions[i]
    low, high = float(positions.min()), float(positions.max())
    inside = (np.abs(offsets + slopes * low - centre) <= reach) & (np.abs(offsets + slopes * high - centre) <= reach)
    slopes, offsets = slopes[inside], offsets[inside]
    if not len(slopes):
        return float(np.median(lags)), 0.0, np.zeros(count, dtype=bool)
    agree = np.abs(lags[None, :] - (offsets[:, None] + slopes[:, None] * positions[None, :])) <= TOLERANCE_B
    best = int(np.argmax(agree.astype(np.float64) @ weights))
    inliers = agree[best]
    offset, slope = float(offsets[best]), float(slopes[best])
    for _ in range(3):
        if inliers.sum() < 2:
            break
        offset, slope = weighted_line(positions[inliers], lags[inliers], weights[inliers])
        inliers = np.abs(lags - (offset + slope * positions)) <= TOLERANCE_B
    return offset, slope, inliers


def weighted_line(positions, values, weights) -> tuple[float, float]:
    """(offset, slope) of the weighted least-squares line through the points."""
    total = float(weights.sum())
    mean_p = float(weights @ positions) / total
    mean_v = float(weights @ values) / total
    spread = float(weights @ (positions - mean_p) ** 2)
    slope = float(weights @ ((positions - mean_p) * (values - mean_v))) / spread if spread > 0 else 0.0
    return mean_v - slope * mean_p, slope


def _windowed_lags(x, reference, pivot, speed, lag, cancelled) -> _Line | None:
    """A line through the lags of windows of x played at `speed` (stage B), or None if there's nothing to
    measure: of the whitenings in BETAS_B, the one more windows agree on."""
    z = x if speed == 1 else speed_soxr(x, speed, QUALITY, cancelled)
    window = window_size(len(z), WINDOW_B)
    # z's frame j is x's frame speed·j, which lands at pivot + lag + (speed·j − pivot)/speed = j + offset.
    offset = lag + pivot - pivot / speed
    active = active_windows(energies(z, window))
    if not len(active):
        return None
    starts = _pick(active, WINDOWS_B) * window
    whole = round(offset)
    centres = (starts + window / 2).astype(np.float64)
    scale = max(float(len(z)), 1.0)
    low, high = float(starts.min()) * speed, float(starts.max() + window) * speed
    content = max(abs(low - pivot), abs(high - pivot))
    def fit(lags, weights, total) -> tuple[_Line, np.ndarray]:
        line_offset, slope, inliers = _ransac(centres[keep] / scale, lags, weights, float(whole), REACH_B - MARGIN_B)
        line_speed, line_lag = compose(speed, pivot, line_offset, slope / scale)
        return _Line(line_speed, line_lag, float(weights[inliers].sum()) / total, int(inliers.sum()), content), inliers

    best = None
    for r in correlations(z, reference, starts, window, whole, REACH_B, BETAS_B, False, cancelled):
        lags, weights = _peaks(r, whole)
        keep = weights > 0
        if keep.sum() < 2:
            continue
        lags, weights = lags[keep], weights[keep]
        total = float(weights.sum())
        line, inliers = fit(lags, weights, total)
        rest = ~inliers
        if rest.sum() >= 2:
            keep[np.flatnonzero(keep)[inliers]] = False
            line.rival = fit(lags[rest], weights[rest], total)[0]
        if best is None or line.inliers > best.inliers:
            best = line
    return best


def windowed_lags_twice(x, reference, pivot, speed, lag, cancelled) -> _Line | None:
    """_windowed_lags, again at its own line's speed if the first speed was far enough off to smear a window by more
    than half a frame (where the envelopes have little to go on, as in noise)."""
    line = _windowed_lags(x, reference, pivot, speed, lag, cancelled)
    if line is None or abs(line.speed / speed - 1) * window_size(len(x), WINDOW_B) <= 0.5:
        return line
    again = _windowed_lags(x, reference, pivot, line.speed, line.lag, cancelled)
    return again if again is not None and again.inliers >= line.inliers else line


def _peaks(r: np.ndarray, whole: int) -> tuple[np.ndarray, np.ndarray]:
    """(lags, weights): each window's peak of |r| (lags whole − REACH_B …), to a fraction of a frame by a
    parabola, and its sharpness; weight 0 if it's within MARGIN_B of an end of the search."""
    magnitude = np.abs(r)
    peak = np.argmax(magnitude, axis=1)
    rows = np.arange(len(r))
    inner = (peak >= MARGIN_B) & (peak <= 2 * REACH_B - MARGIN_B)
    left = magnitude[rows, np.maximum(peak - 1, 0)]
    middle = magnitude[rows, peak]
    right = magnitude[rows, np.minimum(peak + 1, 2 * REACH_B)]
    bend = left - 2 * middle + right
    fraction = np.where(inner & (bend < 0), 0.5 * (left - right) / np.where(bend < 0, bend, -1.0), 0.0)
    return whole - REACH_B + peak + np.clip(fraction, -0.5, 0.5), np.where(inner, np.maximum(-bend, 0.0), 0.0)


def compose(speed: float, pivot: int, offset: float, slope: float) -> tuple[float, float]:
    """(speed, lag) about `pivot` for x played at `speed` from frame 0 (z[j] = x(speed·j)) whose frame j lands at
    j + offset + slope·j: x's frame k lands at k·(1 + slope)/speed + offset."""
    factor = (1 + slope) / speed
    return 1 / factor, pivot * factor + offset - pivot
