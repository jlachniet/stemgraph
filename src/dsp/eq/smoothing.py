"""Fractional-octave smoothing of spectra, and the delay between two signals that their cross spectrum shows."""

import numpy as np


def octave_smooth(values: np.ndarray, fraction: float | None) -> np.ndarray:
    """The mean of `values` (one per rfft bin, real or complex) over a band `fraction` of an octave wide around each
    bin, from bin·2^(−fraction/2) to bin·2^(fraction/2), and never narrower than the bin itself. None leaves them as
    they are.

    The means come from running sums, so a band far quieter than everything below it loses its precision: one
    120 dB or more below the total is taken as silence (see response.SILENT)."""
    if fraction is None:
        return values.copy()
    bins = np.arange(len(values))
    half = 2.0 ** (fraction / 2)
    low = np.minimum(np.ceil(bins / half).astype(int), bins)
    high = np.minimum(np.maximum(np.floor(bins * half).astype(int), bins), len(values) - 1)
    sums = np.concatenate(([0], np.cumsum(values)))
    return (sums[high + 1] - sums[low]) / (high - low + 1)


def bulk_delay(cross: np.ndarray, frame: int) -> int:
    """How many samples later the reference is than the audio, as their cross spectrum conj(X)·R (rfft bins of
    `frame`) shows it: where their correlation peaks, from −frame/2 to frame/2 − 1. Either polarity counts."""
    correlation = np.fft.irfft(cross, frame)
    lag = int(np.argmax(np.abs(correlation)))
    return lag - frame if lag >= frame // 2 else lag


def delayed(cross: np.ndarray, frame: int, lag: int) -> np.ndarray:
    """A cross spectrum (rfft bins of `frame`) with the reference moved `lag` samples later, earlier if negative."""
    return cross * np.exp(-2j * np.pi * np.arange(len(cross)) * lag / frame)
