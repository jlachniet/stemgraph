"""Bounds on how much a correlation can change, which let the drift search rule out speeds and lags."""

import math

import numpy as np

from alignment.lag.curves import ROUNDING, far_sums, sinc_series
from dsp.audio import Cancelled
from dsp.parallel import parallel
from dsp.resampler import NEAR, cos_sin_pi

BAND_GRID = 1 << 16  # energies above a cutoff are worked out for cutoffs π·j/BAND_GRID
MODEL_REACH = 16     # a local model covers up to this many lags either side of its centre


class Spectrum:
    """Bounds on a signal's spectrum, per channel, worked out from its autocorrelation R (exactly, but for rounding,
    which each bound allows for): its energy, ‖v′‖ and ‖v″‖ (the energies of the band-limited signal's derivatives),
    and the energy above any cutoff Ω, (1/2π)·∫ over Ω < |ω| ≤ π of |V(ω)|², which is
    R[0]·(1 − Ω/π) − (2/π)·Σ_{m>0} R[m]·sin(Ωm)/m. For Ω = πj/BAND_GRID, sin(Ωm) depends only on m mod 2·BAND_GRID,
    so the sums R[m]/m over each residue are worked out once and each cutoff then costs little. `spectra` are the
    channels' rffts of length `size` ≥ 2·len(v) − 1, or None to work them out."""

    def __init__(self, v: np.ndarray, spectra, size: int, cancelled):
        frames, channels = v.shape
        self.energy = np.einsum("nc,nc->c", v, v)
        self.slope, self.curve = np.empty(channels), np.empty(channels)
        self.r0, self.margin = np.empty(channels), np.empty(channels)
        self.groups = np.zeros((channels, 2 * BAND_GRID))
        m = np.arange(1, frames)
        inverse = 1 / m.astype(np.float64)
        square = np.where(m % 2, -1.0, 1.0) * inverse ** 2  # (−1)^m/m²
        fourth = square * inverse ** 2
        residue = m % (2 * BAND_GRID)
        del m

        def task(channel: int) -> None:  # each channel is its own, so they run side by side
            if cancelled and cancelled():
                raise Cancelled
            spectrum = np.fft.rfft(v[:, channel], size) if spectra is None else spectra[channel]
            r = np.fft.irfft(spectrum.real ** 2 + spectrum.imag ** 2, size)[:frames]
            unit = ROUNDING * math.log2(max(size, 2)) * float(self.energy[channel])  # each R[m]'s error, at most
            self.r0[channel] = r[0]
            # Fourier coefficients of ω² and ω⁴: π²/3, 2(−1)^m/m² and π⁴/5, (−1)^m·(4π²/m² − 24/m⁴), whose absolute
            # values add up to π² and below 2.1·π⁴.
            tail = r[1:]
            slope = r[0] * np.pi ** 2 / 3 + 4 * float(tail @ square)
            curve = r[0] * np.pi ** 4 / 5 + 2 * (4 * np.pi ** 2 * float(tail @ square) - 24 * float(tail @ fourth))
            self.slope[channel] = math.sqrt(max(slope, 0.0) + unit * np.pi ** 2)
            self.curve[channel] = math.sqrt(max(curve, 0.0) + unit * 2.1 * np.pi ** 4)
            self.groups[channel] = np.bincount(residue, weights=tail * inverse, minlength=2 * BAND_GRID)
            # Σ|coefficient| ≤ 1 + (2/π)·(1 + ln frames); the residue sums add a little rounding of their own.
            self.margin[channel] = 4 * unit * (1 + math.log(max(frames, 1)))

        parallel(task, range(channels))

    def above(self, omega: float) -> np.ndarray:
        """Upper bounds, per channel, of the energy above `omega` (0 ≤ omega ≤ π)."""
        j = math.floor(omega / math.pi * BAND_GRID) - 1  # rounded down, which only adds energy
        ceiling = self.energy + self.margin
        if j <= 0:
            return ceiling
        _, sin = cos_sin_pi(j * np.arange(2 * BAND_GRID, dtype=np.int64), BAND_GRID)
        value = self.r0 * (1 - j / BAND_GRID) - (2 / np.pi) * (self.groups @ sin) + self.margin
        return np.clip(value, 0.0, ceiling)


