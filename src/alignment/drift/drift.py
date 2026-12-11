"""Clock-drift alignment: the speed and lag that best line a file up with a reference (see find_speed_and_offset)."""

import math
from collections.abc import Callable

import numpy as np
import soxr

from alignment.drift.geometry import MAX_DRIFT, drift_geometry
from alignment.drift.search import DriftSearch
from alignment.drift.warper import Warper
from alignment.lag.search import find_offset, shift
from dsp.audio import Cancelled

SOXR_RATE = 48000.0  # the nominal output rate of soxr's changes of speed: only the ratio of its rates matters
SOXR_PAD = 64        # frames of silence past the file that soxr reads, so that its output covers the file's end


# --- Warping ---


def warp(x: np.ndarray, speed: float, lag: float, cancelled: Callable[[], bool] | None = None) -> np.ndarray:
    """`x` played at `speed` times its speed about its pivot, then moved `lag` frames later: the output that
    find_speed_and_offset scores. Frame n holds the warp w (see Warper, over drift_geometry's range) shifted as by
    `shift`, so that w[m] lands at m + lag; the pivot, x's frame drift_geometry()[0], lands at pivot + lag.

    The output runs to where x's last frame lands, as `shift`'s does. At speed 1 this is exactly `shift`.

    Raises Cancelled if `cancelled` returns True while it runs.
    """
    return _warp(x, speed, lag, cancelled, None)


def align(x: np.ndarray, reference: np.ndarray, phat: bool,
          cancelled: Callable[[], bool] | None = None) -> tuple[np.ndarray, float, float, int]:
    """(warp(x, speed, lag), speed, lag, sign) for find_speed_and_offset's (speed, lag, sign): exactly what calling
    the two would give, but the warp reuses the search's work on x rather than doing it again.

    Raises Cancelled if `cancelled` returns True while it runs.
    """
    speed, lag, sign, found = _speed_and_offset(x, reference, phat, cancelled)
    return _warp(x, speed, lag, cancelled, found), speed, lag, sign


def warp_soxr(x: np.ndarray, speed: float, lag: float, quality: str,
              cancelled: Callable[[], bool] | None = None) -> np.ndarray:
    """warp(x, speed, lag), with the change of speed done by soxr at `quality` (see resampler.SOXR_QUALITIES): the same
    frames land in the same places, and the output is as long, but it takes a fraction of the time and isn't exact
    (see resampler.resample_soxr for how far it differs).

    soxr plays x at `speed` from frame 0, z[j] = x(speed·j), and warp's output is y[n] = x(p + speed·(n − lag − p))
    = z(n − lag − p + p/speed), which `shift` gives exactly. Raises Cancelled if `cancelled` returns True while it
    runs.
    """
    if speed == 1:
        return shift(x, lag, cancelled)
    pivot, _, _ = drift_geometry(len(x))
    z = speed_soxr(x, speed, quality, cancelled)
    return _sized(shift(z, lag + (pivot - pivot / speed), cancelled), _length(x, speed, lag))


def warps(x: np.ndarray, speed: float, lags: list[float], quality: str | None,
          cancelled: Callable[[], bool] | None = None) -> list[np.ndarray]:
    """[warp(x, speed, lag) for each lag], or warp_soxr at `quality` unless it's None: exactly what they'd give,
    but with x's speed changed only once. Raises Cancelled if `cancelled` returns True while it runs."""
    if speed == 1:
        return [shift(x, lag, cancelled) for lag in lags]
    pivot, first, count = drift_geometry(len(x))
    if quality is None:
        w = Warper(x, pivot, first, count, max(abs(speed - 1), MAX_DRIFT), cancelled).warp(speed - 1)
        return [shift(w, lag + first, cancelled)[:_length(x, speed, lag)] for lag in lags]
    z = speed_soxr(x, speed, quality, cancelled)
    return [_sized(shift(z, lag + (pivot - pivot / speed), cancelled), _length(x, speed, lag)) for lag in lags]


def _length(x: np.ndarray, speed: float, lag: float) -> int:
    """How long a warp's output is: up to where x's last frame lands."""
    pivot, _, _ = drift_geometry(len(x))
    return max(0, math.ceil(pivot + (len(x) - 1 - pivot) / speed + lag + 1))


def _sized(y: np.ndarray, length: int) -> np.ndarray:
    """y cut to `length` frames, or padded to it with silence."""
    if len(y) >= length:
        return y[:length]
    return np.concatenate((y, np.zeros((length - len(y), y.shape[1]))))


