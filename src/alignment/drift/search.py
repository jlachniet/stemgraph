"""The branch and bound search for the speed and lag that best line up two recordings."""

import math

import numpy as np

from alignment.drift.bounds import Spectrum, abel, tail_bound
from alignment.drift.coarse import DRIFT_MARGIN, CoarseLevels
from alignment.drift.final import FinalSearch
from alignment.drift.geometry import DRIFT_LEVELS, DRIFT_PAD, DRIFT_RATIO, DRIFT_SHORTEST, RHO, drift_geometry
from alignment.drift.levels import Level, Slice
from alignment.lag.curves import ROUNDING
from alignment.lag.peaks import local_maximum
from alignment.lag.search import best_lag
from dsp.audio import Cancelled
from dsp.parallel import parallel
from dsp.resampler import fast_length

DRIFT_FINAL = 0.5    # the full-rate search's narrowest range of speeds, in frames of drift at the warp's edges
ESTIMATE_CHUNKS = 9  # chunks of x whose lags give a first estimate of the speed
ESTIMATE_CHUNK = 1 << 15  # frames in each, at most
ESTIMATE_REACH = 64  # frames past the drift a chunk's lag is searched for, either side of the middle chunk's
ESTIMATE_STEP = 2.0  # frames of drift at the warp's edges between the speeds of the estimate's first parabola
ESTIMATE_ROUNDS = 2  # parabolas, each over speeds a quarter as far apart
CACHE_FULL = 3       # full-rate slices kept while searching