def abel(v: np.ndarray, numerator: int, denominator: int) -> tuple[np.ndarray, np.ndarray]:
    """Per channel, the largest |partial sum| of v[k]·e^(−iπ·numerator·k/denominator) from the start, and from the
    end, rounded up.

    By Abel's summation these bound a band-limited signal outside its file: with Ω = π·numerator/denominator, the
    low-pass at Ω, Σ_k v[k]·sin(Ω(t − k))/(π(t − k)), is at most A/(π·d) at a distance d before the first frame (A the
    largest partial sum from the start) or after the last (from the end), as 1/(t − k) is monotonic in k. Ω = π
    gives the plain sinc sum, whose phases are (−1)^k."""
    frames, channels = v.shape
    cos, sin = cos_sin_pi(numerator * np.arange(frames, dtype=np.int64), denominator)
    phases = cos - 1j * sin
    del cos, sin
    first, last = np.empty(channels), np.empty(channels)

    def task(channel: int) -> None:  # each channel is its own, so they run side by side
        sums = np.multiply(v[:, channel], phases)
        np.cumsum(sums, out=sums)
        total = sums[-1]
        margin = 2 * frames * np.finfo(np.float64).eps * float(np.abs(v[:, channel]).sum())
        magnitudes = np.abs(sums)
        first[channel] = float(magnitudes.max()) + margin
        np.subtract(total, sums[:-1], out=sums[:-1])
        np.abs(sums[:-1], out=magnitudes[:-1])
        last[channel] = max(abs(total), float(magnitudes[:-1].max(initial=0.0))) + margin

    parallel(task, range(channels))
    return first, last


def tail_bound(first: np.ndarray, last: np.ndarray, distance: float, spacing: float) -> np.ndarray:
    """Upper bounds of Σ |x(t)|² over points t spaced at least `spacing` apart and at least `distance` outside the
    file, for a band-limited x with Abel amplitudes `first` and `last` (see abel): Σ_i (A/(π(d + i·s)))², which is
    at most A²/π²·(1/d² + 1/(s·d))."""
    return (first ** 2 + last ** 2) / np.pi ** 2 * (1 / distance ** 2 + 1 / (spacing * distance))


def lag_model(values: np.ndarray, first: int, centre: int, reach: float, cancelled):
    """r(centre + φ) and r′ for |φ| ≤ reach, where r is the Whittaker–Shannon interpolation of `values` (r at the
    whole lags first, first + 1, …), as SincCurve.model, but reaching further: lags within `near` of the centre are
    summed directly, and for the rest 1/(j + φ) = Σ_s (−φ)^s / j^(s+1) with |φ/j| at most 1/4, cut off below 1e-18."""
    count = len(values)
    offset = centre - first
    near_count = math.ceil(reach) + max(NEAR, 3 * math.ceil(reach))
    ratio = reach / (near_count + 1)
    terms = max(2, math.ceil(math.log(1e18) / math.log(1 / ratio)) + 1) if reach > 0 else 1
    near = np.arange(-near_count, near_count + 1)  # j = centre − D
    index = offset - near
    near_values = np.where((index >= 0) & (index < count), values[np.clip(index, 0, count - 1)], 0.0)
    far = far_sums(values, offset, near_count + 1, terms, cancelled)
    powers = np.arange(terms)

    def evaluate(phi) -> tuple[np.ndarray, np.ndarray]:
        phi = np.atleast_1d(np.asarray(phi, dtype=np.float64))
        whole = np.round(phi)
        psi = phi - whole  # exact; sin(πφ) = (−1)^whole·sin(πψ), reduced exactly
        cos, sin = np.cos(np.pi * psi), np.sin(np.pi * psi)
        jj = near[None, :] + whole[:, None].astype(np.int64)  # t = jj + ψ
        sign = np.where(jj % 2, -1.0, 1.0)
        t = jj + psi[:, None]
        with np.errstate(divide="ignore", invalid="ignore"):
            kernel = sign * sin[:, None] / (np.pi * t)
            slope = (sign * cos[:, None] - kernel) / t  # sinc′(t) = (cos πt − sinc t)/t
        rows, columns = np.nonzero(jj == 0)
        if len(rows):
            kernel[rows, columns], slope[rows, columns] = sinc_series(psi[rows])
        r, dr = kernel @ near_values, slope @ near_values
        minus = -phi[:, None]
        poly = (minus ** powers) @ far
        dpoly = -((powers[1:] * minus ** (powers[1:] - 1)) @ far[1:]) if terms > 1 else np.zeros_like(phi)
        turn = np.where(whole % 2, -1.0, 1.0)
        return r + turn * sin / np.pi * poly, dr + turn * (cos * poly + sin / np.pi * dpoly)

    return evaluate


def rfft_weights(size: int) -> np.ndarray:
    """How many times each bin of an rfft of length `size` counts in Parseval's sum."""
    weights = np.full(size // 2 + 1, 2.0)
    weights[0] = 1
    if size % 2 == 0:
        weights[-1] = 1
    return weights


def lag_clusters(units: list) -> list:
    """Sorted units grouped into (first, last) runs at most 2·MODEL_REACH units wide."""
    groups = []
    for unit in units:
        if groups and unit - groups[-1][0] < 2 * MODEL_REACH:
            groups[-1][1] = unit
        else:
            groups.append([unit, unit])
    return [tuple(g) for g in groups]