def speed_soxr(x: np.ndarray, speed: float, quality: str, cancelled: Callable[[], bool] | None = None) -> np.ndarray:
    """x played at `speed` by soxr from its frame 0: z[j] = x(speed·j), for every j up to where x's last frame lands
    and a few frames past it, with silence outside the file. Raises Cancelled if `cancelled` returns True before or
    after the conversion."""
    if cancelled and cancelled():
        raise Cancelled
    frames, channels = x.shape
    padded = np.zeros((frames + SOXR_PAD, channels))
    padded[:frames] = x
    z = soxr.resample(padded, SOXR_RATE * speed, SOXR_RATE, quality)
    if cancelled and cancelled():
        raise Cancelled
    return np.ascontiguousarray(z[:math.ceil((frames - 1) / speed) + SOXR_PAD // 2], dtype=np.float64)


def _warp(x: np.ndarray, speed: float, lag: float, cancelled, found: tuple | None) -> np.ndarray:
    """warp(), reusing `found` if it fits: (warper, ε, its warp at ε or None) for x from the search."""
    drift = speed - 1
    if drift == 0:
        return shift(x, lag, cancelled)
    pivot, first, count = drift_geometry(len(x))
    width = max(abs(drift), MAX_DRIFT)
    w = None
    if found is not None and found[0].drift == width:
        warper, epsilon, w_found = found
        w = w_found if w_found is not None and epsilon == drift else warper.warp(drift)
    if w is None:
        w = Warper(x, pivot, first, count, width, cancelled).warp(drift)
    return shift(w, lag + first, cancelled)[:_length(x, speed, lag)]


# --- The search ---


def find_speed_and_offset(x: np.ndarray, reference: np.ndarray, phat: bool,
                          cancelled: Callable[[], bool] | None = None) -> tuple[float, float, int]:
    """(speed, lag, sign): the speed σ within MAX_DRIFT of 1 at which to play `x`, about its pivot (see
    drift_geometry), and the lag by which to move it then, to line it up with `reference`; `warp` applies them. The
    sign is that of the correlation there, as in lag.search.find_offset: −1 means `x` is inverted relative to the
    reference, and 0 means they have nothing in common (the speed is then 1 and the lag 0).

    The objective extends find_offset's to speed. With w_ε the warp of x at speed 1 + ε (see Warper) and
    C(ε, λ) = Σ_c Σ_n b_c[n]·y_c[n] for y = w_ε moved λ frames later by an ideal band-limited delay (b = reference),
    the search maximises J(ε, λ) = |C(ε, λ)|/‖w_ε‖ over |ε| ≤ MAX_DRIFT and every lag with any overlap. A delay keeps
    a signal's energy, so min over g of ‖b − g·y‖² = ‖b‖² − J²: this is the least-squares fit of the reference among
    exactly the outputs `warp` can write. (After Jin, Wong & Luo's wideband ambiguity function, which scores a
    stretch and a delay together by the correlation of the stretched signal with the other.)

    The result is the global maximum up to rounding: no (ε, λ) in the range has J more than a small multiple of
    the rounding error above it. A slice is the warp at one speed with its correlation r_ε at every whole lag, by
    FFT; between whole lags C is the Whittaker–Shannon interpolation of r_ε, as in find_offset. The search is
    Breiman & Cutler's branch and bound over cells of speeds × lags, with rigorous bounds from Cauchy–Schwarz and
    Parseval (see DriftSearch): a cell is dropped once it can't hold a J above the best found. Full-rate slices are
    costly, so coarse searches on low-passed, decimated copies first drop most of the range, each with a bound on
    what the left-out band could add. The cells left are then covered by a Chebyshev model in speed built from
    exact slices, with a bound on its error below the rounding, which a last branch and bound and Newton's method
    search. At speed 1 the objective is find_offset's, which is checked first: if no speed beats it by more than the
    rounding, the result is speed 1 and find_offset's lag and sign exactly.

    The lag is always found to a fraction of a sample: a change of speed interpolates every sample anyway, so a
    whole-sample lag wouldn't keep the samples as they are.

    With `phat` the speed is still the least-squares one; the lag and sign are then find_offset's GCC-PHAT ones for
    x warped to that speed. That's exact for that speed, but not a joint maximum under PHAT's weighting: it relies on
    the speed, a property of the two clocks, being the same under either weighting, which holds for real audio.

    The time this takes depends on the audio, and its correctness doesn't. Raises Cancelled if `cancelled` returns
    True while it runs.
    """
    speed, lag, sign, _ = _speed_and_offset(x, reference, phat, cancelled)
    return speed, lag, sign


def _speed_and_offset(x: np.ndarray, reference: np.ndarray, phat: bool,
                      cancelled) -> tuple[float, float, int, tuple | None]:
    """find_speed_and_offset's (speed, lag, sign), and what `_warp` can reuse: (the search's full-rate warper of x,
    ε, its warp at ε if worked out, else None), or None."""
    if not x.any() or not reference.any():
        return 1.0, 0.0, 0, None
    search = DriftSearch(x, reference, cancelled)
    epsilon, lag, value = search.run()
    warper = search.full.warper  # built for x with drift_geometry's range and MAX_DRIFT
    del search
    if value == 0:
        return 1.0, 0.0, 0, None
    if phat:
        if epsilon == 0:
            lag, sign = find_offset(x, reference, True, cancelled)
            return 1.0, lag, sign, None
        w = warper.warp(epsilon)
        lag, sign = find_offset(w, reference, True, cancelled)
        if sign == 0:
            return 1.0, 0.0, 0, None
        return 1 + epsilon, lag - warper.first, sign, (warper, epsilon, w)
    return 1 + epsilon, lag, 1 if value > 0 else -1, (warper, epsilon, None)
