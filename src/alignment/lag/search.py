"""Finding the lag that best lines up two recordings, and shifting audio by it."""

import math
from collections.abc import Callable

import numpy as np

from alignment.lag.curves import PhatCurve, SincCurve
from alignment.lag.peaks import local_maximum, slope_norms
from dsp.audio import CHANNELS, Cancelled
from dsp.parallel import parallel
from dsp.resampler import fast_length

# Sub-sample alignment (see find_offset).
ALIGN_CELLS = 8      # grid passes go on while more one-sample cells than this could still hold the maximum
ALIGN_FINEST = 6     # the finest grid pass puts points 2**−6 of a sample apart


def find_offset(x: np.ndarray, reference: np.ndarray, phat: bool, cancelled: Callable[[], bool] | None = None,
                subsample: bool = True) -> tuple[float, int]:
    """(lag, sign): how many frames later `x` must be moved to line up with `reference`, and the sign of the
    correlation there. With `subsample` the lag can be a fraction of a sample, which `shift` applies; without it,
    only whole lags are searched (r[D] below), and exact ties go to the smallest |D|, then the positive one. A
    negative lag means earlier. A sign of −1 means `x` is inverted relative to the reference; 0 means they have
    nothing in common (the lag is then 0).

    Both channels share the lag, so their correlations are summed. With a = x and b = reference, at whole lags

        r[D] = Σ_c Σ_n b_c[n]·a_c[n − D]    computed as the inverse DFT of G[k] = Σ_c B_c[k]·conj(A_c[k])

    Between whole lags, r(τ) is the same inverse transform evaluated at τ. The lag is the τ with the largest |r(τ)|
    among all lags with any overlap, −(len(a) − 1) ≤ τ ≤ len(b) − 1.

    Without `phat` this is plain cross-correlation. Its inverse transform is the inverse DTFT, so between whole lags
    r is the Whittaker–Shannon interpolation r(τ) = Σ_D r[D]·sinc(τ − D). Any DFT length N ≥ len(a) + len(b) − 1
    gives the same r[D], up to rounding, with no wrap-around; the next fast length is used. Counting audio outside
    the files as silence, an ideal band-limited delay doesn't change a signal's energy, so the largest |r(τ)| is
    exactly the least-squares fit of b ≈ g·a(t − τ) over every lag τ in that range and gain g (of either sign).
    (Further out, a delayed signal's sinc tails still reach b, but such lags have no overlap and aren't searched.)

    With `phat` it is GCC-PHAT, the generalized correlation method with the phase transform weighting of Knapp &
    Carter (IEEE Trans. ASSP, 1976): G[k] is replaced by W[k] = G[k]/|G[k]| (0 where G[k] is exactly 0), so every
    frequency counts equally. Unlike plain correlation, the result depends on N. By convention it is
    N = len(a) + len(b) − 1 exactly: the smallest DFT that holds G without loss, where every index is a real lag.
    Between whole lags, r(τ) = (1/N)·Σ_k W[k]·e^(2πikτ/N), summed over k = −⌈N/2⌉ + 1 … ⌊N/2⌋ with an even N's
    Nyquist term taken as W[N/2]·cos(πτ), so r stays real. Near-silent frequencies get full weight too, which
    makes PHAT noisy where the inputs barely share any content.

    The maximum between whole lags isn't always next to the best whole lag: an apex half-way between two samples
    can beat one that falls on a sample while both its neighbouring samples lose. So the search is global, after
    Breiman & Cutler, "A deterministic algorithm for global optimization" (Math. Programming, 1993), using a bound
    K ≥ |r″(τ)| for every τ:

    - PHAT: K = (1/N)·Σ_k |W[k]|·ω_k², with ω_k = 2πk/N over the whole spectrum, by the triangle inequality.
    - Cross-correlation: r″(τ) = −Σ_c ⟨b_c′, a_c′ delayed by τ⟩, so by Cauchy–Schwarz K = Σ_c ‖a_c′‖·‖b_c′‖, the
      energies of the band-limited signals' derivatives (see slope_norms).

    Over an interval of length h, |r| is then at most the larger of its ends' |r| plus K·h²/8. First the whole lags
    are checked this way, and while more than ALIGN_CELLS one-sample cells could hold a larger value, grid passes
    halve h for every cell at once. Each cell that's left gets a local model of r (see SincCurve and PhatCurve)
    that gives r and r′ anywhere in it, to rounding, and within it Breiman & Cutler's envelope,
    min over the ends u of |r(u)| + r′(u)·(τ − u) + K(τ − u)²/2, splits the pieces that could still hold more.
    The best point is then refined by bisecting r′. The result is the global maximum up to rounding: no lag in the
    range has |r| more than a small multiple of the rounding error above it, for the r[D] (or W) that the FFTs
    computed.

    A whole lag whose |r| is that close to the maximum is preferred (so audio that lines up exactly gives a whole
    lag); among the rest, ties go to the smallest |lag|, then to the positive one. If G is exactly 0 everywhere
    (either input silent, or stereo that cancels exactly, like (S, −S) against a mono reference), the result is
    (0, 0).

    Raises Cancelled if `cancelled` returns True while it runs.
    """
    lag, value = best_lag(x, reference, phat, cancelled, subsample)
    return lag, (value > 0) - (value < 0)


