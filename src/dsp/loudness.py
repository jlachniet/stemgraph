"""Integrated loudness, as ITU-R BS.1770 measures it (LUFS). No Qt.

The K-weighting filter is the standard's two biquads, a high shelf and a high-pass, designed for any rate by the
bilinear transform from analog prototypes that give the standard's 48 kHz coefficients exactly (as libebur128 does).
"""

import math
from collections.abc import Callable

import numpy as np

from dsp.convolve import convolve_same

BLOCK = 0.4  # in seconds: the gating blocks
HOP = 0.1  # in seconds: the step between blocks, for 75% overlap
ABSOLUTE_GATE = -70.0  # in LUFS
RELATIVE_GATE = -10.0  # in LU, below the loudness of the blocks the absolute gate keeps
OFFSET = -0.691  # makes a 997 Hz sine in one channel read as its RMS level in dB
RESPONSE = 0.25  # in seconds: at least this much of the filter's impulse response is kept; the rest is negligible


def _biquads(rate: int) -> list[tuple[tuple[float, float, float], tuple[float, float, float]]]:
    """The K-weighting filter's two stages at `rate`, as (b, a) coefficients with a[0] = 1."""
    k = math.tan(math.pi * 1681.974450955533 / rate)
    q = 0.7071752369554196
    vh = 10 ** (3.999843853973347 / 20)
    vb = vh ** 0.4996667741545416
    a0 = 1 + k / q + k * k
    shelf = ((vh + vb * k / q + k * k) / a0, 2 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0), \
        (1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0)
    k = math.tan(math.pi * 38.13547087602444 / rate)
    q = 0.5003270373238773
    a0 = 1 + k / q + k * k
    high_pass = (1.0, -2.0, 1.0), (1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0)
    return [shelf, high_pass]


def k_weighting(rate: int) -> np.ndarray:
    """The K-weighting filter's impulse response at `rate`, long enough that what's cut off is negligible."""
    size = 1 << math.ceil(math.log2(RESPONSE * rate))
    z = np.exp(-2j * np.pi * np.fft.rfftfreq(size))  # z⁻¹ on the unit circle
    response = np.ones_like(z)
    for b, a in _biquads(rate):
        response *= (b[0] + b[1] * z + b[2] * z * z) / (a[0] + a[1] * z + a[2] * z * z)
    return np.fft.irfft(response, size)


def _lufs(power: np.ndarray | float) -> np.ndarray | float:
    return OFFSET + 10 * np.log10(power)


def integrated_loudness(x: np.ndarray, rate: int, cancelled: Callable[[], bool] | None = None) -> float | None:
    """The integrated loudness of (frames, channels) audio `x` in LUFS, each channel weighted alike, or None if it's
    silent (all of it below the absolute gate). Audio shorter than a block is measured as one block.

    Raises Cancelled if `cancelled` returns True while it runs."""
    if not len(x):
        return None
    y = convolve_same(x, k_weighting(rate), 0, cancelled)
    summed = np.concatenate(([0.0], np.cumsum(np.sum(y * y, axis=1))))
    block = min(round(BLOCK * rate), len(x))
    starts = np.arange(0, len(x) - block + 1, round(HOP * rate))
    power = (summed[starts + block] - summed[starts]) / block
    with np.errstate(divide="ignore"):
        loudness = _lufs(power)
    power = power[loudness > ABSOLUTE_GATE]
    if not len(power):
        return None
    power = power[_lufs(power) > _lufs(power.mean()) + RELATIVE_GATE]
    return float(_lufs(power.mean()))
