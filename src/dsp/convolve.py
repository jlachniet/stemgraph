"""Filtering audio with a long impulse response, by FFT convolution. No Qt."""

from collections.abc import Callable

import numpy as np

from dsp.audio import Cancelled
from dsp.parallel import WORKERS, parallel
from dsp.resampler import fast_length

MIN_SIZE = 1 << 14  # the shortest FFT, so that a short response isn't applied a few samples at a time


def convolve_same(x: np.ndarray, h: np.ndarray, delay: int,
                  cancelled: Callable[[], bool] | None = None) -> np.ndarray:
    """(frames, channels) audio `x` filtered by the impulse response `h`, each channel on its own, and moved `delay`
    samples earlier: y[n] = Σ h[m]·x[n + delay − m], for each of x's frames. So a response whose delay is `delay`
    leaves the audio in time, and the result is as long as x. `x` is left alone.

    Raises Cancelled if `cancelled` returns True while it runs."""
    taps = len(h)
    size = fast_length(max(2 * taps, MIN_SIZE))
    block = size - taps + 1
    spectrum = np.fft.rfft(h, size)[:, None]
    y = np.zeros_like(x, dtype=np.float64)

    def filtered(start: int) -> np.ndarray:
        segment = x[start:start + block]
        return np.fft.irfft(np.fft.rfft(segment, size, axis=0) * spectrum, size, axis=0)[:len(segment) + taps - 1]

    starts = range(0, len(x), block)
    batch = 2 * WORKERS
    for first in range(0, len(starts), batch):
        if cancelled and cancelled():
            raise Cancelled
        group = starts[first:first + batch]
        for start, part in zip(group, parallel(filtered, group), strict=True):
            low, high = max(start - delay, 0), min(start - delay + len(part), len(x))
            if low < high:
                y[low:high] += part[low - start + delay:high - start + delay]
    return y
