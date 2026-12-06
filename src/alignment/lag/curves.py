"""Local models of cross-correlation curves near a lag, which the sub-sample alignment searches maximise."""

import math
from collections.abc import Iterable

import numpy as np

from dsp.audio import Cancelled
from dsp.parallel import parallel
from dsp.resampler import NEAR, TERMS, cos_sin_pi, fast_length

PHAT_TERMS = 26      # Taylor terms of a GCC-PHAT local model; the rest is below (π/2)**26/26! ≈ 3e-22, relative
SINC_TERMS = 15      # Taylor terms of sinc near 0; the rest is below (π/2)**30/31! ≈ 1e-28
FAR_BLOCK = 1 << 20  # lags per block when a cross-correlation local model sums its far terms
PAIRWISE_LEAF = 1 << 16  # longest piece far_sums sums at once: numpy sums one this long in a single call
PAIRWISE_GROUP = 8  # pieces per task when power_sums spreads them over the workers
KERNEL_CACHE = 1 << 27  # bytes of grid kernels a search level keeps for reuse (see sinc_kernel)

ROUNDING = 64 * np.finfo(np.float64).eps


def sinc_kernel(count: int, size: int, numerator: int, denominator: int, kernels: dict | None) -> np.ndarray:
    """The rfft of length `size` of sinc(j + numerator/denominator) for j = −(count − 1) … count − 1, placed
    circularly: what SincCurve.grid convolves with. It depends only on these, so curves of the same length can
    share it through `kernels`, if given, which keeps them while they add up to at most KERNEL_CACHE bytes."""
    key = (count, size, numerator, denominator)
    if kernels is not None and key in kernels:
        return kernels[key]
    j = np.arange(-(count - 1), count)
    _, sin = cos_sin_pi(j * denominator + numerator, denominator)  # sin(π(j + φ)), reduced exactly
    kernel = np.zeros(size)
    kernel[j % size] = sin / (np.pi * (j + numerator / denominator))
    found = np.fft.rfft(kernel)
    if kernels is not None and found.nbytes + sum(value.nbytes for value in kernels.values()) <= KERNEL_CACHE:
        kernels[key] = found
    return found


