"""Helpers the EQ tests share: noise to match, filters to give it, and its level in a band."""

import numpy as np

from dsp import audio
from dsp.convolve import convolve_same


def white(seconds: float, seed: int = 1) -> np.ndarray:
    """Seeded stereo white noise at audio.RATE."""
    return np.random.default_rng(seed).normal(0, 0.1, (int(seconds * audio.RATE), 2))


def filtered(x: np.ndarray, h: np.ndarray, lag: int = 0) -> np.ndarray:
    """x through the causal filter h, then moved `lag` samples later (cut to x's length)."""
    y = convolve_same(x, np.asarray(h, dtype=np.float64), 0)
    return np.roll(y, lag, axis=0) if lag else y


def lowpass(cutoff: float, taps: int = 255) -> np.ndarray:
    """A windowed-sinc low-pass at `cutoff` Hz, delayed by half its length."""
    n = np.arange(taps) - taps // 2
    return 2 * cutoff / audio.RATE * np.sinc(2 * cutoff / audio.RATE * n) * np.hanning(taps)


def band_db(y: np.ndarray, reference: np.ndarray, edges) -> list[float]:
    """How much louder y is than reference in each band between successive `edges` (Hz), in dB, over both
    channels."""
    frequencies = np.fft.rfftfreq(len(y), 1 / audio.RATE)
    powers = [np.sum(np.abs(np.fft.rfft(s, axis=0)) ** 2, axis=1) for s in (y, reference)]
    bands = [(frequencies >= low) & (frequencies < high) for low, high in zip(edges, edges[1:], strict=False)]
    return [10 * np.log10(powers[0][band].sum() / powers[1][band].sum()) for band in bands]


def residual_db(y: np.ndarray, reference: np.ndarray) -> float:
    """The power of reference − y relative to the reference's, in dB, leaving out a second at each end."""
    middle = slice(audio.RATE, -audio.RATE)
    return 10 * np.log10(np.sum((reference - y)[middle] ** 2) / np.sum(reference[middle] ** 2))
