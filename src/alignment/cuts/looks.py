"""Short looks: how well each window of the stem fits the mix where it is (see Looks)."""

from dataclasses import dataclass

import numpy as np

from alignment.cuts.limits import Grid
from alignment.cuts.placements import Placements
from alignment.fast_drift.windows import active_windows, energies

SMOOTH_BINS = 8   # bins a window's power spectrum is averaged over before its degrees of freedom are counted
FLOOR = 1e-12     # the least noise counted, as a share of the mix's power: exact copies leave none


@dataclass
class Looks:
    """For each window of the stem (rows) and offset measured (columns): `explained`, the energy of the mix that
    the window, at its least-squares gain in the polarity `sign`, takes away there (0 in the other polarity); and
    `noise`, the power per independent sample of what's left where the window fits best, from the windows near
    it, which a window's lag is weighed by (see fine.lag_variances)."""

    offsets: list[float]
    explained: np.ndarray   # (windows, offsets)
    stem: np.ndarray        # (windows,) the window's own energy
    noise: np.ndarray       # (windows,)
    dof: np.ndarray         # (windows,) independent samples in the window's residual
    active: np.ndarray      # (windows,) whether the window is loud enough to measure
    gain: float             # the stem's least-squares gain against the mix where it is


def _windows(frames: np.ndarray, grid: Grid) -> np.ndarray:
    return frames[:grid.count * grid.window].reshape(grid.count, grid.window, -1)


def _measure(placements: Placements, b: np.ndarray, offset: float, grid: Grid, sign: int):
    """(explained, mix energy, dots, stem energies) of every window at `offset`."""
    span = grid.count * grid.window
    z = _windows(placements.frames(offset, int(np.floor(offset)), int(np.floor(offset)) + span), grid)
    padded = np.zeros((span, b.shape[1]))
    low = int(np.floor(offset))
    first, last = max(low, 0), min(low + span, len(b))
    if first < last:
        padded[first - low:last - low] = b[first:last]
    m = _windows(padded, grid)
    dots = np.einsum("wfc,wfc->w", z, m)
    stem = np.einsum("wfc,wfc->w", z, z)
    explained = np.where(dots * sign > 0, dots ** 2 / np.where(stem > 0, stem, 1.0), 0.0)
    return explained, np.einsum("wfc,wfc->w", m, m), dots, stem, (z, m)


def _dof(residual: np.ndarray) -> np.ndarray:
    """Each window's independent samples: the effective number of its smoothed power spectrum's bins (the
    participation ratio (Σ P)²/Σ P²), twice over for a real signal. White noise gives its length."""
    power = (np.abs(np.fft.rfft(residual, axis=1)) ** 2).sum(axis=2)
    bins = power.shape[1] // SMOOTH_BINS * SMOOTH_BINS
    smooth = power[:, :bins].reshape(len(power), -1, SMOOTH_BINS).mean(axis=2)
    total, squares = smooth.sum(axis=1), (smooth ** 2).sum(axis=1)
    return np.where(squares > 0, 2 * total ** 2 / np.where(squares > 0, squares, 1.0) * SMOOTH_BINS, 1.0)


def measure(placements: Placements, b: np.ndarray, offsets: list[float], grid: Grid, sign: int) -> Looks:
    """The looks of the stem `placements` holds at each of `offsets`; the first is where it already is."""
    columns = [_measure(placements, b, offset, grid, sign) for offset in offsets]
    explained = np.stack([column[0] for column in columns], axis=1)
    left = np.stack([column[1] - column[0] for column in columns], axis=1)
    _, _, dots, stem, (z, m) = columns[0]
    active = np.zeros(grid.count, dtype=bool)
    active[active_windows(energies(placements.y, grid.window))[:grid.count]] = True
    gain = float(dots[active].sum() / stem[active].sum()) if stem[active].sum() > 0 else 0.0
    dof = _dof(m - gain * z)
    # Where a window explains nothing (off the mix's end, say), nothing is left either: that's no measure of noise.
    fitting = np.where(explained > 0, left, np.inf).min(axis=1)
    left_over = np.where(np.isfinite(fitting), fitting, left[:, 0])
    noise = _local(np.maximum(left_over, 0.0) / dof, active, grid.gap)
    floor = FLOOR * float(np.einsum("wfc,wfc->", m, m)) / max(grid.count * grid.window, 1)
    return Looks(list(offsets), explained, stem, np.maximum(noise, max(floor, np.finfo(float).tiny)), dof,
                 active, gain)


def _local(values: np.ndarray, active: np.ndarray, reach: int) -> np.ndarray:
    """Each window's value as the median over the active windows within `reach` of it, so that the noise a cut is
    weighed against is that near it, not the whole song's."""
    out = np.zeros_like(values)
    indices = np.flatnonzero(active)
    if not len(indices):
        return out
    for window in range(len(values)):
        low, high = np.searchsorted(indices, (window - reach, window + reach + 1))
        near = indices[low:high] if high > low else indices[[min(low, len(indices) - 1)]]
        out[window] = float(np.median(values[near]))
    return out
