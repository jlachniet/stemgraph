"""Clock-drift alignment: the speed and lag that best line a file up with a reference (see find_speed_and_offset)."""

import bisect
import math
import threading
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, wait

import numpy as np
import soxr

from audio import (
    NEAR,
    ROUNDING,
    Cancelled,
    _cos_sin_pi,
    _envelope,
    _far_sums,
    _fast_length,
    _local_maximum,
    _parallel,
    _ranges,
    _sinc_series,
    _SincCurve,
    _slope_norms,
    best_lag,
    find_offset,
    shift,
)

MAX_DRIFT = 1e-3     # the largest speed difference searched: |speed − 1| ≤ 0.1%, 1000 ppm
DRIFT_RATIO = (1000, 1001)  # 1 + MAX_DRIFT = 1001/1000, so that cutoffs like π/(1 + MAX_DRIFT) are worked out exactly
WARP_TERMS = 9       # far terms of a warp; with |φ| ≤ ½ the series' ratio is at most 1/64, so 64**−9 ≈ 6e-17
WARP_BLOCK = 2048    # output frames per block of a warp's direct sum: its arrays stay in the cache, with few calls
WARP_STRETCH = 8 * WARP_BLOCK  # output frames whose far terms and finishing are worked out together
DRIFT_PAD = 256      # frames past the file that a warp's range always covers, at any speed in range
DRIFT_LEVELS = (256, 64, 16, 4)  # decimation factors of the coarse searches, coarsest first
DRIFT_MARGIN = 65536  # frames kept past the file in a coarse signal (its low-pass tails further out are bounded)
DRIFT_SHORTEST = 4096  # a coarse search needs both files to be at least this many of its frames long
BAND_GRID = 1 << 16  # energies above a cutoff are worked out for cutoffs π·j/BAND_GRID
BANDS = 32           # bands whose energies bound the energy of a high derivative
DRIFT_LOCAL = 32     # lag cells bounded one by one with local models; more get grid passes over every lag
GRID_MAX = 4         # the finest grid pass puts points 2**−4 of a sample apart
MODEL_REACH = 16     # a local model covers up to this many lags either side of its centre
MODEL_POINTS = 32    # points per lag cell where a local model is sampled to bound the cell
DRIFT_FINAL = 0.5    # the full-rate search's narrowest range of speeds, in frames of drift at the warp's edges
DRIFT_MERGE = 6.0    # ranges left that fit in this many frames of drift share one final model, gaps and all
DRIFT_NODES = 40     # the most nodes a final model may take
FINAL_ROUNDS = 120   # the most halvings in the final search
POLISH_STEPS = 12    # Newton steps that polish the final maximum
ESTIMATE_CHUNKS = 9  # chunks of x whose lags give a first estimate of the speed
ESTIMATE_CHUNK = 1 << 15  # frames in each, at most
ESTIMATE_REACH = 64  # frames past the drift a chunk's lag is searched for, either side of the middle chunk's
ESTIMATE_STEP = 2.0  # frames of drift at the warp's edges between the speeds of the estimate's first parabola
ESTIMATE_ROUNDS = 2  # parabolas, each over speeds a quarter as far apart
CACHE_FULL = 3       # full-rate slices kept while searching
CACHE_COARSE = 8     # coarse slices kept while searching
SOXR_RATE = 48000.0  # the nominal output rate of soxr's changes of speed: only the ratio of its rates matters
SOXR_PAD = 64        # frames of silence past the file that soxr reads, so that its output covers the file's end

RHO = MAX_DRIFT

_helper_pool: ThreadPoolExecutor | None = None
_helper_lock = threading.Lock()


def _helper() -> ThreadPoolExecutor:
    """One thread, apart from audio's workers, for work that goes on while this thread does something else. It can
    use the workers itself."""
    global _helper_pool
    with _helper_lock:
        if _helper_pool is None:
            _helper_pool = ThreadPoolExecutor(1, thread_name_prefix="stemgraph-helper")
    return _helper_pool


# --- Warping ---


