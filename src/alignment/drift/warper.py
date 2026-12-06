"""Playing audio at a slightly different speed, exactly: the warp drift alignment scores."""

import bisect
import math
from collections.abc import Callable

import numpy as np

from alignment.drift.geometry import MAX_DRIFT
from dsp.audio import Cancelled
from dsp.parallel import parallel, ranges
from dsp.resampler import NEAR, fast_length

WARP_TERMS = 9       # far terms of a warp; with |φ| ≤ ½ the series' ratio is at most 1/64, so 64**−9 ≈ 6e-17
WARP_BLOCK = 2048    # output frames per block of a warp's direct sum: its arrays stay in the cache, with few calls
WARP_STRETCH = 8 * WARP_BLOCK  # output frames whose far terms and finishing are worked out together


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


class Warper:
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
        size = fast_length(frames + length - 1)
        j = np.arange(j_first, j_first + length, dtype=np.float64)
        inverse = np.zeros(length)
        keep = np.abs(j) >= NEAR
        inverse[keep] = 1 / j[keep]
        del j, keep
        power = inverse.copy()
        *spectra, transform = parallel(lambda row: np.fft.rfft(row, size), [*self.c, power])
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
            transform = parallel(task, tasks)[-1]

    def warp(self, epsilon: float) -> np.ndarray:
        """w for speed 1 + epsilon: (count, channels). Pieces of the range of m are worked out side by side, each in
        the same blocks of WARP_BLOCK as the whole would be, so every frame is worked out the same way."""
        y = np.empty((self.count, self.x.shape[1]))
        parallel(lambda bounds: self._warp_part(float(epsilon), *bounds, y),
                  ranges(self.count, WARP_BLOCK, WARP_STRETCH // WARP_BLOCK))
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
