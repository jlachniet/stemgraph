"""Finding where a correlation peaks between whole lags: its local model's maximum, and bounds on how high it can
go. No Qt."""

import math

import numpy as np

from alignment.lag.curves import ROUNDING
from dsp.audio import Cancelled
from dsp.resampler import fast_length

ALIGN_START = 64     # a local search first splits its sample into this many pieces
ALIGN_ROUNDS = 60    # and halves them at most this often, which is past float64 resolution



def local_maximum(model, low: float, high: float, curvature: float, best: float,
                   tolerance: float) -> tuple[float, float]:
    """(φ, r there) with the largest |r| for low ≤ φ ≤ high, where model(φ) gives r and r′ and |r″| ≤ curvature.

    Branch and bound with Breiman & Cutler's envelope: a piece [u, v] is split while the most |r| could reach in it,
    max over t of min over the ends e of ±(r(e) + r′(e)·(t − e)) + curvature·(t − e)²/2, is more than `tolerance`
    above the best |r| found anywhere so far (`best`, which includes other cells).
    """
    if high <= low:
        r, _ = model(np.array([low]))
        return low, float(r[0])
    u = np.linspace(low, high, ALIGN_START + 1)
    r, slope = model(u)
    i = int(np.argmax(np.abs(r)))
    best_fraction, best_value = float(u[i]), float(r[i])
    best = max(best, abs(best_value))
    v, rv, slope_v = u[1:], r[1:], slope[1:]
    u, ru, slope_u = u[:-1], r[:-1], slope[:-1]
    width = (high - low) / ALIGN_START
    for _ in range(ALIGN_ROUNDS):
        keep = envelope(u, v, ru, rv, slope_u, slope_v, curvature) > best + tolerance
        if not keep.any():
            break
        u, v, ru, rv, slope_u, slope_v = u[keep], v[keep], ru[keep], rv[keep], slope_u[keep], slope_v[keep]
        middle = (u + v) / 2
        rm, slope_m = model(middle)
        i = int(np.argmax(np.abs(rm)))
        if abs(rm[i]) > abs(best_value):
            best_fraction, best_value = float(middle[i]), float(rm[i])
            best = max(best, abs(best_value))
        u, v = np.concatenate((u, middle)), np.concatenate((middle, v))
        ru, rv = np.concatenate((ru, rm)), np.concatenate((rm, rv))
        slope_u, slope_v = np.concatenate((slope_u, slope_m)), np.concatenate((slope_m, slope_v))
        width /= 2
    # The bound pins down the value; the place is where r′ crosses zero, found by bisection. The bracket widens
    # until ±r′ goes from rising to falling across it (or it reaches the ends, where the maximum is then an end).
    sign = 1.0 if best_value > 0 else -1.0
    step = 2 * width
    while True:
        left, right = max(low, best_fraction - step), min(high, best_fraction + step)
        _, slopes = model(np.array([left, right]))
        bracketed = sign * slopes[0] > 0 > sign * slopes[1]
        if bracketed or (left == low and right == high):
            break
        step *= 2
    if bracketed:
        for _ in range(ALIGN_ROUNDS):
            middle = (left + right) / 2
            if middle in (left, right):
                break
            _, slope = model(np.array([middle]))
            if sign * slope[0] > 0:
                left = middle
            else:
                right = middle
        fraction = (left + right) / 2
        r, _ = model(np.array([fraction]))
        if abs(r[0]) >= abs(best_value) - tolerance:
            best_fraction, best_value = fraction, float(r[0])
    return best_fraction, best_value


def envelope(u, v, ru, rv, slope_u, slope_v, curvature) -> np.ndarray:
    """The most |r| can reach on each piece [u, v], by Breiman & Cutler's envelope (see local_maximum)."""
    most = np.maximum(np.abs(ru), np.abs(rv))
    for sign in (1.0, -1.0):
        fu, fv, du, dv = sign * ru, sign * rv, sign * slope_u, sign * slope_v
        # The two parabolas differ by a straight line in t, which crosses zero at t = u + s.
        h = v - u
        rise = du - dv + curvature * h
        with np.errstate(divide="ignore", invalid="ignore"):
            s = (fv - fu - dv * h + curvature * h * h / 2) / rise
        inside = (rise != 0) & (s > 0) & (s < h)
        crossing = fu + du * s + curvature * s * s / 2
        most = np.where(inside, np.maximum(most, crossing), most)
    return most


def slope_norms(a: np.ndarray, cancelled) -> np.ndarray:
    """‖a_c′‖ for each channel: the energy of the band-limited signal's derivative, (1/2π)·∫|A(ω)|²·ω² dω over
    [−π, π], rounded up.

    That's Σ_m R[m]·c[m] over the autocorrelation R (from an FFT long enough not to wrap), where c[0] = π²/3 and
    c[m] = 2(−1)^m/m² are the Fourier coefficients of ω². R is symmetric, so the sum is R[0]·π²/3 + 2·Σ_{m>0}.
    Rounding in R is at most of order R[0] times the FFT's relative error, and Σ|c[m]| = π², hence the margin.
    """
    frames = len(a)
    size = fast_length(2 * frames - 1)
    m = np.arange(1, frames)
    c = np.where(m % 2, -2.0, 2.0) / m.astype(np.float64) ** 2
    norms = np.empty(a.shape[1])
    for channel in range(a.shape[1]):
        if cancelled and cancelled():
            raise Cancelled
        spectrum = np.fft.rfft(a[:, channel], size)
        autocorrelation = np.fft.irfft(spectrum.real ** 2 + spectrum.imag ** 2, size)[:frames]
        energy = float(a[:, channel] @ a[:, channel])
        slope_energy = autocorrelation[0] * np.pi ** 2 / 3 + 2 * float(autocorrelation[1:] @ c)
        margin = ROUNDING * math.log2(max(size, 2)) * np.pi ** 2 * energy
        norms[channel] = math.sqrt(max(slope_energy, 0.0) + margin)
    return norms
