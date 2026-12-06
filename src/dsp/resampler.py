"""Resampling audio: exactly (band-limited interpolation) or with soxr."""

import math
from collections.abc import Callable

import numpy as np
import soxr

from dsp.audio import Cancelled
from dsp.parallel import elementwise, parallel, ranges

# Resampling: input samples within NEAR of an output time are summed directly; the rest through TERMS terms of a
# series whose ratio is below 1/NEAR, so the series is truncated at under NEAR**-TERMS (about 1e-18) relative.
NEAR = 32
TERMS = 12
NEAR_BLOCK = 8192  # output frames per block of the direct sum


def cos_sin_pi(numerator: np.ndarray, denominator: int) -> tuple[np.ndarray, np.ndarray]:
    """cos and sin of π·numerator/denominator for integer numerators, reduced exactly before the float maths.

    Multiples of a quarter turn come out exact (0 and ±1). When there are fewer distinct angles than numerators, each
    is worked out once, the same way, and looked up.
    """
    turns = np.mod(numerator, 2 * denominator)  # angle = π·turns/denominator, in [0, 2π)
    if np.size(turns) > 2 * denominator:
        cos, sin = cos_sin_pi(np.arange(2 * denominator, dtype=np.int64), denominator)
        return cos[turns], sin[turns]
    angle = np.pi * turns / denominator
    cos, sin = elementwise(np.cos, angle), elementwise(np.sin, angle)
    quarter = (2 * turns) % denominator == 0
    index = (2 * turns[quarter]) // denominator  # 0..3
    cos[quarter] = np.array([1.0, 0.0, -1.0, 0.0])[index]
    sin[quarter] = np.array([0.0, 1.0, 0.0, -1.0])[index]
    return cos, sin


def fast_length(n: int) -> int:
    """The smallest number ≥ n with no prime factor above 5, which FFTs handle quickly."""
    best = 1 << max(0, (n - 1).bit_length())
    five = 1
    while five < best:
        three = five
        while three < best:
            length = three
            while length < n:
                length *= 2
            best = min(best, length)
            three *= 3
        five *= 5
    return best