class SincCurve:
    """Plain cross-correlation between whole lags: r(τ) = Σ_D r[D]·sinc(τ − D)."""

    def __init__(self, values: np.ndarray, first: int, curvature: float, energies: float, cancelled,
                 kernels: dict | None = None):
        """`curvature` ≥ |r″| everywhere; `energies` is the product of the two signals' energies, which bounds r².
        `kernels` keeps grid kernels for other curves of the same length (see sinc_kernel)."""
        self.values, self.first, self.cancelled, self.kernels = values, first, cancelled, kernels
        count = len(values)
        self.size = fast_length(2 * count - 1)  # circular convolutions of this length don't wrap for any lag
        self.spectrum = None
        scale = max(math.sqrt(float(values @ values)), math.sqrt(energies))
        self.error = ROUNDING * math.log2(self.size) * scale
        self.curvature = curvature

    def grid(self, numerator: int, denominator: int) -> np.ndarray:
        """r(D + φ) for every cell D, with φ = numerator/denominator in (0, 1), as one circular convolution of r
        with sinc(j + φ), j = −(count − 1) … count − 1."""
        count = len(self.values)
        if self.spectrum is None:
            self.spectrum = np.fft.rfft(self.values, self.size)
        return np.fft.irfft(self.spectrum * sinc_kernel(count, self.size, numerator, denominator, self.kernels),
                            self.size)[:count - 1]

    def model(self, centre: int):
        """r(centre + φ) and r′ for |φ| ≤ ½. Lags within NEAR of the centre are summed directly; for the rest, as in
        `resample`, sinc(j + φ) = (−1)^j·sin(πφ)/(π(j + φ)) and 1/(j + φ) = Σ_s (−φ)^s / j^(s+1), so they reduce to
        TERMS sums worked out once, F_s = Σ r[m]·(−1)^j / j^(s+1) over j = centre − m with |j| ≥ NEAR. With
        |φ| ≤ ½ the series is cut off below (1/64)^TERMS relative."""
        values, count = self.values, len(self.values)
        offset = centre - self.first  # the centre's index in values
        near = np.arange(-NEAR + 1, NEAR)  # j = centre − m
        index = offset - near
        near_values = np.where((index >= 0) & (index < count), values[np.clip(index, 0, count - 1)], 0.0)
        far = far_sums(values, offset, NEAR, TERMS, self.cancelled)
        near_sign = np.where(near % 2, -1.0, 1.0)
        zero = NEAR - 1  # the column of j = 0
        powers = np.arange(TERMS)

        def evaluate(phi: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
            phi = np.asarray(phi, dtype=np.float64)
            cos, sin = np.cos(np.pi * phi), np.sin(np.pi * phi)
            t = near[None, :] + phi[:, None]
            with np.errstate(divide="ignore", invalid="ignore"):
                kernel = near_sign * sin[:, None] / (np.pi * t)
                slope = (near_sign * cos[:, None] - kernel) / t  # sinc′(t) = (cos πt − sinc t)/t
            kernel[:, zero], slope[:, zero] = sinc_series(phi)
            r, dr = kernel @ near_values, slope @ near_values
            # Far: sin(πφ)/π · P(φ), P(φ) = Σ_s (−φ)^s·F_s
            minus = -phi[:, None]
            poly = (minus ** powers) @ far
            dpoly = -((powers[1:] * minus ** (powers[1:] - 1)) @ far[1:])
            return r + sin / np.pi * poly, dr + cos * poly + sin / np.pi * dpoly

        return evaluate


def pairwise_leaves(count: int) -> list[tuple[int, int]]:
    """The pieces, in order, at most PAIRWISE_LEAF long, that numpy's pairwise summation of `count` contiguous
    float64 values splits them into: halves, each rounded down to a multiple of 8 for the first, until short enough.
    Summing each with .sum() and adding the sums as pairwise_join does gives exactly the whole's .sum()."""
    leaves = []

    def split(low: int, high: int) -> None:
        if high - low <= PAIRWISE_LEAF:
            leaves.append((low, high))
            return
        half = (high - low) // 2
        half -= half % 8
        split(low, low + half)
        split(low + half, high)

    split(0, count)
    return leaves


def pairwise_join(sums: Iterable, count: int):
    """The sum of `count` values from the sums of their pairwise_leaves, added in numpy's order."""
    sums = iter(sums)

    def join(low: int, high: int):
        if high - low <= PAIRWISE_LEAF:
            return next(sums)
        half = (high - low) // 2
        half -= half % 8
        left = join(low, low + half)
        return left + join(low + half, high)

    return join(0, count)


def power_sums(term: np.ndarray, ratio: np.ndarray, count: int) -> list:
    """The sums of term, term·ratio, term·ratio·ratio, … (`count` of them, each product formed from the last, as
    `term *= ratio` would), each exactly as .sum() would add it up, but worked out a piece at a time (see
    pairwise_leaves), every power of a piece while it's in the cache, side by side. `term` is left as it is."""
    length = len(term)
    leaves = pairwise_leaves(length)
    groups = [leaves[i:i + PAIRWISE_GROUP] for i in range(0, len(leaves), PAIRWISE_GROUP)]

    def group_sums(group: list) -> list:
        found = []
        for low, high in group:
            piece = term[low:high].copy()
            sums = []
            for k in range(count):
                sums.append(piece.sum())
                if k + 1 < count:
                    piece *= ratio[low:high]
            found.append(sums)
        return found

    sums = [leaf for found in parallel(group_sums, groups) for leaf in found]
    return [pairwise_join((leaf[k] for leaf in sums), length) for k in range(count)]


def far_sums(values: np.ndarray, offset: int, nearest: int, terms: int, cancelled) -> np.ndarray:
    """F_s = Σ values[m]·(−1)^j / j^(s+1) over j = offset − m with |j| ≥ nearest, for s = 0 … terms − 1: the far
    sums of a local model. Blocks of FAR_BLOCK lags are summed side by side, then added up in order.

    Each block's sums are those of numpy's .sum() over the whole block, but worked out a piece at a time (see
    pairwise_leaves), every power of a piece while it's in the cache, rather than a pass over the block per power.
    """
    count = len(values)

    def block(start: int) -> list:
        if cancelled and cancelled():
            raise Cancelled
        length = min(FAR_BLOCK, count - start)
        leaves = pairwise_leaves(length)
        sums = np.empty((terms, len(leaves)))
        for i, (low, high) in enumerate(leaves):
            j = offset - np.arange(start + low, start + high)
            inverse = np.zeros(len(j))
            keep = np.abs(j) >= nearest
            inverse[keep] = 1 / j[keep]
            term = np.where(j % 2, -1.0, 1.0) * values[start + low:start + high] * inverse
            for s in range(terms):
                sums[s, i] = term.sum()
                term *= inverse
        return [pairwise_join(sums[s], length) for s in range(terms)]

    far = np.zeros(terms)
    for sums in parallel(block, range(0, count, FAR_BLOCK)):
        for s in range(terms):
            far[s] += sums[s]
    return far


class PhatCurve:
    """GCC-PHAT between whole lags: r(τ) = (1/N)·Σ_k c_k·Re(W[k]·e^(iω_kτ)) over the stored half spectrum, with
    c_k = 2 except 1 for DC and an even N's Nyquist bin."""

    def __init__(self, spectrum: np.ndarray, size: int, first: int, count: int):
        self.spectrum, self.size, self.first, self.count = spectrum, size, first, count
        k = np.arange(len(spectrum))
        self.weight = np.full(len(spectrum), 2.0)
        self.weight[0] = 1
        if size % 2 == 0:
            self.weight[-1] = 1
        self.omega = 2 * np.pi * k / size
        self.curvature = float(np.sum(self.weight * np.abs(spectrum) * self.omega ** 2)) / size * (1 + 1e-9)
        self.error = ROUNDING * math.log2(max(size, 2))  # |W| ≤ 1, so r and its rounding are at most of order 1

    def grid(self, numerator: int, denominator: int) -> np.ndarray:
        """r(D + φ) for every cell D, with φ = numerator/denominator in (0, 1): W·e^(iω_kφ) transformed back."""
        k = np.arange(len(self.spectrum))
        cos, sin = cos_sin_pi(2 * k * numerator, self.size * denominator)  # ω_k·φ = π·2kφ/N, reduced exactly
        r = np.fft.irfft(self.spectrum * (cos + 1j * sin), self.size)
        return r[np.arange(self.first, self.first + self.count - 1) % self.size]

    def model(self, centre: int):
        """r(centre + φ) and r′ for |φ| ≤ ½, as the Taylor polynomial Σ_s μ_s·φ^s with
        μ_s = (1/N)·Σ_k c_k·Re(W[k]·e^(iω_k·centre)·(iω_k)^s)/s!. As |ω_k·φ| ≤ π/2, the terms left out add up to
        below (π/2)^PHAT_TERMS/PHAT_TERMS! relative."""
        k = np.arange(len(self.spectrum))
        cos, sin = cos_sin_pi(2 * ((k * centre) % self.size), self.size)  # ω_k·centre, reduced exactly
        z = self.weight * self.spectrum * (cos + 1j * sin) / self.size
        # Re(z·(iω)^s) is (−1)^q·ω^2q·Re z for s = 2q and −(−1)^q·ω^(2q+1)·Im z for s = 2q + 1.
        even, odd = z.real.copy(), z.imag * self.omega
        del z
        square = self.omega ** 2
        even_sums = power_sums(even, square, (PHAT_TERMS + 1) // 2)
        odd_sums = power_sums(odd, square, PHAT_TERMS // 2)
        del even, odd, square
        coefficients = np.empty(PHAT_TERMS)
        for s in range(0, PHAT_TERMS, 2):
            sign = -1.0 if s % 4 else 1.0
            coefficients[s] = sign * even_sums[s // 2] / math.factorial(s)
            if s + 1 < PHAT_TERMS:
                coefficients[s + 1] = -sign * odd_sums[s // 2] / math.factorial(s + 1)
        derivative = coefficients[1:] * np.arange(1, PHAT_TERMS)

        def evaluate(phi: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
            phi = np.asarray(phi, dtype=np.float64)
            return (np.polynomial.polynomial.polyval(phi, coefficients),
                    np.polynomial.polynomial.polyval(phi, derivative))

        return evaluate


def sinc_series(phi: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """sinc(φ) and sinc′(φ) for |φ| ≤ ½, from their Taylor series, which (unlike sin(πφ)/(πφ)) don't cancel as
    φ → 0: sinc(φ) = Σ_n (−u)^n/(2n + 1)! and sinc′(φ) = π²φ·Σ_{n≥1} (−1)^n·2n·u^(n−1)/(2n + 1)!, u = (πφ)²."""
    u = (np.pi * phi) ** 2
    value, slope = np.zeros_like(phi), np.zeros_like(phi)
    for n in reversed(range(SINC_TERMS)):
        value = value * u + (-1) ** n / math.factorial(2 * n + 1)
        if n > 0:
            slope = slope * u + (-1) ** n * 2 * n / math.factorial(2 * n + 1)
    return value, np.pi ** 2 * phi * slope
