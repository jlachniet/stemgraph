"""Fast clock-drift alignment: the speed and lag that line a file up with a reference, found in seconds by estimating
and checking rather than by drift.find_speed_and_offset's exhaustive search (see find_speed_and_offset_fast)."""

import math
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from audio import Cancelled, _fast_length, _parallel
from drift import MAX_DRIFT, drift_geometry, speed_soxr, warped_length

# A: envelopes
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
# B: windowed lags
WINDOW_B = 1 << 15    # frames per window of the windowed lags
WINDOWS_B = 128       # windows whose lags are measured, at most
REACH_B = 4096        # frames either side of the envelope search's lag that a window's lag is searched over
MARGIN_B = 32         # a peak this near either end of its search isn't counted: there's no peak there
BETAS_B = (0.6, 1.0)  # partial whitenings of the windowed lags (see _correlations): the line with more support wins
TOLERANCE_B = 1.0     # frames from the line within which a window's lag agrees with it
LEAST_INLIERS = 4     # windows that must agree with the line
LEAST_SHARE = 0.25    # share of the measured windows' weight that must agree with the line
CONTENDER = 0.25      # a different line with at least this fraction of the best one's agreeing windows contends
SAME = 4.0            # frames within which two lines land x's content for them to count as the same
# C: joint maximisation
WINDOW_C = 1 << 15    # frames per window of the joint maximisation, which tile the file's content
REACH_C = 48          # lags either side of the predicted one worked out for each window
TAPS = 16             # taps either side of the point of the interpolation kernel
KAISER = 8.0          # β of the interpolation kernel's Kaiser window
NEWTON_STEPS = 20     # most Newton steps of the joint maximisation
SCAN = 2.0            # frames either side of stage B's line, at both ends, scanned before Newton's method
SCAN_STEP = 0.25      # frames between the scan's points
STEP = 1e-3           # frames between the points of the finite differences
# D: decisions
DOUBT = 0.3           # radians of 3-σ uncertainty at the content's RMS frequency above which the drift isn't trusted
WIDEST = 1.5          # a speed further from 1 than this many times MAX_DRIFT isn't trusted
MARGIN = 0.1          # a contender whose correlation is within this share of the best's makes it ambiguous
# Shared
TAPER = (0.7, 0.8)    # fractions of the Nyquist frequency over which the windowed correlations' weight falls to 0
ACTIVE = 1e-3         # a window is active if its energy is at least this fraction of the loud windows' (−30 dB)
LOUD = 90             # the percentile of window energies that counts as loud
BATCH = 16            # windows transformed together
QUALITY = "HQ"        # soxr's preset for the changes of speed the estimate works on


def find_speed_and_offset_fast(x: np.ndarray, reference: np.ndarray, phat: bool,
                               cancelled: Callable[[], bool] | None = None) -> tuple[float, float, int, bool]:
    """(speed, lag, sign, confident), as drift.find_speed_and_offset's (speed, lag, sign) about the same pivot, so
    that drift.warp applies them; `confident` is False if the drift couldn't be measured, and then the speed is 1
    and the lag is the best one at speed 1.

    Rather than proving the best speed, this estimates it in stages, each narrowing what the next searches, and
    then maximises the correlation near the estimate, after the multi-stage estimate-and-resample scheme of
    Schmalenstroeer et al. and the correlation maximisation of Wang & Doclo:

    A. Band envelopes of both files, which hardly change within a few milliseconds of drift, are correlated over
       a grid of speeds and every lag, coarsely (partly whitened, so that timing counts more than loudness) and
       then finely. This looks at the song as a whole; its best few peaks, which include repeated sections, go on
       to B and C, which decide between them.
    B. x, played at a candidate's speed by soxr, is cut into windows whose lags against the reference are
       measured near the predicted ones, with partial whitening (Donohue et al.'s PHAT-β). A line through the lags
       that agree, by random sample consensus (RANSAC) over every pair, gives a better speed, measured again at
       that speed if the first was far enough off to smear a window. The line most windows agree on wins; too few
       agreeing windows means the drift can't be measured.
    C. x, played at that speed, is tiled with windows, and the sum of their correlations at lags along a line,
       interpolated between whole lags, is maximised over the line's offset and slope: a scan of a few frames
       around B's line, which steps past the correlation's nearby side peaks, then Newton's method. With
       `phat` each window's cross-spectrum is divided by the sum of all their magnitudes, which where the windows
       line up is find_offset's GCC-PHAT of the whole file; otherwise this is the plain correlation of the warped
       x with the reference that the exhaustive search maximises, taken piecewise. Other lines that many windows
       agree on (repeated sections) are maximised too, and the highest sum wins; one within MARGIN of it means
       it can't be told.
    D. If the uncertainty, as a phase at the content's RMS frequency, is above DOUBT, the drift isn't trusted.
       Otherwise C's speed and lag are the answer as found, even where the drift is tiny: neither is rounded to
       speed 1 or a whole lag.

    Where the drift can't be measured, the speed is 1 and the lag the best at speed 1, from the correlation of x as
    a whole.

    Raises Cancelled if `cancelled` returns True while it runs.
    """
    return _estimate(x, reference, phat, cancelled)[:4]


