"""Stage A of the fast drift search: candidate speeds and lags from correlating band envelopes."""

import math

import numpy as np

from alignment.drift.geometry import MAX_DRIFT
from alignment.fast_drift.windows import whiten
from dsp.audio import Cancelled
from dsp.parallel import parallel
from dsp.resampler import fast_length

HOP = 256             # frames per envelope frame of the fine envelope search
COARSE = 8            # envelope frames of the fine search per frame of the coarse one
SMOOTH = 64           # envelope frames either side of the moving average taken off each band's envelope
BAND_EDGES = (1, 2, 4, 8, 16, 32, 64, 128, 256, 2 * HOP + 1)  # octave bands, in bins of a 4·HOP-frame transform
GRID = 4              # coarse speeds per coarse frame of drift at x's far end
SHORTEST = 64         # envelope frames a file needs for the envelope search; shorter ones start from _lag_only
CANDIDATES = 8        # envelope peaks passed on to the windowed lags, which decide between them
RUNNER_UP = 0.15      # a peak counts as a candidate if it's at least this fraction of the best
WHITEN_A = 0.7        # partial whitening of the coarse envelope correlation: timing counts more than loudness
SEPARATE = 4          # coarse frames of lag, or GRID·SEPARATE speeds, apart that two peaks must be to differ


def _band_power(v: np.ndarray, cancelled) -> np.ndarray:
    """Power in each band of BAND_EDGES, summed over channels, of Hann-windowed frames of 4·HOP frames centred on
    v's frames 0, HOP, 2·HOP, …: (frames, bands)."""
    frames, channels = v.shape
    count = frames // HOP + 1
    length = 4 * HOP
    padded = np.zeros((count * HOP + length, channels))
    padded[2 * HOP:2 * HOP + frames] = v
    window = np.hanning(length + 2)[1:-1]
    edges = np.array(BAND_EDGES[:-1])
    out = np.zeros((count, len(BAND_EDGES) - 1))

    def task(bounds: tuple) -> None:
        if cancelled and cancelled():
            raise Cancelled
        first, last = bounds
        for channel in range(channels):
            view = np.lib.stride_tricks.sliding_window_view(padded[first * HOP:(last - 1) * HOP + length, channel],
                                                            length)[::HOP]
            spectrum = np.fft.rfft(view * window, axis=1)
            power = spectrum.real ** 2 + spectrum.imag ** 2
            out[first:last] += np.add.reduceat(power, edges, axis=1)

    parallel(task, [(i, min(i + 2048, count)) for i in range(0, count, 2048)])
    return out


def _features(power: np.ndarray, smooth: int, per_band: bool) -> np.ndarray:
    """Envelopes to correlate: cube roots of the power with a moving average over 2·smooth + 1 frames taken off,
    scaled to unit RMS per band (`per_band`) or over all bands together."""
    level = np.cbrt(power)
    sums = np.cumsum(np.vstack((np.zeros((1, level.shape[1])), level)), axis=0)
    index = np.arange(len(level))
    low, high = np.maximum(index - smooth, 0), np.minimum(index + smooth + 1, len(level))
    feature = level - (sums[high] - sums[low]) / (high - low)[:, None]
    if per_band:
        rms = np.sqrt(np.mean(feature ** 2, axis=0))
        return feature / np.where(rms > 0, rms, 1.0)
    rms = math.sqrt(float(np.mean(feature ** 2)))
    return feature / rms if rms > 0 else feature


def _stretch(feature: np.ndarray, hop: int, pivot: int, speed: float, count: int) -> np.ndarray:
    """x's envelopes `feature` (frame u centred on x's frame u·hop) as they'd be with x played at `speed` about
    `pivot`: frame v of the result is centred where x's frame pivot + speed·(v·hop − pivot) lands."""
    u = (pivot + speed * (np.arange(count) * hop - pivot)) / hop
    out = np.empty((count, feature.shape[1]))
    positions = np.arange(len(feature))
    for band in range(feature.shape[1]):
        out[:, band] = np.interp(u, positions, feature[:, band], left=0.0, right=0.0)
    return out


def _parabola(left: float, middle: float, right: float) -> float:
    """Where the parabola through (−1, left), (0, middle), (1, right) peaks, within ±½."""
    bend = left - 2 * middle + right
    if not (bend < 0 and math.isfinite(bend)):
        return 0.0
    return min(max(0.5 * (left - right) / bend, -0.5), 0.5)


