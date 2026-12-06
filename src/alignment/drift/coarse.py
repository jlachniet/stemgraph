"""For DriftSearch: its coarse levels of detail, made by low-passing and decimating both files."""

import math

import numpy as np

from alignment.drift.bounds import Spectrum, abel, tail_bound
from alignment.drift.geometry import DRIFT_RATIO, DRIFT_SHORTEST, RHO
from alignment.drift.levels import Level
from alignment.lag.curves import ROUNDING
from alignment.lag.peaks import slope_norms
from dsp.audio import Cancelled
from dsp.resampler import fast_length

CACHE_COARSE = 8     # coarse slices kept while searching
DRIFT_MARGIN = 65536  # frames kept past the file in a coarse signal (its low-pass tails further out are bounded)



class CoarseLevels:
    """For DriftSearch: its coarse levels of detail, made by low-passing and decimating both files."""

    def _coarse(self, factor: int):
        """The level decimated by `factor`, or None if the files are too short or its bound can't drop anything.

        b is low-passed at Ω′ and x at Ω_x ≥ Ω′/(1 − ρ), with (1 + ρ)·Ω_x ≤ π/K (K = factor), by masking their DFTs
        of length P: with the cutoffs between bins, that's exactly the ideal low-pass made periodic. Then:

        - C = ⟨b, y⟩ splits into the band below Ω′, which only needs x below Ω′/σ, and the rest, at most
          ‖b_{>Ω′}‖·‖w_{>Ω′}‖ ≤ ‖b_{>Ω′}‖·(‖x_{>Ω′/(1+ρ)}‖ + ‖x_{>π/(1+ρ)}‖)/(1 − ρ)^½, plus ‖b‖·√T for the warp's
          range.
        - Below Ω′ both are band-limited to π/K, so their inner product is K times the sum over every K-th sample:
          K·C_K(ε, τ/K) for b_K and x_K, those samples, with x_K warped about p/K. The warp of x_K matches x's.
        - b_K and x_K are known up to the periodic copies, at most 3(π − 2)A/(πP) at each point by Abel's summation
          (with A from abel and P > 2(frames + DRIFT_MARGIN), the copies' kernel π/(P·sin(πa/P)) − 1/a is monotonic),
          and are cut off DRIFT_MARGIN past the files, beyond which their tails are bounded by tail_bound.
        """
        x, b, size, cancelled = self.x, self.b, self.size, self.cancelled
        frames, reference_frames = len(x), len(b)
        if min(frames, reference_frames) < DRIFT_SHORTEST * factor:
            return None
        a, d = DRIFT_RATIO
        k_x = ((a * size) // (d * factor) - 1) // 2  # (2k_x + 1)·(1 + ρ)·K ≤ P
        k_b = (((a - 1) * (2 * k_x + 1)) // a - 1) // 2  # 2k_b + 1 ≤ (1 − ρ)(2k_x + 1)
        if k_b < 1:
            return None
        omega_b = np.pi * (2 * k_b + 1) / size
        b_high = self.bs.above(omega_b)
        band = (np.sqrt(self.xs.above(omega_b * a / d)) + np.sqrt(self.high)) / math.sqrt(1 - RHO)
        error = self.b_norm * np.sqrt(self.tail) + np.sqrt(b_high) * band
        if float(np.sum(error)) >= 0.9 * float(np.sum(self.b_norm)) * self.norm_low(-RHO, RHO):
            return None  # it couldn't drop anything even at the best J there could be, ‖b‖
        margin = DRIFT_MARGIN // factor
        x_length = (frames - 1 + DRIFT_MARGIN) // factor + margin + 1
        b_length = (reference_frames - 1 + DRIFT_MARGIN) // factor + margin + 1
        x_k = self._lowpass(self.x_spectra, k_x, factor, -margin, x_length)
        b_k = self._lowpass(self.b_spectra, k_b, factor, -margin, b_length)
        distance = DRIFT_MARGIN - factor + 1

        def missing(v, numerator, length):
            first, last = abel(v, numerator, size)
            point = 3 * (np.pi - 2) * first / (np.pi * size)
            return np.sqrt(length) * point + np.sqrt(tail_bound(first, last, distance, factor)), first, last

        x_missing, x_first, x_last = missing(x, 2 * k_x + 1, x_length)
        b_missing, _, _ = missing(b, 2 * k_b + 1, b_length)
        outside = tail_bound(x_first, x_last, distance, factor * (1 - RHO))  # x_K's warp beyond its range
        b_k_norm = np.sqrt(np.einsum("nc,nc->c", b_k, b_k))
        error = error + factor * (b_missing * self.x_norm / math.sqrt(factor * (1 - RHO))
                                  + b_k_norm * (x_missing * math.sqrt(2 / (1 - RHO)) + np.sqrt(outside)))
        pivot = self.pivot // factor + margin
        first = math.floor(-RHO * pivot / (1 - RHO)) - 1
        last = math.ceil((x_length - 1 - RHO * pivot) / (1 - RHO)) + 1
        count = last - first + 1
        level_size = fast_length(count + b_length - 1)
        spectrum = Spectrum(x_k, None, fast_length(2 * x_length - 1), cancelled)
        edge = max(pivot - first, last - pivot)
        top = spectrum.above(np.pi * (2 * a - d) / d)
        k_sigma = float(np.sum(b_k_norm * edge ** 2 * np.sqrt((spectrum.curve ** 2 + np.pi ** 4 * top) / (1 - RHO))))
        slope = (math.sqrt(1 + RHO) * (spectrum.slope + np.pi * x_missing)
                 + np.pi * (x_missing * math.sqrt(2 / (1 - RHO)) + np.sqrt(outside)))
        k_tau = float(slope_norms(b_k, cancelled) @ slope)
        w_norm = np.sqrt(spectrum.energy * 2 / (1 - RHO))  # ‖w_K‖ at most
        rounding = 8 * ROUNDING * math.log2(level_size) * float(np.sum(b_k_norm * w_norm))
        total = float(np.sum(error)) + factor * rounding
        if total >= 0.9 * float(np.sum(self.b_norm)) * self.norm_low(-RHO, RHO):
            return None
        return Level(self, x_k, np.fft.rfft(b_k.T, level_size), b_length, level_size, pivot, first, count, factor,
                      -first, k_sigma, k_tau, total, CACHE_COARSE)

    def _lowpass(self, spectra: np.ndarray, cut: int, factor: int, origin: int, length: int) -> np.ndarray:
        """Every factor-th sample of the signal whose DFTs of length P are `spectra`, low-passed by keeping bins
        0 … cut, at frames factor·(origin + j) for j = 0 … length − 1. The kept bins all fit below the Nyquist
        frequency of length P/factor, so that's one short inverse DFT."""
        period = self.size // factor
        index = (np.arange(length) + origin) % period
        out = np.empty((length, spectra.shape[0]))
        for channel in range(spectra.shape[0]):
            if self.cancelled and self.cancelled():
                raise Cancelled
            kept = np.zeros(period // 2 + 1, dtype=np.complex128)
            kept[:cut + 1] = spectra[channel, :cut + 1]
            out[:, channel] = np.fft.irfft(kept, period)[index] / factor
        return out