def resampled_length(frames: int, rate_in: int, rate_out: int) -> int:
    """Output frames covering the same duration: every output time n/rate_out before frames/rate_in."""
    return -(-frames * rate_out // rate_in)


def resample(x: np.ndarray, rate_in: int, rate_out: int, cancelled: Callable[[], bool] | None = None) -> np.ndarray:
    """Resample (frames × channels) audio by ideal band-limited interpolation.

    This evaluates the Whittaker–Shannon sum over every input sample, with no windowing or periodic wrap-around:

        y(t) = Σ_k x[k] · sin(π·fc·(t − k)) / (π·(t − k))      t in input samples

    where fc = min(1, rate_out / rate_in): a brick-wall low-pass at the lower of the two Nyquist frequencies,
    which also removes anything that would alias when going down. Samples outside the file count as silence.

    Computing it directly takes frames² operations, so it's rearranged without approximation. Splitting the sine,
    sin(π·fc·(t − k)) = sin(π·fc·t)·cos(π·fc·k) − cos(π·fc·t)·sin(π·fc·k), leaves two sums of the form
    Σ_k b[k] / (t − k). With t − k = j + φ (j whole, 0 ≤ φ < 1), terms with |j| < NEAR are added directly; for
    the rest 1/(j + φ) = Σ_r (−φ)^r / j^(r+1), and each power is an exact linear convolution done by FFT. The
    result matches the direct sum to float64 rounding.

    Raises Cancelled if `cancelled` returns True while it runs.
    """
    if rate_in == rate_out:
        return x.copy()
    frames, channels = x.shape
    g = math.gcd(rate_in, rate_out)
    up, down = rate_out // g, rate_in // g
    fc_num, fc_den = (up, down) if up < down else (1, 1)
    fc = fc_num / fc_den

    m = resampled_length(frames, rate_in, rate_out)
    position = np.arange(m, dtype=np.int64) * down  # output time × up, in input samples
    q = position // up                               # whole part of each output time
    phi = (position % up) / up                       # fractional part
    cos_t, sin_t = cos_sin_pi(position * fc_num, fc_den * up)
    cos_k, sin_k = cos_sin_pi(np.arange(frames, dtype=np.int64) * fc_num, fc_den)

    # Rows: x·cos(π·fc·k) and x·sin(π·fc·k) for each channel (rows keep each FFT on contiguous memory).
    b = np.empty((2 * channels, frames))
    b[0::2] = x.T * cos_k
    b[1::2] = x.T * sin_k

    # Near: j = q − k in (−NEAR, NEAR), in blocks of outputs. Padding with NEAR zeros each side keeps every k in
    # range; window i of `windows` holds padded[i : i + 2·NEAR − 1], which is k = q + NEAR − 1 down to q − NEAR + 1
    # for i = q + 1, i.e. j = −NEAR + 1 up to NEAR − 1 after reversing.
    padded = np.zeros((2 * channels, frames + 2 * NEAR))
    padded[:, NEAR:NEAR + frames] = b
    windows = np.lib.stride_tricks.sliding_window_view(padded, 2 * NEAR - 1, axis=1)[:, :, ::-1]
    js = np.arange(-NEAR + 1, NEAR)
    total = np.empty((2 * channels, m))

    def near_part(bounds: tuple[int, int]) -> None:
        for start in range(*bounds, NEAR_BLOCK):
            if cancelled and cancelled():
                raise Cancelled
            block = slice(start, min(start + NEAR_BLOCK, bounds[1]))
            offsets = js + phi[block, None]
            offsets[offsets == 0] = np.inf  # t = k exactly: that term is added at the end
            total[:, block] = np.einsum("cbj,bj->cb", windows[:, q[block] + 1], 1 / offsets)

    parallel(near_part, ranges(m, NEAR_BLOCK))

    # Far: |j| ≥ NEAR, as circular convolutions long enough (≥ 2·frames − 1) that nothing wraps around. Each row
    # is its own convolution, so the rows run side by side, along with the next term's kernel. Each row keeps its
    # buffers from one term to the next, which saves the system handing out fresh memory each time.
    if frames > NEAR:
        size = fast_length(2 * frames - 1)
        offsets = np.arange(NEAR, frames, dtype=np.float64)
        horner = np.zeros((2 * channels, m))
        minus_phi = -phi
        products = np.empty((2 * channels, size // 2 + 1), dtype=np.complex128)
        convolved = np.empty((2 * channels, size))

        def powers(r: int) -> np.ndarray:  # offsets ** −(r + 1), in pieces side by side
            exponent = -(r + 1)

            def piece(values: np.ndarray, out: np.ndarray) -> None:
                out[...] = values ** exponent  # as `**` does it on the whole, which treats −1 specially

            return elementwise(piece, offsets)

        def far_task(task: tuple) -> np.ndarray | None:
            kind, value = task
            if kind == "kernel":
                r, power = value
                kernel = np.zeros(size)
                kernel[NEAR:frames] = power
                kernel[size - frames + 1:size - NEAR + 1] = ((-1) ** (r + 1) * power)[::-1]
                return np.fft.rfft(kernel)
            if kind == "spectrum":
                return np.fft.rfft(value, size)
            row, transform = value
            horner[row] *= minus_phi
            np.multiply(spectrum[row], transform, out=products[row])
            np.fft.irfft(products[row], size, out=convolved[row])
            horner[row] += convolved[row][q]
            return None

        *spectrum, transform = parallel(far_task, [*(("spectrum", row) for row in b),
                                                    ("kernel", (TERMS - 1, powers(TERMS - 1)))])
        for r in reversed(range(TERMS)):
            if cancelled and cancelled():
                raise Cancelled
            tasks = [("row", (row, transform)) for row in range(2 * channels)]
            if r > 0:
                tasks.append(("kernel", (r - 1, powers(r - 1))))
            transform = parallel(far_task, tasks)[-1]
        del spectrum, transform, products, convolved
        total += horner

    y = ((sin_t * total[0::2] - cos_t * total[1::2]) / np.pi).T
    exact = phi == 0  # output times that fall on an input sample: the k = t term is fc·x[k]
    y[exact] += fc * x[q[exact]]
    return np.ascontiguousarray(y)


SOXR_QUALITIES = ("VHQ", "HQ", "MQ", "LQ", "QQ")  # soxr's presets, best first


def resample_soxr(x: np.ndarray, rate_in: int, rate_out: int, quality: str,
                  cancelled: Callable[[], bool] | None = None) -> np.ndarray:
    """Resample (frames × channels) audio with soxr (libsoxr), at one of SOXR_QUALITIES: much faster than
    `resample`, but not exact.

    soxr's filters are linear-phase, so nothing moves in time, but they roll off before the lower Nyquist frequency
    rather than at it. Against `resample`, 96 kHz music taken to 44.1 kHz differs by about −145 dB (VHQ),
    −127 dB (HQ) or −78 dB (MQ) of its energy below 16 kHz, and LQ and QQ by more; at every preset the top kHz
    below Nyquist, which soxr leaves out, differs by about −55 dB.

    The output has exactly as many frames as `resample` gives (see resampled_length). soxr rounds its length to
    the nearest frame rather than up, so the input is padded with silence first, as `resample` counts samples
    outside the file. Raises Cancelled if `cancelled` returns True before or after the conversion, which can't be
    stopped part way (it takes about a second for a long song).
    """
    if quality not in SOXR_QUALITIES:
        raise ValueError(f"unknown soxr quality {quality!r}")
    if rate_in == rate_out:
        return x.copy()
    if cancelled and cancelled():
        raise Cancelled
    frames, channels = x.shape
    padded = np.zeros((frames + math.ceil(2 * rate_in / rate_out), channels))
    padded[:frames] = x
    y = soxr.resample(padded, rate_in, rate_out, quality)
    if cancelled and cancelled():
        raise Cancelled
    return np.ascontiguousarray(y[:resampled_length(frames, rate_in, rate_out)], dtype=np.float64)
