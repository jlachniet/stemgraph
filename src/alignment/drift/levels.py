"""The drift search's levels of detail and its slices: correlations at one speed."""

import math
from collections import OrderedDict
from concurrent.futures import wait

import numpy as np

from alignment.drift.bounds import lag_clusters, lag_model, rfft_weights
from alignment.drift.geometry import MAX_DRIFT, RHO
from alignment.drift.warper import Warper
from alignment.lag.curves import ROUNDING, SincCurve
from alignment.lag.peaks import envelope
from dsp.audio import Cancelled
from dsp.parallel import helper, parallel

DRIFT_LOCAL = 32     # lag cells bounded one by one with local models; more get grid passes over every lag
GRID_MAX = 4         # the finest grid pass puts points 2**−4 of a sample apart
MODEL_POINTS = 32    # points per lag cell where a local model is sampled to bound the cell


class Level:
    """The search at one rate: `a` warped about `pivot` over m in first … first + count − 1 (see Warper), against
    the signal whose rffts of length `size` are `b_spectra`. Array lag s (w[i] meeting b[i + s]) is the lag
    τ = scale·(s + offset) at the full rate. k_sigma ≥ |∂²C/∂ε²| and k_tau ≥ |∂²C/∂s²| everywhere, and `error`
    bounds what this level's C, times `scale`, can miss of the full rate's (0 at the full rate). A unit is a lag
    cell s … s + 1."""

    def __init__(self, search, a, b_spectra, reference_frames, size, pivot, first, count, scale, offset,
                 k_sigma, k_tau, error, capacity):
        self.search, self.cancelled = search, search.cancelled
        self.warper = Warper(a, pivot, first, count, MAX_DRIFT, search.cancelled)
        self.b_spectra, self.reference_frames, self.size, self.count = b_spectra, reference_frames, size, count
        self.edge = max(pivot - first, first + count - 1 - pivot)  # the largest |m − p|
        self.scale, self.offset = scale, offset
        self.k_sigma, self.k_tau, self.error = k_sigma, k_tau, error
        self.full = scale == 1
        self.lag_first = -(count - 1)
        self.lags = count + reference_frames - 1
        self.units = self.lags - 1
        b_energy = float(np.sum(np.abs(b_spectra) ** 2 * rfft_weights(size)[None, :])) / size
        self.energies = 2 / (1 - RHO) * float(np.sum(a * a)) * b_energy  # ‖w‖² ≤ 2‖a‖²/(1 − ρ)
        self.round = ROUNDING * math.log2(size) * math.sqrt(self.energies)  # what a value's rounding can reach
        self.round_energy = ROUNDING * math.log2(size) * 2 / (1 - RHO) * float(np.sum(a * a))
        self.capacity, self.cache = capacity, OrderedDict()
        self.kernels = {}  # grid kernels, shared by the slices' curves (see lag.curves.sinc_kernel)

    def slice(self, epsilon: float, made: "Slice | None" = None) -> "Slice":
        """The slice at `epsilon`, from the cache, or else `made` (that slice, worked out ahead) or a new one."""
        found = self.cache.get(epsilon)
        if found is not None:
            self.cache.move_to_end(epsilon)
            return found
        found = made if made is not None else Slice(self, epsilon)
        self.cache[epsilon] = found
        while len(self.cache) > self.capacity:
            self.cache.popitem(last=False)
        if self.full:
            i = int(np.argmax(np.abs(found.values)))
            self.search.offer(found, self.lag_first + i, float(found.values[i]))
        return found

    def slices(self, epsilons: list):
        """slice(ε) for each of `epsilons` in turn, as a generator, exactly as calling slice() in that order would
        give. A new slice's transforms run on a helper thread while the next one's warp is worked out here, and
        while the caller uses the slice before: a lone transform leaves most of the workers idle."""
        epsilons = list(epsilons)
        ahead = []  # indices to work out ahead: the first time each ε not cached now comes up
        for i, epsilon in enumerate(epsilons):
            if epsilon not in self.cache and epsilon not in epsilons[:i]:
                ahead.append(i)
        pending = {}  # index: Future of its Slice
        queue = iter(ahead)

        def start_next() -> None:
            i = next(queue, None)
            if i is not None:
                w = self.warper.warp(epsilons[i])
                pending[i] = helper().submit(Slice, self, epsilons[i], w)

        try:
            start_next()
            for i, epsilon in enumerate(epsilons):
                made = None
                if i in pending:
                    start_next()  # its warp, while this one's transforms run
                    made = pending.pop(i).result()
                yield self.slice(epsilon, made)
        finally:
            for future in pending.values():
                future.cancel()
            wait(list(pending.values()))

    def units_from(self, level: "Level", units: np.ndarray) -> np.ndarray:
        """This level's units covering the lags of the cells `units` of a coarser `level`."""
        ratio = level.scale // self.scale
        start = level.scale * (level.lag_first + units + level.offset) // self.scale - self.offset - self.lag_first
        found = (start[:, None] + np.arange(ratio)).ravel()
        return np.unique(found[(found >= 0) & (found < self.units)])