def best_lag(x: np.ndarray, reference: np.ndarray, phat: bool, cancelled: Callable[[], bool] | None = None,
             subsample: bool = True, lags: tuple[int, int] | None = None) -> tuple[float, float]:
    """(lag, r there): find_offset's lag and the correlation there, rather than only its sign; with `lags`, the
    best only among the lags from lags[0] to lags[1]. The correlation is still the whole one, so the lag found is
    the same as without, wherever that's in range."""
    frames, reference_frames = len(x), len(reference)
    full = frames + reference_frames - 1
    size = full if phat else fast_length(full)
    spectrum = np.zeros(size // 2 + 1, dtype=np.complex128)
    for channel in range(CHANNELS):  # one channel at a time, which bounds the memory the spectra take
        if cancelled and cancelled():
            raise Cancelled
        b_k, a_k = parallel(lambda column: np.fft.rfft(column, size), (reference[:, channel], x[:, channel]))
        spectrum += b_k * np.conj(a_k)
        del b_k, a_k
    if not spectrum.any():
        return 0, 0.0
    if phat:
        magnitude = np.abs(spectrum)
        spectrum = np.divide(spectrum, magnitude, out=np.zeros_like(spectrum), where=magnitude > 0)
    if cancelled and cancelled():
        raise Cancelled
    r = np.fft.irfft(spectrum, size)
    # Index D holds lag D ≥ 0 and index size + D lag D < 0; any indices in between come from padding. In lag order:
    values = np.concatenate((r[size - frames + 1:], r[:reference_frames]))
    del r
    first = -(frames - 1)
    inside = _inside(first, len(values), lags)
    magnitudes = np.abs(values) * inside
    peak = magnitudes.max()
    if not peak > 0:
        return 0, 0.0
    if not subsample:
        lag = min(first + np.flatnonzero(magnitudes == peak), key=lambda d: (abs(d), -d))
        return float(lag), float(values[lag - first])
    if phat:
        curve = PhatCurve(spectrum, size, first, len(values))
    else:
        del spectrum
        energies = float(np.sum(x * x)) * float(np.sum(reference * reference))
        curvature = float(slope_norms(x, cancelled) @ slope_norms(reference, cancelled))
        curve = SincCurve(values, first, curvature, energies, cancelled)
    return _global_maximum(values, first, curve, cancelled, inside)


def _inside(first: int, count: int, lags: tuple[int, int] | None) -> np.ndarray:
    """Whether each of the whole lags first … first + count − 1 is within `lags` (all of them if it's None)."""
    if lags is None:
        return np.ones(count, dtype=bool)
    index = np.arange(count) + first
    return (index >= lags[0]) & (index <= lags[1])


def _global_maximum(values: np.ndarray, first: int, curve, cancelled, inside: np.ndarray) -> tuple[float, float]:
    """(lag, r there) with the largest |r| over the lags first … first + len(values) − 1 that are `inside`, given r
    at those whole lags and `curve` for r between them (see find_offset)."""
    tolerance = 4 * curve.error
    magnitudes = np.abs(values) * inside
    best = float(magnitudes.max())
    found = []  # (lag, r) at the best points of the local searches
    if len(values) > 1:
        # Cell D is first + D … first + D + 1; it holds at most its largest |r| at grid points h apart, + K·h²/8.
        # A cell with an end out of range can't hold the answer.
        outside = ~(inside[:-1] & inside[1:])
        cell_max = np.maximum(magnitudes[:-1], magnitudes[1:])
        cell_max[outside] = -math.inf
        best_cell = int(np.argmax(cell_max))
        level = 0
        while True:
            bound = cell_max + curve.curvature / (8 * 4.0 ** level)
            if np.count_nonzero(bound > best + tolerance) <= ALIGN_CELLS or level == ALIGN_FINEST:
                break
            level += 1
            for numerator in range(1, 1 << level, 2):  # the new points, at odd multiples of 2**−level
                if cancelled and cancelled():
                    raise Cancelled
                grid = np.abs(curve.grid(numerator, 1 << level))
                grid[outside] = 0.0
                np.maximum(cell_max, grid, out=cell_max)
                if grid.max() > best:  # only prunes: the answer comes from a local search
                    best, best_cell = float(grid.max()), int(np.argmax(grid))
        # Local models are centred on whole lags and reach half a sample either side, so cell D needs the models at
        # both its ends. The cell with the best grid point is always searched, so a local search finds it again.
        centres = {}
        for cell in {*np.flatnonzero(bound > best + tolerance).tolist(), best_cell}:
            for centre in (cell, cell + 1):
                centres[centre] = max(centres.get(centre, -math.inf), bound[cell])
        forced = {best_cell, best_cell + 1}
        for centre in sorted(centres, key=lambda c: -centres[c]):
            if centres[centre] <= best + tolerance and centre not in forced:
                continue
            if cancelled and cancelled():
                raise Cancelled
            model = curve.model(first + centre)
            low, high = max(-0.5, -centre), min(0.5, len(values) - 1 - centre)
            fraction, value = local_maximum(model, low, high, curve.curvature, best, tolerance)
            found.append((first + centre + fraction, value))
            best = max(best, abs(value))
    # Prefer a whole lag that's as good to within rounding, then the smallest |lag|, then the positive one.
    candidates = [(first + int(i), float(values[i])) for i in np.flatnonzero(magnitudes >= best - tolerance)]
    candidates += [(lag, value) for lag, value in found if abs(value) >= best - tolerance]
    lag, value = min(candidates, key=lambda c: (c[0] != round(c[0]), abs(c[0]), -c[0]))
    return float(lag), value


def shift(x: np.ndarray, lag: float, cancelled: Callable[[], bool] | None = None) -> np.ndarray:
    """`x` moved `lag` frames later (earlier if negative).

    A whole lag adds silence at the start, or drops the frames that would come before it; nothing else changes.
    Otherwise it's an ideal band-limited delay, the Whittaker–Shannon sum over every sample with no windowing,
    counting samples outside the file as silence, like `resample`:

        y[n] = Σ_k x[k]·sinc(n − lag − k)    for n = 0 … ⌈len(x) + lag⌉ − 1

    The delay is the same for every n, so this is one linear convolution, done by FFT, with sinc(i − φ) =
    −(−1)^i·sin(πφ)/(π(i − φ)), where lag = L + φ with L whole and |φ| ≤ ½. What the sinc spreads before n = 0
    or past the end is dropped, as a whole-sample shift drops what falls before the start.

    Raises Cancelled if `cancelled` returns True while it runs.
    """
    whole = round(float(lag))
    if lag == whole:
        if whole >= 0:
            return np.concatenate((np.zeros((whole, x.shape[1])), x))
        return x[-whole:].copy()
    phi = lag - whole  # exact
    frames, channels = x.shape
    length = math.ceil(frames + lag)
    if length <= 0:
        return np.zeros((0, channels))
    # y[n] = Σ_k x[k]·kernel[i] with i = n − L − k, which runs from −L − (frames − 1) to length − 1 − L.
    i = np.arange(-whole - (frames - 1), length - whole)
    kernel = -np.where(i % 2, -1.0, 1.0) * math.sin(math.pi * phi) / (np.pi * (i - phi))
    size = fast_length(frames + len(i) - 1)
    # The kernel's transform and the first channel's are both needed at once anyway, so they run side by side.
    kernel_spectrum, first_spectrum = parallel(lambda signal: np.fft.rfft(signal, size), (kernel, x[:, 0]))
    y = np.empty((length, channels))
    for channel in range(channels):  # one channel at a time, which bounds the memory the spectra take
        if cancelled and cancelled():
            raise Cancelled
        spectrum = first_spectrum if channel == 0 else np.fft.rfft(x[:, channel], size)
        first_spectrum = None
        product = np.fft.irfft(spectrum * kernel_spectrum, size)
        del spectrum
        y[:, channel] = product[frames - 1:frames - 1 + length]  # entry n + frames − 1 holds y[n]
    return y