def longest_aligned(frames: int, reference_frames: int) -> int:
    """The longest drift.warp's output can be at a speed and lag find_speed_and_offset_fast finds for x of `frames`
    frames against a reference of `reference_frames`.

    Unlike the exhaustive search's, this isn't guaranteed by construction: it follows from how far each stage can
    move x's first frame from where the last one put it. Stage A's candidates have x overlapping the reference, to
    within the fine search's reach and an envelope frame either side, at a speed within MAX_DRIFT. Stage B, run
    twice, moves each window's lag at most REACH_B, and its line, carried from the windows to x's start at a speed
    within WIDEST·MAX_DRIFT of 1, up to (1 + WIDEST)·MAX_DRIFT·frames more each time. Stage C moves it at most
    REACH_C. The pivot moves x's first frame at most MAX_DRIFT·frames either way. At speed 1, _lag_only's lag
    overlaps the reference and C moves it at most REACH_C."""
    envelope = (COARSE + math.ceil(1.5 * COARSE) + 4) * HOP
    lines = 2 * (REACH_B + (1 + WIDEST) * MAX_DRIFT * frames)
    start = reference_frames + envelope + lines + REACH_C + 2 * MAX_DRIFT * frames
    return warped_length(frames, start, WIDEST * MAX_DRIFT)


def _estimate(x, reference, phat, cancelled) -> tuple[float, float, int, bool, str]:
    """find_speed_and_offset_fast's result, and why: which test decided it."""
    if not x.any() or not reference.any():
        return 1.0, 0.0, 0, True, "silent"
    pivot, _, _ = drift_geometry(len(x))
    starts = _envelope_search(x, reference, pivot, cancelled)
    if starts is None:  # too short for envelopes: start from speed 1
        lag, value = _lag_only(x, reference, BETAS_B[0], cancelled)
        if value == 0:
            return 1.0, 0.0, 0, True, "nothing in common"
        starts = [(1.0, float(lag))]
    # Repeated sections make other places agree too, but the right one always has the most windows agreeing.
    lines = [line for speed, lag in starts if (line := _windowed_lags_twice(x, reference, pivot, speed, lag,
                                                                             cancelled)) is not None]
    if not lines:
        return *_at_speed_one(x, reference, phat, pivot, cancelled), "no windows"
    line = max(lines, key=lambda line: line.inliers)
    if line.inliers < LEAST_INLIERS or line.share < LEAST_SHARE:
        why = f"windows disagree ({line.inliers}, {line.share:.2f})"
        return *_at_speed_one(x, reference, phat, pivot, cancelled), why
    # Lines that many windows agree on, other than the best, come from repeats (a loop, a copied chorus), and the
    # correlation over the whole file, which counts what isn't repeated too, decides between them, as the
    # exhaustive search's would.
    contenders = [line]
    for other in lines + [found.rival for found in lines if found.rival is not None]:
        if other.inliers >= max(LEAST_INLIERS, CONTENDER * line.inliers) and not any(
                _same(other, kept) for kept in contenders):
            contenders.append(other)
    joints = [joint for other in contenders
              if (joint := _maximise(x, reference, phat, pivot, other.speed, other.lag, True, cancelled)) is not None
              and joint.converged]
    if not joints:
        return *_at_speed_one(x, reference, phat, pivot, cancelled), "no maximum"
    joints.sort(key=lambda joint: joint.score, reverse=True)
    joint = joints[0]
    if len(joints) > 1 and joints[1].score >= (1 - MARGIN) * joint.score and not _same(joint, joints[1]):
        why = f"ambiguous ({joints[1].score / joint.score:.3f})"
        return *_at_speed_one(x, reference, phat, pivot, cancelled), why
    if abs(joint.speed - 1) > WIDEST * MAX_DRIFT:
        return *_at_speed_one(x, reference, phat, pivot, cancelled), "out of range"
    doubt = joint.spread * _rms_frequency(x)
    if doubt > DOUBT:
        return *_at_speed_one(x, reference, phat, pivot, cancelled), f"uncertain ({doubt:.3f} rad)"
    others = f", next {joints[1].score / joint.score:.3f}" if len(joints) > 1 else ""
    why = f"drift ({doubt:.4f} rad, {line.inliers}, {line.share:.2f}{others})"
    return joint.speed, joint.lag, joint.sign, True, why