class Slice:
    """A level's warp at speed 1 + `epsilon`: its energy and its correlation at every whole lag, with bounds on
    |C| over lag cells (from grid passes over every cell, or local models for a few)."""

    def __init__(self, level: Level, epsilon: float, w: np.ndarray | None = None):
        """`w` is the level's warp at `epsilon`, if already worked out."""
        self.level, self.epsilon = level, epsilon
        if w is None:
            w = level.warper.warp(epsilon)
        if level.cancelled and level.cancelled():
            raise Cancelled
        channels = w.shape[1]

        def task(item: tuple):  # a channel's product with the reference, or (for channel = channels) ‖w‖²
            w, channel = item
            if channel == channels:
                return float(np.einsum("ij,ij->", w, w))
            return level.b_spectra[channel] * np.conj(np.fft.rfft(w[:, channel], level.size))

        *products, self.norm2 = parallel(task, [(w, channel) for channel in range(channels + 1)])
        del w
        spectrum = products[0]
        spectrum += 0.0  # as if added to zeros, which turns −0 into 0
        for product in products[1:]:  # added in channel order
            spectrum += product
        del products
        r = np.fft.irfft(spectrum, level.size)
        del spectrum
        self.values = np.concatenate((r[level.size - level.count + 1:], r[:level.reference_frames]))
        self.grid_level = 0
        self._cell_max = None
        self.curve = None
        self.models = []  # (first unit, last unit + 1, centre lag, model)
        self.local = {}  # unit: bound

    @property
    def cell_max(self) -> np.ndarray:
        if self._cell_max is None:
            magnitudes = np.abs(self.values)
            self._cell_max = np.maximum(magnitudes[:-1], magnitudes[1:])
        return self._cell_max

    def bound(self, units: np.ndarray, slack: float) -> np.ndarray:
        """Upper bounds of |C| at this speed over each unit, aiming to be within `slack` of the truth."""
        level = self.level
        if len(units) > DRIFT_LOCAL:
            while level.k_tau / (8 * 4.0 ** self.grid_level) > slack and self.grid_level < GRID_MAX:
                self.refine()
            return self.cell_max[units] + level.k_tau / (8 * 4.0 ** self.grid_level) + level.round
        result = self.cell_max[units] + level.k_tau / (8 * 4.0 ** self.grid_level) + level.round
        if level.k_tau / (8 * 4.0 ** self.grid_level) > slack:
            self._models(units.tolist())
            for i, unit in enumerate(units.tolist()):
                result[i] = min(result[i], self.local_bound(unit))
        return result

    def refine(self):
        """A grid pass: |C| at the next finer grid of points within every cell."""
        level = self.level
        if self.curve is None:
            self.curve = SincCurve(self.values, level.lag_first, level.k_tau, level.energies, level.cancelled,
                                    level.kernels)
        self.grid_level += 1
        cell_max = self.cell_max
        for numerator in range(1, 1 << self.grid_level, 2):
            if level.cancelled and level.cancelled():
                raise Cancelled
            grid = self.curve.grid(numerator, 1 << self.grid_level)
            np.maximum(cell_max, np.abs(grid), out=cell_max)
            if level.full:
                i = int(np.argmax(np.abs(grid)))
                level.search.offer(self, level.lag_first + i + numerator / (1 << self.grid_level), float(grid[i]))
        if self.grid_level == GRID_MAX:
            self.curve = None

    def model(self, centre: int, reach: float):
        return lag_model(self.values, self.level.lag_first, centre, reach, self.level.cancelled)

    def _models(self, units: list):
        """Local models covering every cell of `units`, in clusters at most 2·MODEL_REACH cells wide."""
        need = sorted(u for u in units if u not in self.local and not any(lo <= u < hi for lo, hi, _, _ in self.models))
        lag_first = self.level.lag_first
        for lo, last in lag_clusters(need):
            low, high = lag_first + lo, lag_first + last + 1
            centre = (low + high) // 2
            self.models.append((lo, last + 1, centre, self.model(centre, max(centre - low, high - centre))))

    def local_bound(self, unit: int) -> float:
        """The most |C| reaches over a cell, by Breiman & Cutler's envelope between points of its local model."""
        found = self.local.get(unit)
        if found is not None:
            return found
        level = self.level
        _, _, centre, model = next(m for m in self.models if m[0] <= unit < m[1])
        phi = (level.lag_first + unit - centre) + np.linspace(0, 1, MODEL_POINTS + 1)
        r, slope = model(phi)
        most = envelope(phi[:-1], phi[1:], r[:-1], r[1:], slope[:-1], slope[1:], level.k_tau)
        found = float(most.max()) + level.round
        self.local[unit] = found
        if level.full:
            i = int(np.argmax(np.abs(r)))
            level.search.offer(self, centre + phi[i], float(r[i]))
        return found