class DriftSearch(CoarseLevels, FinalSearch):
    """The branch and bound of find_speed_and_offset.

    Bounds, for x (Nx frames) warped about p over m in a range wider than the file (see drift_geometry), with
    M = max|m − p|, per channel and summed (C adds the channels' correlations, and each is bounded on its own):

    - Speed: ∂²w/∂ε² [m] = (m − p)²·x″(t_m), so |∂²C/∂ε²| ≤ ‖b‖·M²·(Σ_m x″(t_m)²)^½. Points spaced σ apart sample
      x″ with no aliasing for σ ≤ 1, giving ‖x″‖²/σ by Parseval; for σ > 1 the band above π(2/σ − 1) overlaps its
      alias, at most doubling it, and there ω⁴ ≤ π⁴.
    - Lag: |∂²C/∂λ²| ≤ ‖b′‖·‖w′‖, with ‖w′‖ ≤ √σ·‖x′‖ + π·(E_{>π/σ}/σ)^½ (the alias) + π·√T, where T bounds the
      part of x's warp outside the range of m, by abel, as that range reaches DRIFT_PAD past the file.
    - Energy: ‖w‖² ≥ (‖x‖² − E_{>π(2/σ − 1)})/σ − T, Parseval again.
    - Coarse levels (see _coarse): |C(ε, τ)| ≤ K·|C_K(ε, τ/K)| + E_K.

    Over an interval of speeds of width h between two slices, |C| is at most the larger of its bounds at the two
    slices plus k_sigma·h²/8 (linear interpolation's error), and J at most that over the least ‖w‖.
    """

    def __init__(self, x: np.ndarray, b: np.ndarray, cancelled):
        self.x, self.b, self.cancelled = x, b, cancelled
        frames, reference_frames = len(x), len(b)
        self.pivot, self.first, count = drift_geometry(frames)
        need = max(2 * max(frames, reference_frames), count + reference_frames - 1)
        if min(frames, reference_frames) >= DRIFT_SHORTEST * min(DRIFT_LEVELS):  # room for the coarse levels' copies
            need = max(need, 2 * (max(frames, reference_frames) + DRIFT_MARGIN) + 2)
        block = max(DRIFT_LEVELS)  # so that every level's decimation divides it
        self.size = size = block * fast_length(-(-need // block))
        self.x_spectra = np.empty((x.shape[1], size // 2 + 1), dtype=np.complex128)
        self.b_spectra = np.empty((b.shape[1], size // 2 + 1), dtype=np.complex128)

        def transform(item: tuple) -> None:  # each row is its own transform, so they run side by side
            out, row, signal = item
            np.fft.rfft(signal[:, row], size, out=out[row])

        parallel(transform, [(out, row, signal) for out, signal in ((self.x_spectra, x), (self.b_spectra, b))
                              for row in range(signal.shape[1])])
        self.xs = Spectrum(x, self.x_spectra, size, cancelled)
        self.bs = Spectrum(b, self.b_spectra, size, cancelled)
        self.x_norm, self.b_norm = np.sqrt(self.xs.energy), np.sqrt(self.bs.energy)
        self.tail = tail_bound(*abel(x, 1, 1), DRIFT_PAD, 1 - RHO)
        a, d = DRIFT_RATIO
        self.top = self.xs.above(np.pi * (2 * a - d) / d)  # E above π(2/(1 + ρ) − 1)
        self.high = self.xs.above(np.pi * a / d)  # E above π/(1 + ρ)
        self.tol = 64 * ROUNDING * math.log2(size) * float(np.sum(self.b_norm))
        self.best, self.point = 0.0, (0.0, 0.0, 0.0)
        self.coarse_best = (-1.0, 0.0)
        self._derivatives = None
        edge = max(self.pivot - self.first, self.first + count - 1 - self.pivot)
        sampled = np.sqrt((self.xs.curve ** 2 + np.pi ** 4 * self.top) / (1 - RHO))  # (Σ_m x″(t_m)²)^½ at most
        k_sigma = float(np.sum(self.b_norm * edge ** 2 * sampled))
        slope = math.sqrt(1 + RHO) * self.xs.slope + np.pi * np.sqrt(self.high / (1 - RHO)) + np.pi * np.sqrt(self.tail)
        k_tau = float(self.bs.slope @ slope)
        self.full = Level(self, x, self.b_spectra, reference_frames, size, self.pivot, self.first, count, 1,
                           -self.first, k_sigma, k_tau, 0.0, CACHE_FULL)

    def offer(self, found: Slice, lag: float, value: float):
        """A point where C is known exactly: array lag `lag` of a full-rate slice."""
        if found.norm2 > 0 and abs(value) / math.sqrt(found.norm2) > self.best:
            self.best = abs(value) / math.sqrt(found.norm2)
            self.point = (found.epsilon, lag - self.first, value)

    def norm_low(self, low: float, high: float) -> float:
        """A lower bound of ‖w_ε‖ for low ≤ ε ≤ high."""
        energy = self.xs.energy * (1 - 1e-12) - (self.top if high > 0 else 0.0)
        value = float(np.sum(energy / (1 + high) - self.tail))
        return math.sqrt(value) if value > 0 else 0.0

    def run(self) -> tuple[float, float, float]:
        """(ε, lag, C there) at the best point."""
        lag, value = best_lag(self.x, self.b, False, self.cancelled)
        at_one = abs(value) / math.sqrt(float(np.sum(self.x * self.x)))
        self.best, self.point = at_one, (0.0, lag, value)
        self._estimate()
        regions, previous = None, None
        for level in self._levels():
            if regions is None:
                units = np.arange(level.units)
                regions = [(-RHO, 0.0, units), (0.0, RHO, units)]
            else:
                regions = [(low, high, level.units_from(previous, units)) for low, high, units in regions]
                regions = [region for region in regions if len(region[2])]
            regions = self._search_level(level, regions)
            if not regions:
                break
            if not level.full:
                self._improve(level)
            previous = level
        if regions:
            self._final(regions)
        if at_one >= self.best - self.tol:
            return 0.0, lag, value
        epsilon, lag, value = self.point
        return (1 + epsilon) - 1, lag, value  # a speed that 1 + ε holds exactly

    def _estimate(self):
        """A good point to start from, which lets every level drop more. Short chunks of x spread along it line up
        at lags that drift by (k − p)·(1/σ − 1) (x's frame k lands at p + (k − p)/σ + τ), so a line through them gives
        the speed; parabolas through J's best over the lags then refine it. Nothing depends on this being right: it
        only offers points whose J is worked out exactly."""
        frames, reference_frames = len(self.x), len(self.b)
        chunk = min(frames // (2 * ESTIMATE_CHUNKS), ESTIMATE_CHUNK)
        if chunk < DRIFT_SHORTEST:
            return
        starts = np.linspace(0, frames - chunk, ESTIMATE_CHUNKS).astype(np.int64)
        middle = starts[len(starts) // 2]
        lag, value = best_lag(self.x[middle:middle + chunk], self.b, False, self.cancelled, False)
        if value == 0:
            return
        centre = lag - middle  # how far the middle chunk moved
        reach = math.ceil(RHO * frames) + ESTIMATE_REACH
        places, moves = [], []
        for start in starts.tolist():
            if self.cancelled and self.cancelled():
                raise Cancelled
            low = int(max(0, start + centre - reach))
            near = self.b[low:int(min(reference_frames, start + centre + chunk + reach))]
            if len(near) == 0:
                continue
            fine, value = best_lag(self.x[start:start + chunk], near, False, self.cancelled, True)
            if value != 0:
                places.append(start)
                moves.append(fine + low - start)
        if len(places) < 2:
            return
        places, moves = np.array(places, dtype=np.float64), np.array(moves)
        slopes = [(moves[j] - moves[i]) / (places[j] - places[i])
                  for i in range(len(places)) for j in range(i + 1, len(places))]
        epsilon = min(max(1 / (1 + float(np.median(slopes))) - 1, -RHO), RHO)  # robust to chunks that went astray
        step = ESTIMATE_STEP / self.full.edge
        for _ in range(ESTIMATE_ROUNDS):
            points = [min(max(e, -RHO), RHO) for e in (epsilon - step, epsilon, epsilon + step)]
            values = []
            for found in self.full.slices(points):
                values.append(float(np.abs(found.values).max()) / math.sqrt(found.norm2))
            bend = values[0] - 2 * values[1] + values[2]
            if not bend < 0:
                epsilon = points[int(np.argmax(values))]
                continue
            shift = step * (values[0] - values[2]) / (2 * bend)
            epsilon = min(max(epsilon + max(-2 * step, min(2 * step, shift)), -RHO), RHO)
            step /= 4
        self._improve_at(epsilon)

    def _levels(self):
        for factor in DRIFT_LEVELS:
            level = self._coarse(factor)
            if level is not None:
                yield level
        self.x_spectra = None
        yield self.full

    def _search_level(self, level: Level, regions: list) -> list:
        """Branch and bound over intervals of speeds × units at one level: the regions left for the next level."""
        done = []
        stack = regions[::-1]
        scale = level.scale
        self.coarse_best = (-1.0, 0.0)
        while stack:
            if self.cancelled and self.cancelled():
                raise Cancelled
            low, high, units = stack.pop()
            h = high - low
            narrow = h * level.edge <= (DRIFT_FINAL if level.full else 1 / 16)
            e_term = level.k_sigma * h * h / 8
            denominator = self.norm_low(low, high)
            # Lag bounds worth refining: within a quarter of what's left to prune with, unless the speed's term
            # is larger anyway.
            slack = max(e_term, ((self.best + self.tol) * denominator - level.error) / (4 * scale))
            if denominator > 0:
                ends = tuple(level.slices([low, high]))
                bound = np.maximum(ends[0].bound(units, slack), ends[1].bound(units, slack))
                keep = (scale * (bound + e_term) + level.error) / denominator > self.best + self.tol
                units = units[keep]
                if not len(units):
                    continue
                if not level.full:
                    for end in ends:
                        i = int(np.argmax(end.cell_max[units]))
                        if end.cell_max[units[i]] > self.coarse_best[0]:
                            self.coarse_best = (float(end.cell_max[units[i]]), end.epsilon)
            middle = (low + high) / 2
            if narrow or middle in (low, high) or (not level.full and scale * e_term <= level.error / 4):
                done.append((low, high, units))
                continue
            stack.append((middle, high, units))
            stack.append((low, middle, units))
        return done

    def _improve(self, level: Level):
        """The best point so far after a coarse level, worked out at the full rate (a good point found early lets
        the finer levels drop more)."""
        if self.coarse_best[0] >= 0:
            self._improve_at(self.coarse_best[1])

    def _improve_at(self, epsilon: float):
        """The full-rate slice at `epsilon` offers its best whole lag, then the best lag near it."""
        found = self.full.slice(epsilon)
        i = int(np.argmax(np.abs(found.values)))
        centre = self.full.lag_first + i
        low, high = max(-1.0, -float(i)), min(1.0, float(len(found.values) - 1 - i))
        phi, value = local_maximum(found.model(centre, 1.0), low, high, self.full.k_tau,
                                    self.best * math.sqrt(found.norm2), self.full.round)
        self.offer(found, centre + phi, value)