def _at_speed_one(x, reference, phat, pivot, cancelled) -> tuple[float, float, int, bool]:
    """(1, the best lag at speed 1 near _lag_only's whole lag, sign, False): the answer when the drift can't be
    measured."""
    lag, value = _lag_only(x, reference, 1.0 if phat else 0.0, cancelled)
    if value == 0:
        return 1.0, 0.0, 0, False
    found = _maximise(x, reference, phat, pivot, 1.0, float(lag), False, cancelled)
    if found is None or not found.converged:
        return 1.0, float(lag), 1, False
    return 1.0, found.lag, found.sign, False


def _lag_only(x: np.ndarray, reference: np.ndarray, beta: float, cancelled) -> tuple[int, float]:
    """(lag, correlation there): the whole lag at speed 1 with the largest |correlation| over every lag with any
    overlap, with the summed cross-spectrum G divided by |G|^β, as find_offset's whole-sample search but at a
    fast transform length."""
    frames, reference_frames = len(x), len(reference)
    size = _fast_length(frames + reference_frames - 1)
    spectrum = np.zeros(size // 2 + 1, dtype=np.complex128)
    for channel in range(x.shape[1]):
        if cancelled and cancelled():
            raise Cancelled
        b_k, a_k = _parallel(lambda column: np.fft.rfft(column, size), (reference[:, channel], x[:, channel]))
        spectrum += b_k * np.conj(a_k)
        del b_k, a_k
    if beta:
        magnitude = np.abs(spectrum)
        scale = np.zeros_like(magnitude)
        np.power(magnitude, -beta, out=scale, where=magnitude > 0)
        spectrum *= scale
    r = np.fft.irfft(spectrum, size)
    values = np.concatenate((r[size - frames + 1:], r[:reference_frames]))
    i = int(np.argmax(np.abs(values)))
    return i - (frames - 1), float(values[i])


def _rms_frequency(x: np.ndarray) -> float:
    """x's RMS frequency in radians per frame, from its first differences (|2·sin(ω/2)| ≈ ω)."""
    energy = float(np.einsum("nc,nc->", x, x))
    steps = np.diff(x, axis=0)
    return math.sqrt(float(np.einsum("nc,nc->", steps, steps)) / energy) if energy > 0 else 0.0


# --- A: envelopes ---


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

    _parallel(task, [(i, min(i + 2048, count)) for i in range(0, count, 2048)])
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


def _envelope_search(x, reference, pivot, cancelled) -> list[tuple[float, float]] | None:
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
    size = _fast_length(stretched + len(b_feature) - 1)
    b_spectra = np.fft.rfft(b_feature, size, axis=0)

    def correlate(speed: float) -> np.ndarray:
        s = _stretch(x_feature, hop, pivot, speed, stretched)
        spectrum = np.sum(b_spectra * np.conj(np.fft.rfft(s, size, axis=0)), axis=1)
        r = np.fft.irfft(_whiten(spectrum, np.abs(spectrum), WHITEN_A), size)
        return np.concatenate((r[size - stretched + 1:], r[:len(b_feature)]))  # lag −(stretched − 1) first

    def correlations(speed: float) -> np.ndarray:
        if cancelled and cancelled():
            raise Cancelled
        return correlate(speed)

    table = np.array(_parallel(correlations, speeds.tolist()))  # (speeds, lags)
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

    table = np.array(_parallel(row, fine_speeds.tolist()))
    r, c = np.unravel_index(int(np.argmax(table)), table.shape)
    speed = float(fine_speeds[r])
    if 0 < r < len(fine_speeds) - 1:
        speed += fine_step * _parabola(*table[r - 1:r + 2, c])
    lag = float(lags[c])
    if 0 < c < len(lags) - 1:
        lag += _parabola(*table[r, c - 1:c + 2])
    return speed, lag * HOP


# --- Windows ---


def _energies(z: np.ndarray, window: int) -> np.ndarray:
    """The energy of each whole window of `window` frames of z, from its start."""
    count = len(z) // window
    blocks = z[:count * window].reshape(count, window, -1)
    return np.einsum("wfc,wfc->w", blocks, blocks)


def _active(energies: np.ndarray) -> np.ndarray:
    """The indices of the windows loud enough to measure."""
    loud = energies[energies > 0]
    if not len(loud):
        return np.zeros(0, dtype=np.int64)
    return np.flatnonzero(energies >= ACTIVE * np.percentile(loud, LOUD))


def _window_size(frames: int, most: int) -> int:
    """`most`, or the largest power of 2 that fits four times in a shorter file."""
    return min(most, 1 << max(int(math.log2(max(frames // 4, 1))), 0))


def _spectra(z: np.ndarray, reference: np.ndarray, starts: np.ndarray, window: int, offset: int, reach: int,
             cancelled):
    """(size, batch firsts, task): task(first) is, for each window of `window` frames of z from starts[first:
    first + BATCH], its cross-spectrum of length `size` with the reference's frames start + offset − reach …
    start + offset + window + reach − 1 (silence outside the file), summed over channels. The inverse transform's
    entry d is the correlation at lag offset − reach + d, z's frame i meeting the reference's frame i + lag."""
    span = window + 2 * reach
    size = _fast_length(span)
    channels = z.shape[1]

    def segment(start: int, channel: int) -> np.ndarray:
        found = np.zeros(span)
        low, high = max(start, 0), min(start + span, len(reference))
        if low < high:
            found[low - start:high - start] = reference[low:high, channel]
        return found

    def task(first: int) -> np.ndarray:
        if cancelled and cancelled():
            raise Cancelled
        chunk = starts[first:first + BATCH].tolist()
        spectrum = np.zeros((len(chunk), size // 2 + 1), dtype=np.complex128)
        for channel in range(channels):
            w = np.stack([z[s:s + window, channel] for s in chunk])
            segments = np.stack([segment(s + offset - reach, channel) for s in chunk])
            spectrum += np.fft.rfft(segments, size, axis=1) * np.conj(np.fft.rfft(w, size, axis=1))
        return spectrum

    return size, list(range(0, len(starts), BATCH)), task


def _whiten(spectrum: np.ndarray, magnitude: np.ndarray, beta: float) -> np.ndarray:
    """spectrum / magnitude^β, 0 where the magnitude is 0."""
    if beta == 0:
        return spectrum
    scale = np.zeros_like(magnitude)
    np.power(magnitude, -beta, out=scale, where=magnitude > 0)
    return spectrum * scale


def _taper(bins: int) -> np.ndarray:
    """1 up to TAPER[0] of the Nyquist frequency, falling as a raised cosine to 0 at TAPER[1], over `bins` bins of a
    real transform."""
    f = np.linspace(0.0, 1.0, bins)
    t = np.clip((f - TAPER[0]) / (TAPER[1] - TAPER[0]), 0.0, 1.0)
    return 0.5 + 0.5 * np.cos(np.pi * t)


def _correlations(z, reference, starts, window, offset, reach, betas, shared, cancelled) -> list[np.ndarray]:
    """Each window's correlation at lags offset − reach … offset + reach (see _spectra), (windows, 2·reach + 1), for
    each of `betas`: each cross-spectrum is divided by its own magnitude^β (after Donohue et al.'s PHAT-β), or with
    `shared`, by the sum of all their magnitudes^β. β = 0 is plain correlation and β = 1 the phase transform. The
    shared weighting is that of the whole file's phase transform where the windows line up, but unlike it doesn't
    grow as they line up better, so it scores different lines alike.

    The top of the band is tapered off (see TAPER): there _kernel interpolates inexactly, and soxr's changes of speed
    roll off and alias, while the phase transform would weight it as much as the rest. A zero-phase weighting
    leaves a pure delay's peak where it was."""
    size, firsts, task = _spectra(z, reference, starts, window, offset, reach, cancelled)
    taper = _taper(size // 2 + 1)
    outs = [np.empty((len(starts), 2 * reach + 1)) for _ in betas]
    total = None
    if shared and any(betas):
        total = sum(_parallel(lambda first: np.abs(task(first)).sum(axis=0), firsts))

    def finish(first: int) -> None:
        spectrum = task(first)
        magnitude = total if total is not None else np.abs(spectrum)
        for out, beta in zip(outs, betas, strict=True):
            out[first:first + len(spectrum)] = np.fft.irfft(_whiten(spectrum, magnitude, beta) * taper, size,
                                                            axis=1)[:, :2 * reach + 1]

    _parallel(finish, firsts)
    return outs


# --- B: windowed lags ---


@dataclass
class _Line:
    speed: float
    lag: float
    share: float       # the share of the measured windows' weight that agrees with the line
    inliers: int       # how many windows agree with it
    content: float     # the largest distance of x's measured content from the pivot, in x's frames
    rival: "_Line | None" = None  # the line most of the windows that disagree agree on


def _same(one, other) -> bool:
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
        offset, slope = _weighted_line(positions[inliers], lags[inliers], weights[inliers])
        inliers = np.abs(lags - (offset + slope * positions)) <= TOLERANCE_B
    return offset, slope, inliers


def _weighted_line(positions, values, weights) -> tuple[float, float]:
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
    window = _window_size(len(z), WINDOW_B)
    # z's frame j is x's frame speed·j, which lands at pivot + lag + (speed·j − pivot)/speed = j + offset.
    offset = lag + pivot - pivot / speed
    active = _active(_energies(z, window))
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
        line_speed, line_lag = _compose(speed, pivot, line_offset, slope / scale)
        return _Line(line_speed, line_lag, float(weights[inliers].sum()) / total, int(inliers.sum()), content), inliers

    best = None
    for r in _correlations(z, reference, starts, window, whole, REACH_B, BETAS_B, False, cancelled):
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


def _windowed_lags_twice(x, reference, pivot, speed, lag, cancelled) -> _Line | None:
    """_windowed_lags, again at its own line's speed if the first speed was far enough off to smear a window by more
    than half a frame (where the envelopes have little to go on, as in noise)."""
    line = _windowed_lags(x, reference, pivot, speed, lag, cancelled)
    if line is None or abs(line.speed / speed - 1) * _window_size(len(x), WINDOW_B) <= 0.5:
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


def _compose(speed: float, pivot: int, offset: float, slope: float) -> tuple[float, float]:
    """(speed, lag) about `pivot` for x played at `speed` from frame 0 (z[j] = x(speed·j)) whose frame j lands at
    j + offset + slope·j: x's frame k lands at k·(1 + slope)/speed + offset."""
    factor = (1 + slope) / speed
    return 1 / factor, pivot * factor + offset - pivot


# --- C: joint maximisation ---


@dataclass
class _Joint:
    speed: float
    lag: float
    sign: int
    spread: float      # 3 σ of the line in frames, at the worse end of the content
    content: float     # the largest distance of x's content from the pivot, in x's frames
    converged: bool
    score: float       # the correlation there, comparable between lines (see _maximise)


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


def _maximise(x, reference, phat, pivot, speed, lag, fit_slope, cancelled) -> _Joint | None:
    """The maximum of the summed window correlations near (speed, lag), with the speed fixed unless `fit_slope`
    (stage C), or None if x has no content."""
    z = x if speed == 1 else speed_soxr(x, speed, QUALITY, cancelled)
    # Only a slope needs windows: without one, a single window holding all of x correlates it as a whole, whose
    # peak short windows' sidelobes don't pull.
    window = _window_size(len(z), WINDOW_C) if fit_slope else len(z)
    offset = lag + pivot - pivot / speed
    active = _active(_energies(z, window))
    if not len(active):
        return None
    starts = active * window
    whole = round(offset)
    r, = _correlations(z, reference, starts, window, whole, REACH_C, (1.0 if phat else 0.0,), True, cancelled)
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
    new_speed, new_lag = _compose(speed, pivot, offset + a - b * middle / scale, b / scale)
    # The summed correlation, which with `phat` is already GCC-PHAT's peak height, and otherwise is scaled to the
    # windows' energy (the exhaustive search's J, but for the reference's energy, which is the same for every line).
    score = float(_interpolate(r, np.clip(base + a + b * u, 0, 2 * REACH_C)).sum())
    if not phat:
        score /= math.sqrt(float(_energies(z, window)[active].sum()))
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
    offset, slope = _weighted_line(uu, peaks[good], w)
    residual = peaks[good] - (offset + slope * uu)
    sigma2 = float(w @ residual ** 2) / (len(w) - 2)
    design = np.stack((np.ones_like(uu), uu), axis=1)
    covariance = np.linalg.inv(design.T @ (design * w[:, None])) * sigma2
    ends = np.array([float(u.min()), float(u.max())])  # the line's error is largest at an end of the content
    variance = covariance[0, 0] + 2 * ends * covariance[0, 1] + ends ** 2 * covariance[1, 1]
    return 3 * math.sqrt(max(float(variance.max()), 0.0))
