"""Stage C of the fast drift search: the speed and lag that maximise every window's correlation at once."""

import math
from dataclasses import dataclass

import numpy as np

from alignment.drift.drift import speed_soxr
from alignment.fast_drift.lags import TOLERANCE_B, compose, weighted_line
from alignment.fast_drift.windows import QUALITY, active_windows, correlations, energies, window_size
from dsp.audio import Cancelled

WINDOW_C = 1 << 15    # frames per window of the joint maximisation, which tile the file's content
REACH_C = 48          # lags either side of the predicted one worked out for each window
TAPS = 16             # taps either side of the point of the interpolation kernel
KAISER = 8.0          # β of the interpolation kernel's Kaiser window
NEWTON_STEPS = 20     # most Newton steps of the joint maximisation
SCAN = 2.0            # frames either side of stage B's line, at both ends, scanned before Newton's method
SCAN_STEP = 0.25      # frames between the scan's points
STEP = 1e-3           # frames between the points of the finite differences


@dataclass
class _Joint:
    speed: float
    lag: float
    sign: int
    spread: float      # 3 σ of the line in frames, at the worse end of the content
    content: float     # the largest distance of x's content from the pivot, in x's frames
    converged: bool
    score: float       # the correlation there, comparable between lines (see maximise)


def _kernel(t: np.ndarray) -> np.ndarray:
    """A Kaiser-windowed sinc reaching TAPS either side, for interpolating between whole lags."""
    inside = np.abs(t) < TAPS
    ratio = np.where(inside, t / TAPS, 0.0)
    return np.where(inside, np.sinc(t) * np.i0(KAISER * np.sqrt(1 - ratio ** 2)) / np.i0(KAISER), 0.0)


_TAP_OFFSETS = np.arange(-TAPS + 1, TAPS + 1)


def _interpolate(r: np.ndarray, positions: np.ndarray) -> np.ndarray:
    """Row i of r (whole lags 0 … len − 1) at the fractional lag positions[i]."""
    base = np.floor(positions).astype(np.int64)
    index = base[:, None] + _TAP_OFFSETS[None, :]
    weights = _kernel(positions[:, None] - index)
    valid = (index >= 0) & (index < r.shape[1])
    values = np.take_along_axis(r, np.clip(index, 0, r.shape[1] - 1), axis=1)
    return np.sum(np.where(valid, values * weights, 0.0), axis=1)