def warp(x: np.ndarray, speed: float, lag: float, cancelled: Callable[[], bool] | None = None) -> np.ndarray:
    """`x` played at `speed` times its speed about its pivot, then moved `lag` frames later: the output that
    find_speed_and_offset scores. Frame n holds the warp w (see _Warper, over drift_geometry's range) shifted as by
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
    """warp(x, speed, lag), with the change of speed done by soxr at `quality` (see audio.SOXR_QUALITIES): the same
    frames land in the same places, and the output is as long, but it takes a fraction of the time and isn't exact
    (see audio.resample_soxr for how far it differs).

    soxr plays x at `speed` from frame 0, z[j] = x(speed·j), and warp's output is y[n] = x(p + speed·(n − lag − p))
    = z(n − lag − p + p/speed), which `shift` gives exactly. Raises Cancelled if `cancelled` returns True while it
    runs.
    """
    if speed == 1:
        return shift(x, lag, cancelled)
    pivot, _, _ = drift_geometry(len(x))
    z = speed_soxr(x, speed, quality, cancelled)
    last = pivot + (len(x) - 1 - pivot) / speed  # where x's last frame lands, before the lag
    length = max(0, math.ceil(last + lag + 1))
    y = shift(z, lag + (pivot - pivot / speed), cancelled)
    if len(y) >= length:
        return y[:length]
    return np.concatenate((y, np.zeros((length - len(y), x.shape[1]))))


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
        w = _Warper(x, pivot, first, count, width, cancelled).warp(drift)
    last = pivot + (len(x) - 1 - pivot) / speed  # where x's last frame lands in w, before the lag
    length = max(0, math.ceil(last + lag + 1))
    return shift(w, lag + first, cancelled)[:length]


def warped_length(frames: int, latest_start: float, drift: float) -> int:
    """The longest `warp`'s output can be for x of `frames` frames whose first frame lands no later than
    `latest_start`, played at a speed within `drift` of 1: x's last frame then lands at most (frames − 1)/(1 − drift)
    frames after its first, and the output runs to there. Two frames more cover rounding."""
    return max(frames, math.ceil(latest_start + (frames - 1) / (1 - drift)) + 2)


def longest_aligned(frames: int, reference_frames: int) -> int:
    """The longest `warp`'s output can be at a speed and lag find_speed_and_offset finds for x of `frames` frames
    against a reference of `reference_frames`.

    The search only takes lags at which the warp's range, which starts −first ≤ (DRIFT_PAD + MAX_DRIFT·pivot)/
    (1 − MAX_DRIFT) + 1 frames before x's (see drift_geometry), overlaps the reference: lag ≤ reference_frames − 1 −
    first. Playing x about its pivot moves its first frame at most MAX_DRIFT·pivot later. With pivot ≤ frames, x's
    first frame lands no later than reference_frames + (DRIFT_PAD + 2·MAX_DRIFT·frames)/(1 − MAX_DRIFT)."""
    start = reference_frames + (DRIFT_PAD + 2 * MAX_DRIFT * frames) / (1 - MAX_DRIFT)
    return warped_length(frames, start, MAX_DRIFT)


def drift_geometry(frames: int) -> tuple[int, int, int]:
    """(pivot, first, count) of the warps of a file of `frames` frames (see _Warper): m runs from first to
    first + count − 1, so that t_m covers −DRIFT_PAD … frames − 1 + DRIFT_PAD at every speed within MAX_DRIFT of 1,
    and the pivot is the frame nearest the middle that's a multiple of the decimation factor of every coarse search
    a file this long can take (at most frames/(2·DRIFT_SHORTEST) from the middle)."""
    block = max([factor for factor in DRIFT_LEVELS if frames >= DRIFT_SHORTEST * factor], default=1)
    pivot = block * round((frames - 1) / (2 * block))
    first = math.floor(-(DRIFT_PAD + MAX_DRIFT * pivot) / (1 - MAX_DRIFT))  # t_first ≤ −DRIFT_PAD when slowest
    last = math.ceil((frames - 1 + DRIFT_PAD - MAX_DRIFT * pivot) / (1 - MAX_DRIFT))  # t_last ≥ frames − 1 + DRIFT_PAD
    return pivot, first, last - first + 1


def _two_product(a: float, b: np.ndarray, p: np.ndarray, error: np.ndarray, work: np.ndarray) -> None:
    """a·b as an unevaluated sum p + error, exactly (Dekker's product), into p and error. `work` is scratch space for
    three arrays like b."""
    np.multiply(b, a, out=p)
    split = 134217729.0  # 2**27 + 1
    ca = split * a
    a_high = ca - (ca - a)
    a_low = a - a_high
    b_high, b_low, product = work
    np.multiply(b, split, out=b_high)  # cb
    np.subtract(b_high, b, out=b_low)
    np.subtract(b_high, b_low, out=b_high)  # cb − (cb − b)
    np.subtract(b, b_high, out=b_low)
    # ((a_high·b_high − p) + a_high·b_low + a_low·b_high) + a_low·b_low, added in that order
    np.multiply(b_high, a_high, out=error)
    error -= p
    np.multiply(b_low, a_high, out=product)
    error += product
    b_high *= a_low
    error += b_high
    b_low *= a_low
    error += b_low


class _Warper:
    """x played at speed 1 + ε about a whole pivot p, for any |ε| ≤ `drift`:

        w[m] = x_bl(t_m),    t_m = m + ε·(m − p),    x_bl(t) = Σ_k x[k]·sinc(t − k)

    the Whittaker–Shannon sum over every sample, with no window and silence outside the file, for m in a fixed
    range first … first + count − 1, the same for every ε. There's no low-pass: faster than 1, at most the top |ε| of
    the band aliases (above 22.03 kHz at 0.1%). This keeps the kernel the same for every ε, which is what makes a
    warp cheap once the far sums below are worked out, and makes w smooth in ε.

    With t − k = j + φ, j whole and |φ| ≤ ½, sinc(t − k) = (−1)^j·sin(πφ)/(π(j + φ)). Terms with |j| < NEAR are summed
    directly; for the rest 1/(j + φ) = Σ_r (−φ)^r / j^(r+1), and F_r[q] = Σ_k x[k]·(−1)^k / (q − k)^(r+1) over
    |q − k| ≥ NEAR are exact linear convolutions done once by FFT, for every q a warp can need. The result matches
    the direct sum to float64 rounding. ε(m − p) is formed exactly as a sum of two floats, so φ keeps full precision.
    """

    def __init__(self, x: np.ndarray, pivot: int, first: int, count: int, drift: float = MAX_DRIFT,
                 cancelled: Callable[[], bool] | None = None):
        frames, channels = x.shape
        self.x, self.pivot, self.first, self.count, self.cancelled = x, pivot, first, count, cancelled
        self.drift = drift
        # |ε(m − p)| ≤ drift·max|m − p|: q = m + round(ε(m − p)) stays within `reach` of the range of m.
        reach = math.ceil(drift * max(abs(pivot - first), abs(first + count - 1 - pivot))) + 1
        self.q_first = self.first - reach
        span = self.count + 2 * reach  # q_first … q_first + span − 1
        signs = np.where(np.arange(frames) % 2, -1.0, 1.0)
        self.c = np.ascontiguousarray(x.T * signs)  # x[k]·(−1)^k, one row per channel
        # Near: k = q − j for |j| < NEAR. Padding the rows so that every such k is in range, window q − q_first holds
        # k = q + NEAR − 1 down to q − NEAR + 1, i.e. j ascending. The padded rows are stored reversed, so that each
        # window runs forwards in memory and a run of them is a view that einsum reads as it would a copy.
        offset = self.q_first - NEAR + 1
        reversed_rows = np.zeros((channels, span + 2 * NEAR - 2))
        reversed_rows[:, ::-1][:, -offset:frames - offset] = self.c
        self.windows = np.lib.stride_tricks.sliding_window_view(reversed_rows, 2 * NEAR - 1, axis=1)[:, ::-1]
        # j for every row of a block, shared by every piece: φ is spread across a row and j added as one contiguous
        # sum, which is much quicker than broadcasting both into short rows.
        self.js = np.tile(np.arange(-NEAR + 1, NEAR, dtype=np.float64), (WARP_BLOCK, 1))
        self.far = np.zeros((channels, WARP_TERMS, span))
        # F_r[q] for q = q_first + i is entry frames − 1 + i of c ∗ kernel, kernel[n] = 1/j^(r+1) at j = j_first + n.
        # Each channel is its own convolution, so they run side by side, along with the next power's transform.
        j_first = self.q_first - (frames - 1)
        length = span + frames - 1
        size = _fast_length(frames + length - 1)
        j = np.arange(j_first, j_first + length, dtype=np.float64)
        inverse = np.zeros(length)
        keep = np.abs(j) >= NEAR
        inverse[keep] = 1 / j[keep]
        del j, keep
        power = inverse.copy()
        *spectra, transform = _parallel(lambda row: np.fft.rfft(row, size), [*self.c, power])
        # Each channel keeps its buffers from one power to the next, which saves the system handing out fresh memory.
        products = np.empty((channels, size // 2 + 1), dtype=np.complex128)
        convolved = np.empty((channels, size))

        def task(item: tuple) -> np.ndarray | None:
            kind, value = item
            if kind == "power":
                return np.fft.rfft(value, size)
            channel, r, transform = value
            np.multiply(spectra[channel], transform, out=products[channel])
            np.fft.irfft(products[channel], size, out=convolved[channel])
            self.far[channel, r] = convolved[channel, frames - 1:frames - 1 + span]
            return None

        for r in range(WARP_TERMS):
            if cancelled and cancelled():
                raise Cancelled
            tasks = [("row", (channel, r, transform)) for channel in range(channels)]
            if r + 1 < WARP_TERMS:
                power *= inverse
                tasks.append(("power", power))
            transform = _parallel(task, tasks)[-1]

    def warp(self, epsilon: float) -> np.ndarray:
        """w for speed 1 + epsilon: (count, channels). Pieces of the range of m are worked out side by side, each in
        the same blocks of WARP_BLOCK as the whole would be, so every frame is worked out the same way."""
        y = np.empty((self.count, self.x.shape[1]))
        _parallel(lambda bounds: self._warp_part(float(epsilon), *bounds, y),
                  _ranges(self.count, WARP_BLOCK, WARP_STRETCH // WARP_BLOCK))
        return y

    def _warp_part(self, epsilon: float, start: int, stop: int, y: np.ndarray) -> None:
        """Rows start … stop − 1 of the warp for speed 1 + epsilon (start a multiple of WARP_BLOCK), into y, in
        stretches of WARP_STRETCH frames whose working arrays stay in the cache. They're made once and reused, and
        the loops make few numpy calls: allocating, and each call, takes locks that the other threads wait on."""
        channels = self.x.shape[1]
        js, windows, einsum = self.js, self.windows, np.einsum
        inverse = np.empty((WARP_BLOCK, 2 * NEAR - 1))  # j + φ, then 1/(j + φ) in place
        size = min(WARP_STRETCH, stop - start)
        offset, s, error, whole, phi = np.empty((5, size))
        work = np.empty((3, size))
        index, q = np.empty((2, size), dtype=np.int64)
        on_sample, odd = np.empty((2, size), dtype=bool)
        total, horner = np.empty((2, channels, size))
        gathered = None  # far terms where q isn't one run
        for stretch in range(start, stop, WARP_STRETCH):
            if self.cancelled and self.cancelled():
                raise Cancelled
            end = min(stretch + WARP_STRETCH, stop)
            length = end - stretch
            if length < size:  # the piece's last stretch
                offset, s, error, whole, phi, index, q, on_sample, odd = (
                    array[:length] for array in (offset, s, error, whole, phi, index, q, on_sample, odd))
                work, total, horner = work[:, :length], total[:, :length], horner[:, :length]
            # m − p, exactly: whole numbers well within float64's
            offset[:] = np.arange(self.first + stretch - self.pivot, self.first + end - self.pivot, dtype=np.float64)
            _two_product(epsilon, offset, s, error, work)  # ε(m − p) = s + error
            np.round(s, out=whole)
            np.subtract(s, whole, out=phi)  # exact
            phi += error
            offset += whole  # q − p, exactly
            np.copyto(index, offset, casting="unsafe")
            index += self.pivot - self.q_first  # q − q_first
            # round(ε(m − p)) is monotonic in m, so q's steps are all at least 1 or all at most 1. Where they're
            # all 1, a run of windows and far terms is a slice rather than a gather; blocks are split into such
            # runs, each worked out by the same einsum as the whole block would be.
            np.equal(phi, 0, out=on_sample)
            any_on_sample = bool(on_sample.any())
            steps = work[0, :length - 1].view(np.int64)
            np.subtract(index[1:], index[:-1], out=steps)
            breaks = np.flatnonzero(steps != 1) + 1  # where a new run of q starts
            whole_runs = len(breaks) == 0
            if whole_runs:
                lows = index[::WARP_BLOCK].tolist()
            else:
                cuts = np.union1d(np.arange(0, length, WARP_BLOCK), breaks)
                cut_list, low_list = cuts.tolist(), index[cuts].tolist()
            for block_start in range(0, length, WARP_BLOCK):
                block_stop = min(block_start + WARP_BLOCK, length)
                n = block_stop - block_start
                part = inverse[:n]
                np.copyto(part, phi[block_start:block_stop, None])
                np.add(part, js[:n], out=part)
                # t = k exactly: that term is added at the end. With |j| ≥ 1 elsewhere and |φ| < 1, j + φ is 0 only
                # at j = 0 with φ = 0.
                if any_on_sample and on_sample[block_start:block_stop].any():
                    part[on_sample[block_start:block_stop], NEAR - 1] = np.inf
                np.divide(1, part, out=part)
                if whole_runs:
                    low = lows[block_start // WARP_BLOCK]
                    einsum("cbj,bj->cb", windows[:, low:low + n], part, out=total[:, block_start:block_stop])
                    continue
                first = bisect.bisect_left(cut_list, block_start)
                last = bisect.bisect_left(cut_list, block_stop)
                for i in range(first, last):
                    run_start = cut_list[i]
                    run_stop = cut_list[i + 1] if i + 1 < last else block_stop
                    low = low_list[i]
                    einsum("cbj,bj->cb", windows[:, low:low + run_stop - run_start],
                           part[run_start - block_start:run_stop - block_start], out=total[:, run_start:run_stop])
            if whole_runs:
                low = int(index[0])
                far = self.far[:, :, low:low + length]
            else:
                if gathered is None:
                    gathered = np.empty((channels, WARP_TERMS, size))
                far = gathered[:, :, :length]
                for channel in range(channels):
                    for r in range(WARP_TERMS):
                        np.take(self.far[channel, r], index, out=far[channel, r])
            minus_phi = whole  # reused
            np.negative(phi, out=minus_phi)
            horner.fill(0.0)
            for r in reversed(range(WARP_TERMS)):
                horner *= minus_phi
                horner += far[:, r]
            total += horner
            np.add(index, self.q_first, out=q)
            # (−1)^q·sin(πφ)/π; negating is multiplying by −1, exactly
            scale = offset  # reused
            np.multiply(phi, np.pi, out=scale)
            np.sin(scale, out=scale)
            np.copyto(odd, q % 2, casting="unsafe")
            np.negative(scale, out=scale, where=odd)
            scale /= np.pi
            total *= scale
            part = total.T
            if any_on_sample:
                exact = on_sample & (q >= 0) & (q < len(self.x))
                part[exact] += self.x[q[exact]]
            y[stretch:end] = part




# --- The search ---


def find_speed_and_offset(x: np.ndarray, reference: np.ndarray, phat: bool,
                          cancelled: Callable[[], bool] | None = None) -> tuple[float, float, int]:
    """(speed, lag, sign): the speed σ within MAX_DRIFT of 1 at which to play `x`, about its pivot (see
    drift_geometry), and the lag by which to move it then, to line it up with `reference`; `warp` applies them. The
    sign is that of the correlation there, as in audio.find_offset: −1 means `x` is inverted relative to the
    reference, and 0 means they have nothing in common (the speed is then 1 and the lag 0).

    The objective extends find_offset's to speed. With w_ε the warp of x at speed 1 + ε (see _Warper) and
    C(ε, λ) = Σ_c Σ_n b_c[n]·y_c[n] for y = w_ε moved λ frames later by an ideal band-limited delay (b = reference),
    the search maximises J(ε, λ) = |C(ε, λ)|/‖w_ε‖ over |ε| ≤ MAX_DRIFT and every lag with any overlap. A delay keeps
    a signal's energy, so min over g of ‖b − g·y‖² = ‖b‖² − J²: this is the least-squares fit of the reference among
    exactly the outputs `warp` can write. (After Jin, Wong & Luo's wideband ambiguity function, which scores a
    stretch and a delay together by the correlation of the stretched signal with the other.)

    The result is the global maximum up to rounding: no (ε, λ) in the range has J more than a small multiple of
    the rounding error above it. A slice is the warp at one speed with its correlation r_ε at every whole lag, by
    FFT; between whole lags C is the Whittaker–Shannon interpolation of r_ε, as in find_offset. The search is
    Breiman & Cutler's branch and bound over cells of speeds × lags, with rigorous bounds from Cauchy–Schwarz and
    Parseval (see _Search): a cell is dropped once it can't hold a J above the best found. Full-rate slices are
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
    search = _Search(x, reference, cancelled)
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


class _Spectrum:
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

        _parallel(task, range(channels))

    def above(self, omega: float) -> np.ndarray:
        """Upper bounds, per channel, of the energy above `omega` (0 ≤ omega ≤ π)."""
        j = math.floor(omega / math.pi * BAND_GRID) - 1  # rounded down, which only adds energy
        ceiling = self.energy + self.margin
        if j <= 0:
            return ceiling
        _, sin = _cos_sin_pi(j * np.arange(2 * BAND_GRID, dtype=np.int64), BAND_GRID)
        value = self.r0 * (1 - j / BAND_GRID) - (2 / np.pi) * (self.groups @ sin) + self.margin
        return np.clip(value, 0.0, ceiling)


def _abel(v: np.ndarray, numerator: int, denominator: int) -> tuple[np.ndarray, np.ndarray]:
    """Per channel, the largest |partial sum| of v[k]·e^(−iπ·numerator·k/denominator) from the start, and from the
    end, rounded up.

    By Abel's summation these bound a band-limited signal outside its file: with Ω = π·numerator/denominator, the
    low-pass at Ω, Σ_k v[k]·sin(Ω(t − k))/(π(t − k)), is at most A/(π·d) at a distance d before the first frame (A the
    largest partial sum from the start) or after the last (from the end), as 1/(t − k) is monotonic in k. Ω = π
    gives the plain sinc sum, whose phases are (−1)^k."""
    frames, channels = v.shape
    cos, sin = _cos_sin_pi(numerator * np.arange(frames, dtype=np.int64), denominator)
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

    _parallel(task, range(channels))
    return first, last


def _tail(first: np.ndarray, last: np.ndarray, distance: float, spacing: float) -> np.ndarray:
    """Upper bounds of Σ |x(t)|² over points t spaced at least `spacing` apart and at least `distance` outside the
    file, for a band-limited x with Abel amplitudes `first` and `last` (see _abel): Σ_i (A/(π(d + i·s)))², which is
    at most A²/π²·(1/d² + 1/(s·d))."""
    return (first ** 2 + last ** 2) / np.pi ** 2 * (1 / distance ** 2 + 1 / (spacing * distance))


def _lag_model(values: np.ndarray, first: int, centre: int, reach: float, cancelled):
    """r(centre + φ) and r′ for |φ| ≤ reach, where r is the Whittaker–Shannon interpolation of `values` (r at the
    whole lags first, first + 1, …), as _SincCurve.model, but reaching further: lags within `near` of the centre are
    summed directly, and for the rest 1/(j + φ) = Σ_s (−φ)^s / j^(s+1) with |φ/j| at most 1/4, cut off below 1e-18."""
    count = len(values)
    offset = centre - first
    near_count = math.ceil(reach) + max(NEAR, 3 * math.ceil(reach))
    ratio = reach / (near_count + 1)
    terms = max(2, math.ceil(math.log(1e18) / math.log(1 / ratio)) + 1) if reach > 0 else 1
    near = np.arange(-near_count, near_count + 1)  # j = centre − D
    index = offset - near
    near_values = np.where((index >= 0) & (index < count), values[np.clip(index, 0, count - 1)], 0.0)
    far = _far_sums(values, offset, near_count + 1, terms, cancelled)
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
            kernel[rows, columns], slope[rows, columns] = _sinc_series(psi[rows])
        r, dr = kernel @ near_values, slope @ near_values
        minus = -phi[:, None]
        poly = (minus ** powers) @ far
        dpoly = -((powers[1:] * minus ** (powers[1:] - 1)) @ far[1:]) if terms > 1 else np.zeros_like(phi)
        turn = np.where(whole % 2, -1.0, 1.0)
        return r + turn * sin / np.pi * poly, dr + turn * (cos * poly + sin / np.pi * dpoly)

    return evaluate


class _Level:
    """The search at one rate: `a` warped about `pivot` over m in first … first + count − 1 (see _Warper), against
    the signal whose rffts of length `size` are `b_spectra`. Array lag s (w[i] meeting b[i + s]) is the lag
    τ = scale·(s + offset) at the full rate. k_sigma ≥ |∂²C/∂ε²| and k_tau ≥ |∂²C/∂s²| everywhere, and `error`
    bounds what this level's C, times `scale`, can miss of the full rate's (0 at the full rate). A unit is a lag
    cell s … s + 1."""

    def __init__(self, search, a, b_spectra, reference_frames, size, pivot, first, count, scale, offset,
                 k_sigma, k_tau, error, capacity):
        self.search, self.cancelled = search, search.cancelled
        self.warper = _Warper(a, pivot, first, count, MAX_DRIFT, search.cancelled)
        self.b_spectra, self.reference_frames, self.size, self.count = b_spectra, reference_frames, size, count
        self.edge = max(pivot - first, first + count - 1 - pivot)  # the largest |m − p|
        self.scale, self.offset = scale, offset
        self.k_sigma, self.k_tau, self.error = k_sigma, k_tau, error
        self.full = scale == 1
        self.lag_first = -(count - 1)
        self.lags = count + reference_frames - 1
        self.units = self.lags - 1
        b_energy = float(np.sum(np.abs(b_spectra) ** 2 * _rfft_weights(size)[None, :])) / size
        self.energies = 2 / (1 - RHO) * float(np.sum(a * a)) * b_energy  # ‖w‖² ≤ 2‖a‖²/(1 − ρ)
        self.round = ROUNDING * math.log2(size) * math.sqrt(self.energies)  # what a value's rounding can reach
        self.round_energy = ROUNDING * math.log2(size) * 2 / (1 - RHO) * float(np.sum(a * a))
        self.capacity, self.cache = capacity, OrderedDict()
        self.kernels = {}  # grid kernels, shared by the slices' curves (see audio._sinc_kernel)

    def slice(self, epsilon: float, made: "_Slice | None" = None) -> "_Slice":
        """The slice at `epsilon`, from the cache, or else `made` (that slice, worked out ahead) or a new one."""
        found = self.cache.get(epsilon)
        if found is not None:
            self.cache.move_to_end(epsilon)
            return found
        found = made if made is not None else _Slice(self, epsilon)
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
        pending = {}  # index: Future of its _Slice
        queue = iter(ahead)

        def start_next() -> None:
            i = next(queue, None)
            if i is not None:
                w = self.warper.warp(epsilons[i])
                pending[i] = _helper().submit(_Slice, self, epsilons[i], w)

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

    def units_from(self, level: "_Level", units: np.ndarray) -> np.ndarray:
        """This level's units covering the lags of the cells `units` of a coarser `level`."""
        ratio = level.scale // self.scale
        start = level.scale * (level.lag_first + units + level.offset) // self.scale - self.offset - self.lag_first
        found = (start[:, None] + np.arange(ratio)).ravel()
        return np.unique(found[(found >= 0) & (found < self.units)])


def _rfft_weights(size: int) -> np.ndarray:
    """How many times each bin of an rfft of length `size` counts in Parseval's sum."""
    weights = np.full(size // 2 + 1, 2.0)
    weights[0] = 1
    if size % 2 == 0:
        weights[-1] = 1
    return weights


class _Slice:
    """A level's warp at speed 1 + `epsilon`: its energy and its correlation at every whole lag, with bounds on
    |C| over lag cells (from grid passes over every cell, or local models for a few)."""

    def __init__(self, level: _Level, epsilon: float, w: np.ndarray | None = None):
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

        *products, self.norm2 = _parallel(task, [(w, channel) for channel in range(channels + 1)])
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
            self.curve = _SincCurve(self.values, level.lag_first, level.k_tau, level.energies, level.cancelled,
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
        return _lag_model(self.values, self.level.lag_first, centre, reach, self.level.cancelled)

    def _models(self, units: list):
        """Local models covering every cell of `units`, in clusters at most 2·MODEL_REACH cells wide."""
        need = sorted(u for u in units if u not in self.local and not any(lo <= u < hi for lo, hi, _, _ in self.models))
        lag_first = self.level.lag_first
        for lo, last in _clusters(need):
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
        most = _envelope(phi[:-1], phi[1:], r[:-1], r[1:], slope[:-1], slope[1:], level.k_tau)
        found = float(most.max()) + level.round
        self.local[unit] = found
        if level.full:
            i = int(np.argmax(np.abs(r)))
            level.search.offer(self, centre + phi[i], float(r[i]))
        return found


def _clusters(units: list) -> list:
    """Sorted units grouped into (first, last) runs at most 2·MODEL_REACH units wide."""
    groups = []
    for unit in units:
        if groups and unit - groups[-1][0] < 2 * MODEL_REACH:
            groups[-1][1] = unit
        else:
            groups.append([unit, unit])
    return [tuple(g) for g in groups]


class _Search:
    """The branch and bound of find_speed_and_offset.

    Bounds, for x (Nx frames) warped about p over m in a range wider than the file (see drift_geometry), with
    M = max|m − p|, per channel and summed (C adds the channels' correlations, and each is bounded on its own):

    - Speed: ∂²w/∂ε² [m] = (m − p)²·x″(t_m), so |∂²C/∂ε²| ≤ ‖b‖·M²·(Σ_m x″(t_m)²)^½. Points spaced σ apart sample
      x″ with no aliasing for σ ≤ 1, giving ‖x″‖²/σ by Parseval; for σ > 1 the band above π(2/σ − 1) overlaps its
      alias, at most doubling it, and there ω⁴ ≤ π⁴.
    - Lag: |∂²C/∂λ²| ≤ ‖b′‖·‖w′‖, with ‖w′‖ ≤ √σ·‖x′‖ + π·(E_{>π/σ}/σ)^½ (the alias) + π·√T, where T bounds the
      part of x's warp outside the range of m, by _abel, as that range reaches DRIFT_PAD past the file.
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
        self.size = size = block * _fast_length(-(-need // block))
        self.x_spectra = np.empty((x.shape[1], size // 2 + 1), dtype=np.complex128)
        self.b_spectra = np.empty((b.shape[1], size // 2 + 1), dtype=np.complex128)

        def transform(item: tuple) -> None:  # each row is its own transform, so they run side by side
            out, row, signal = item
            np.fft.rfft(signal[:, row], size, out=out[row])

        _parallel(transform, [(out, row, signal) for out, signal in ((self.x_spectra, x), (self.b_spectra, b))
                              for row in range(signal.shape[1])])
        self.xs = _Spectrum(x, self.x_spectra, size, cancelled)
        self.bs = _Spectrum(b, self.b_spectra, size, cancelled)
        self.x_norm, self.b_norm = np.sqrt(self.xs.energy), np.sqrt(self.bs.energy)
        self.tail = _tail(*_abel(x, 1, 1), DRIFT_PAD, 1 - RHO)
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
        self.full = _Level(self, x, self.b_spectra, reference_frames, size, self.pivot, self.first, count, 1,
                           -self.first, k_sigma, k_tau, 0.0, CACHE_FULL)

    def offer(self, found: _Slice, lag: float, value: float):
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

    def _search_level(self, level: _Level, regions: list) -> list:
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

    def _improve(self, level: _Level):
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
        phi, value = _local_maximum(found.model(centre, 1.0), low, high, self.full.k_tau,
                                    self.best * math.sqrt(found.norm2), self.full.round)
        self.offer(found, centre + phi, value)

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
          (with A from _abel and P > 2(frames + DRIFT_MARGIN), the copies' kernel π/(P·sin(πa/P)) − 1/a is monotonic),
          and are cut off DRIFT_MARGIN past the files, beyond which their tails are bounded by _tail.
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
            first, last = _abel(v, numerator, size)
            point = 3 * (np.pi - 2) * first / (np.pi * size)
            return np.sqrt(length) * point + np.sqrt(_tail(first, last, distance, factor)), first, last

        x_missing, x_first, x_last = missing(x, 2 * k_x + 1, x_length)
        b_missing, _, _ = missing(b, 2 * k_b + 1, b_length)
        outside = _tail(x_first, x_last, distance, factor * (1 - RHO))  # x_K's warp beyond its range
        b_k_norm = np.sqrt(np.einsum("nc,nc->c", b_k, b_k))
        error = error + factor * (b_missing * self.x_norm / math.sqrt(factor * (1 - RHO))
                                  + b_k_norm * (x_missing * math.sqrt(2 / (1 - RHO)) + np.sqrt(outside)))
        pivot = self.pivot // factor + margin
        first = math.floor(-RHO * pivot / (1 - RHO)) - 1
        last = math.ceil((x_length - 1 - RHO * pivot) / (1 - RHO)) + 1
        count = last - first + 1
        level_size = _fast_length(count + b_length - 1)
        spectrum = _Spectrum(x_k, None, _fast_length(2 * x_length - 1), cancelled)
        edge = max(pivot - first, last - pivot)
        top = spectrum.above(np.pi * (2 * a - d) / d)
        k_sigma = float(np.sum(b_k_norm * edge ** 2 * np.sqrt((spectrum.curve ** 2 + np.pi ** 4 * top) / (1 - RHO))))
        slope = (math.sqrt(1 + RHO) * (spectrum.slope + np.pi * x_missing)
                 + np.pi * (x_missing * math.sqrt(2 / (1 - RHO)) + np.sqrt(outside)))
        k_tau = float(_slope_norms(b_k, cancelled) @ slope)
        w_norm = np.sqrt(spectrum.energy * 2 / (1 - RHO))  # ‖w_K‖ at most
        rounding = 8 * ROUNDING * math.log2(level_size) * float(np.sum(b_k_norm * w_norm))
        total = float(np.sum(error)) + factor * rounding
        if total >= 0.9 * float(np.sum(self.b_norm)) * self.norm_low(-RHO, RHO):
            return None
        return _Level(self, x_k, np.fft.rfft(b_k.T, level_size), b_length, level_size, pivot, first, count, factor,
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

    # --- The final search ---

    def _derivative_norms(self) -> np.ndarray:
        """Upper bounds of ‖x^(q)‖ per channel for q = 0 … DRIFT_NODES: Σ over bands of the band's energy times its
        top frequency^2q, summed by parts as Σ_i E_{>ω_i}·(ω_{i+1}^2q − ω_i^2q) with ω_i = πi/BANDS."""
        if self._derivatives is None:
            above = np.array([self.xs.above(np.pi * i / BANDS) for i in range(BANDS)])  # (BANDS, channels)
            omega = np.pi * np.arange(BANDS + 1) / BANDS
            q = np.arange(DRIFT_NODES + 1)[:, None]
            steps = omega[None, 1:] ** (2 * q) - omega[None, :-1] ** (2 * q)  # (q, BANDS); 0**0 = 1 makes q = 0 right
            self._derivatives = np.sqrt(steps @ above)
        return self._derivatives

    def _nodes(self, h: float, norm: float):
        """(nodes, error bound of C, error bound of ‖w‖²) for Chebyshev models in ε over a width h, or None if
        even DRIFT_NODES aren't enough. Interpolating at Q Chebyshev nodes misses f by at most
        2·(h/4)^Q·max|f^(Q)|/Q!. ∂^Q w/∂ε^Q [m] = (m − p)^Q·x^(Q)(t_m), whose norm is at most M^Q·(2/σ)^½·‖x^(Q)‖, and
        ‖w‖² has the Q-th derivative Σ_j (Q choose j)·⟨∂^j w, ∂^(Q−j) w⟩."""
        derivatives = self._derivative_norms()
        edge = self.full.edge
        for nodes in range(4, DRIFT_NODES + 1):
            factor = 2 * (edge * h / 4) ** nodes / math.factorial(nodes)
            c_error = factor * math.sqrt(2 / (1 - RHO)) * float(self.b_norm @ derivatives[nodes])
            pairs = sum(math.comb(nodes, j) * float(derivatives[j] @ derivatives[nodes - j]) for j in range(nodes + 1))
            n_error = factor * 2 / (1 - RHO) * pairs
            if (c_error <= self.tol * norm / 16 and n_error <= self.tol * norm ** 2 / (16 * max(self.best, 1e-300))
                    or nodes == DRIFT_NODES and edge * h < 1e-6):
                # The nodes' own rounding, through the interpolation's Lebesgue constant (below 4 for 40 nodes):
                return nodes, c_error + 4 * self.full.round, n_error + 4 * self.full.round_energy
        return None

    def _final(self, regions: list):
        """Chebyshev models over what's left, in groups at most DRIFT_MERGE frames of drift wide (wider than the
        nodes allow, a group is halved)."""
        regions.sort(key=lambda region: region[0])
        groups = []
        for low, high, units in regions:
            if groups and (high - groups[-1][0]) * self.full.edge <= DRIFT_MERGE:
                groups[-1] = (groups[-1][0], high, np.union1d(groups[-1][2], units))
            else:
                groups.append((low, high, units))
        for low, high, units in groups:
            self._final_group(low, high, units)

    def _final_group(self, low: float, high: float, units: np.ndarray):
        """Branch and bound over boxes of speeds × lags, on Chebyshev models in ε through exact slices (each with
        local models in the lag), then Newton's method on the model at the best point."""
        level, h = self.full, high - low
        norm = self.norm_low(low, high)
        if norm <= 0:
            return
        found = self._nodes(h, norm)
        if found is None:
            middle = (low + high) / 2
            self._final_group(low, middle, units)
            self._final_group(middle, high, units)
            return
        count, c_error, n_error = found
        theta = np.pi * (2 * np.arange(count) + 1) / (2 * count)
        epsilons = (low + high) / 2 + h / 2 * np.cos(theta)
        transform = 2 / count * np.cos(np.arange(count)[:, None] * theta[None, :])  # node values → coefficients
        transform[0] /= 2
        lag_first = level.lag_first
        clusters = []
        for lo, last in _clusters(units.tolist()):
            low_lag, high_lag = lag_first + lo, lag_first + last + 1
            clusters.append((lo, last, (low_lag + high_lag) // 2))
        models = [[None] * len(clusters) for _ in range(count)]
        norms = np.empty(count)
        for q, node in enumerate(level.slices([float(epsilon) for epsilon in epsilons])):
            norms[q] = node.norm2
            for k, (lo, last, centre) in enumerate(clusters):
                reach = max(centre - (lag_first + lo), lag_first + last + 1 - centre)
                models[q][k] = node.model(centre, reach)
        norm_coefficients = transform @ norms
        k_sigma, k_tau = level.k_sigma, level.k_tau
        # |d²‖w‖²/dε²| = 2|‖∂w/∂ε‖² + ⟨w, ∂²w/∂ε²⟩| ≤ 2·(2/(1 − ρ))·M²·(‖x′‖² + ‖x‖·‖x″‖)
        derivatives = self._derivative_norms()
        pairs = float(derivatives[1] @ derivatives[1] + derivatives[0] @ derivatives[2])
        bend = 4 / (1 - RHO) * level.edge ** 2 * pairs

        def scaled(epsilon):
            return np.clip((2 * np.asarray(epsilon) - (low + high)) / h, -1.0, 1.0)

        def at_nodes(k, phi):
            unique, inverse = np.unique(phi, return_inverse=True)  # boxes share their lags' ends
            values, slopes = np.empty((count, len(unique))), np.empty((count, len(unique)))
            for q in range(count):
                values[q], slopes[q] = models[q][k](unique)
            return (transform @ values)[:, inverse], (transform @ slopes)[:, inverse]

        def offer(k, epsilon, phi, value, energy):
            lower = (abs(value) - c_error) / math.sqrt(energy + n_error)
            if lower > self.best:
                self.best, self.point = lower, (float(epsilon), clusters[k][2] + float(phi) - self.first, float(value))

        for k, (lo, last, centre) in enumerate(clusters):
            p1 = (np.arange(lo, last + 1) + lag_first - centre).astype(np.float64)
            p2 = p1 + 1
            pieces = 4
            e1 = np.repeat(low + h * np.arange(pieces) / pieces, len(p1))
            e2 = np.repeat(low + h * (np.arange(pieces) + 1) / pieces, len(p1))
            e2[-len(p1):] = high
            p1, p2 = np.tile(p1, pieces), np.tile(p2, pieces)
            best_box = None
            for _ in range(FINAL_ROUNDS):
                if not len(e1):
                    break

                if self.cancelled and self.cancelled():
                    raise Cancelled
                t1, t2 = scaled(e1), scaled(e2)
                c1, _ = at_nodes(k, p1)
                c2, _ = at_nodes(k, p2)
                corners = np.array([np.polynomial.chebyshev.chebval(t, c, tensor=False)
                                    for t, c in ((t1, c1), (t2, c1), (t1, c2), (t2, c2))])
                n1 = np.polynomial.chebyshev.chebval(t1, norm_coefficients)
                n2 = np.polynomial.chebyshev.chebval(t2, norm_coefficients)
                energies = np.array([n1, n2, n1, n2])
                lower = (np.abs(corners) - c_error) / np.sqrt(energies + n_error)
                i, j = np.unravel_index(int(np.argmax(lower)), lower.shape)
                if lower[i, j] > self.best:
                    epsilon = (e1, e2, e1, e2)[i][j]
                    phi = (p1, p1, p2, p2)[i][j]
                    offer(k, epsilon, phi, corners[i, j], energies[i, j])
                    best_box = (epsilon, phi)
                least = np.sqrt(np.maximum(np.minimum(n1, n2) - n_error - bend * (e2 - e1) ** 2 / 8, 1e-300))
                terms = k_sigma * (e2 - e1) ** 2 / 8 + k_tau * (p2 - p1) ** 2 / 8
                upper = (np.abs(corners).max(axis=0) + c_error + terms) / least
                # A box is done once it can't beat the best by more than tol, or once its interpolation terms are
                # below tol/4: then it can't beat the best corner by more than 2·c_error + tol/4, within tol too.
                keep = (upper > self.best + self.tol) & (terms > self.tol * least / 4)
                e1, e2, p1, p2 = e1[keep], e2[keep], p1[keep], p2[keep]
                split_speed = k_sigma * (e2 - e1) ** 2 >= k_tau * (p2 - p1) ** 2
                em, pm = (e1 + e2) / 2, (p1 + p2) / 2
                e1, e2, p1, p2 = (np.concatenate((e1, np.where(split_speed, em, e1))),
                                  np.concatenate((np.where(split_speed, em, e2), e2)),
                                  np.concatenate((p1, np.where(split_speed, p1, pm))),
                                  np.concatenate((np.where(split_speed, p2, pm), p2)))
            if best_box is not None:
                self._polish(k, best_box, low, high, scaled, at_nodes, norm_coefficients, h, offer,
                             (min(clusters[k][0], clusters[k][1]) + lag_first - centre,
                              clusters[k][1] + lag_first - centre + 1))

    def _polish(self, k, start, low, high, scaled, at_nodes, norm_coefficients, h, offer, phi_range):
        """Newton's method on the model's J from the best point found, for its exact place."""
        cheb = np.polynomial.chebyshev
        derivative = cheb.chebder(norm_coefficients)

        def gradient(epsilon, phi):
            c, s = at_nodes(k, np.array([phi]))
            t = scaled(epsilon)
            value = float(cheb.chebval(t, c[:, 0]))
            d_epsilon = float(cheb.chebval(t, cheb.chebder(c[:, 0]))) * 2 / h
            d_phi = float(cheb.chebval(t, s[:, 0]))
            energy = float(cheb.chebval(t, norm_coefficients))
            d_energy = float(cheb.chebval(t, derivative)) * 2 / h
            sign = 1.0 if value > 0 else -1.0
            root = math.sqrt(max(energy, 1e-300))
            g = np.array([sign * (d_epsilon / root - value * d_energy / (2 * energy * root)), sign * d_phi / root])
            return g, value, energy

        epsilon, phi = start
        steps = np.array([h * 1e-6, 1e-6])
        for _ in range(POLISH_STEPS):
            g, value, energy = gradient(epsilon, phi)
            ge, _, _ = gradient(epsilon + steps[0], phi)
            gp, _, _ = gradient(epsilon, phi + steps[1])
            hessian = np.column_stack(((ge - g) / steps[0], (gp - g) / steps[1]))
            hessian = (hessian + hessian.T) / 2
            if not (np.linalg.eigvalsh(hessian) < 0).all():
                break
            step = -np.linalg.solve(hessian, g)
            new_epsilon = min(max(epsilon + step[0], low), high)
            new_phi = min(max(phi + step[1], phi_range[0]), phi_range[1])
            if (new_epsilon, new_phi) == (epsilon, phi):
                break
            epsilon, phi = new_epsilon, new_phi
        _, value, energy = gradient(epsilon, phi)
        offer(k, epsilon, phi, value, energy)