def envelope_search(x, reference, pivot, cancelled) -> list[tuple[float, float]] | None:
    """Candidate (speed, lag)s, best first, from correlating band envelopes over speeds and lags (stage A), or None
    if either file is too short for it."""
    frames = len(x)
    if frames // HOP < SHORTEST or len(reference) // HOP < SHORTEST:
        return None
    x_power, b_power = _band_power(x, cancelled), _band_power(reference, cancelled)
    # Coarse: every lag, over a grid of speeds GRID to a coarse frame of drift at x's far end.
    hop = HOP * COARSE

    def coarse(power):
        count = len(power) // COARSE
        return power[:count * COARSE].reshape(count, COARSE, -1).sum(axis=1)

    x_feature = _features(coarse(x_power), SMOOTH // COARSE, False)
    b_feature = _features(coarse(b_power), SMOOTH // COARSE, True)
    edge = max(pivot, frames - 1 - pivot, 1)
    step = hop / edge / GRID
    count = math.ceil(MAX_DRIFT / step)
    speeds = 1 + step * np.arange(-count, count + 1)
    speeds = speeds[np.abs(speeds - 1) <= MAX_DRIFT * (1 + 1e-9)]
    stretched = math.ceil(frames / hop / (1 - MAX_DRIFT)) + 1
    size = fast_length(stretched + len(b_feature) - 1)
    b_spectra = np.fft.rfft(b_feature, size, axis=0)

    def correlate(speed: float) -> np.ndarray:
        s = _stretch(x_feature, hop, pivot, speed, stretched)
        spectrum = np.sum(b_spectra * np.conj(np.fft.rfft(s, size, axis=0)), axis=1)
        r = np.fft.irfft(whiten(spectrum, np.abs(spectrum), WHITEN_A), size)
        return np.concatenate((r[size - stretched + 1:], r[:len(b_feature)]))  # lag −(stretched − 1) first

    def correlations(speed: float) -> np.ndarray:
        if cancelled and cancelled():
            raise Cancelled
        return correlate(speed)

    table = np.array(parallel(correlations, speeds.tolist()))  # (speeds, lags)
    if not table.max() > 0:
        return None
    best = float(table.max())
    left = table.copy()  # the peaks not yet taken
    peaks = []
    while len(peaks) < CANDIDATES:
        i, peak = np.unravel_index(int(np.argmax(left)), left.shape)
        if not left[i, peak] >= RUNNER_UP * best:
            break
        centre = float(speeds[i])
        if 0 < i < len(speeds) - 1:
            centre += step * _parabola(*table[i - 1:i + 2, peak])
        peaks.append((centre, (peak - (stretched - 1)) * hop))
        near = GRID * SEPARATE
        left[max(i - near, 0):i + near + 1, max(peak - SEPARATE, 0):peak + SEPARATE + 1] = -np.inf
    del table, left
    x_feature = _features(x_power, SMOOTH, False)
    b_feature = _features(b_power, SMOOTH, True)
    return [_fine(x_feature, b_feature, pivot, edge, step, centre, coarse_lag, cancelled)
            for centre, coarse_lag in peaks]


def _fine(x_feature, b_feature, pivot, edge, step, centre, coarse_lag, cancelled) -> tuple[float, float]:
    """(speed, lag) at the best of speeds and lags near a coarse peak, at the full envelope rate."""
    fine_step = HOP / edge / 2
    count = math.ceil(1.5 * step / fine_step)
    fine_speeds = centre + fine_step * np.arange(-count, count + 1)
    reach = math.ceil(1.5 * COARSE) + 2
    lags = round(coarse_lag / HOP) + np.arange(-reach, reach + 1)
    stretched = math.ceil((pivot + edge + 1) / HOP / (1 - MAX_DRIFT)) + 1
    pad = stretched + int(np.abs(lags).max())
    padded = np.zeros((pad + len(b_feature) + pad, b_feature.shape[1]))
    padded[pad:pad + len(b_feature)] = b_feature

    def row(speed: float) -> np.ndarray:
        if cancelled and cancelled():
            raise Cancelled
        s = _stretch(x_feature, HOP, pivot, speed, stretched).ravel()
        return np.array([s @ padded[pad + lag:pad + lag + stretched].ravel() for lag in lags.tolist()])

    table = np.array(parallel(row, fine_speeds.tolist()))
    r, c = np.unravel_index(int(np.argmax(table)), table.shape)
    speed = float(fine_speeds[r])
    if 0 < r < len(fine_speeds) - 1:
        speed += fine_step * _parabola(*table[r - 1:r + 2, c])
    lag = float(lags[c])
    if 0 < c < len(lags) - 1:
        lag += _parabola(*table[r, c - 1:c + 2])
    return speed, lag * HOP