def maximise(x, reference, phat, pivot, speed, lag, fit_slope, cancelled) -> _Joint | None:
    """The maximum of the summed window correlations near (speed, lag), with the speed fixed unless `fit_slope`
    (stage C), or None if x has no content."""
    z = x if speed == 1 else speed_soxr(x, speed, QUALITY, cancelled)
    # Only a slope needs windows: without one, a single window holding all of x correlates it as a whole, whose
    # peak short windows' sidelobes don't pull.
    window = window_size(len(z), WINDOW_C) if fit_slope else len(z)
    offset = lag + pivot - pivot / speed
    active = active_windows(energies(z, window))
    if not len(active):
        return None
    starts = active * window
    whole = round(offset)
    r, = correlations(z, reference, starts, window, whole, REACH_C, (1.0 if phat else 0.0,), True, cancelled)
    centres = (starts + window / 2).astype(np.float64)
    middle = float(len(z)) / 2
    scale = max(middle, 1.0)
    u = (centres - middle) / scale
    base = REACH_C + (offset - whole)
    limit = REACH_C - TAPS

    def value(a: float, b: float) -> float:
        return float(_interpolate(r, np.clip(base + a + b * u, 0, 2 * REACH_C)).sum())

    grid = np.arange(-SCAN, SCAN + SCAN_STEP / 2, SCAN_STEP)
    if fit_slope:  # b is the line's change at the ends of z, a at its middle
        points = [(float(a), float(b)) for a in grid for b in grid]
    else:
        points = [(float(a), 0.0) for a in grid]
    values = [value(*point) for point in points]
    best = int(np.argmax(np.abs(values)))  # the sign is the peak's: a start beside it may sit on a sidelobe
    a, b = points[best]
    sign = 1 if values[best] >= 0 else -1
    r *= sign
    converged = False
    h = STEP
    for _ in range(NEWTON_STEPS):
        if cancelled and cancelled():
            raise Cancelled
        f0 = value(a, b)
        fa1, fa0 = value(a + h, b), value(a - h, b)
        ga, haa = (fa1 - fa0) / (2 * h), (fa1 - 2 * f0 + fa0) / h ** 2
        if fit_slope:
            fb1, fb0 = value(a, b + h), value(a, b - h)
            gb, hbb = (fb1 - fb0) / (2 * h), (fb1 - 2 * f0 + fb0) / h ** 2
            hab = (value(a + h, b + h) - fa1 - fb1 + 2 * f0 - fa0 - fb0 + value(a - h, b - h)) / (2 * h ** 2)
            hessian = np.array([[haa, hab], [hab, hbb]])
            gradient = np.array([ga, gb])
            if (np.linalg.eigvalsh(hessian) < 0).all():
                step = -np.linalg.solve(hessian, gradient)
            else:
                step = 0.25 * gradient / max(float(np.abs(gradient).max()), 1e-300)
        else:
            step = np.array([-ga / haa if haa < 0 else 0.25 * math.copysign(1.0, ga), 0.0])
        step = np.clip(step, -1.0, 1.0)
        new_a, new_b = a + float(step[0]), b + float(step[1])
        for _ in range(30):  # halve a step that doesn't climb
            if value(new_a, new_b) >= f0:
                break
            new_a, new_b = (a + new_a) / 2, (b + new_b) / 2
        if abs(new_a) + abs(new_b) > limit:
            break
        done = abs(new_a - a) < 1e-6 and abs(new_b - b) < 1e-6
        a, b = new_a, new_b
        converged = done or _ == NEWTON_STEPS - 1
        if done:
            break
    spread = _spread(r, u, base, a, b) if fit_slope else 0.0
    low, high = float(starts.min()) * speed, float(starts.max() + window) * speed
    content = max(abs(low - pivot), abs(high - pivot))
    new_speed, new_lag = compose(speed, pivot, offset + a - b * middle / scale, b / scale)
    # The summed correlation, which with `phat` is already GCC-PHAT's peak height, and otherwise is scaled to the
    # windows' energy (the exhaustive search's J, but for the reference's energy, which is the same for every line).
    score = float(_interpolate(r, np.clip(base + a + b * u, 0, 2 * REACH_C)).sum())
    if not phat:
        score /= math.sqrt(float(energies(z, window)[active].sum()))
    return _Joint(new_speed if fit_slope else speed, new_lag, sign, spread, content, converged, score)


def _spread(r, u, base, a, b) -> float:
    """Three standard deviations, in frames at the worse end of the content, of the line through each window's own
    peak of r near the fitted line, weighted by the peaks' sharpness: how far the windows let the line be
    trusted."""
    positions = base + a + b * u
    peaks = positions.copy()
    h = STEP
    for _ in range(6):
        f1 = _interpolate(r, np.clip(peaks + h, 0, 2 * REACH_C))
        f0 = _interpolate(r, np.clip(peaks, 0, 2 * REACH_C))
        fm = _interpolate(r, np.clip(peaks - h, 0, 2 * REACH_C))
        slope, bend = (f1 - fm) / (2 * h), (f1 - 2 * f0 + fm) / h ** 2
        peaks = peaks + np.clip(np.where(bend < 0, -slope / np.where(bend < 0, bend, -1.0), 0.0), -0.5, 0.5)
    weights = np.maximum(-bend, 0.0)
    good = (weights > 0) & (np.abs(peaks - positions) < TOLERANCE_B)
    if good.sum() < 3 or np.ptp(u[good]) == 0:
        return math.inf
    w, uu = weights[good] / float(weights[good].mean()), u[good]
    offset, slope = weighted_line(uu, peaks[good], w)
    residual = peaks[good] - (offset + slope * uu)
    sigma2 = float(w @ residual ** 2) / (len(w) - 2)
    design = np.stack((np.ones_like(uu), uu), axis=1)
    covariance = np.linalg.inv(design.T @ (design * w[:, None])) * sigma2
    ends = np.array([float(u.min()), float(u.max())])  # the line's error is largest at an end of the content
    variance = covariance[0, 0] + 2 * ends * covariance[0, 1] + ends ** 2 * covariance[1, 1]
    return 3 * math.sqrt(max(float(variance.max()), 0.0))
