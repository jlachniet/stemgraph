"""What the fast drift search's stages B and C share: the file cut into windows, and the windows' correlations."""

import math

import numpy as np

from dsp.audio import Cancelled
from dsp.parallel import parallel
from dsp.resampler import fast_length

# Shared
TAPER = (0.7, 0.8)    # fractions of the Nyquist frequency over which the windowed correlations' weight falls to 0
ACTIVE = 1e-3         # a window is active if its energy is at least this fraction of the loud windows' (−30 dB)
LOUD = 90             # the percentile of window energies that counts as loud
BATCH = 16            # windows transformed together
QUALITY = "HQ"        # soxr's preset for the changes of speed the estimate works on


def energies(z: np.ndarray, window: int) -> np.ndarray:
    """The energy of each whole window of `window` frames of z, from its start."""
    count = len(z) // window
    blocks = z[:count * window].reshape(count, window, -1)
    return np.einsum("wfc,wfc->w", blocks, blocks)


def active_windows(energies: np.ndarray) -> np.ndarray:
    """The indices of the windows loud enough to measure."""
    loud = energies[energies > 0]
    if not len(loud):
        return np.zeros(0, dtype=np.int64)
    return np.flatnonzero(energies >= ACTIVE * np.percentile(loud, LOUD))


def window_size(frames: int, most: int) -> int:
    """`most`, or the largest power of 2 that fits four times in a shorter file."""
    return min(most, 1 << max(int(math.log2(max(frames // 4, 1))), 0))


def _spectra(z: np.ndarray, reference: np.ndarray, starts: np.ndarray, window: int, offset: int, reach: int,
             cancelled):
    """(size, batch firsts, task): task(first) is, for each window of `window` frames of z from starts[first:
    first + BATCH], its cross-spectrum of length `size` with the reference's frames start + offset − reach …
    start + offset + window + reach − 1 (silence outside the file), summed over channels. The inverse transform's
    entry d is the correlation at lag offset − reach + d, z's frame i meeting the reference's frame i + lag."""
    span = window + 2 * reach
    size = fast_length(span)
    channels = z.shape[1]

    def segment(start: int, channel: int) -> np.ndarray:
        found = np.zeros(span)
        low, high = max(start, 0), min(start + span, len(reference))
        if low < high:
            found[low - start:high - start] = reference[low:high, channel]
        return found

    def task(first: int) -> np.ndarray:
        if cancelled and cancelled():
            raise Cancelled
        chunk = starts[first:first + BATCH].tolist()
        spectrum = np.zeros((len(chunk), size // 2 + 1), dtype=np.complex128)
        for channel in range(channels):
            w = np.stack([z[s:s + window, channel] for s in chunk])
            segments = np.stack([segment(s + offset - reach, channel) for s in chunk])
            spectrum += np.fft.rfft(segments, size, axis=1) * np.conj(np.fft.rfft(w, size, axis=1))
        return spectrum

    return size, list(range(0, len(starts), BATCH)), task


def whiten(spectrum: np.ndarray, magnitude: np.ndarray, beta: float) -> np.ndarray:
    """spectrum / magnitude^β, 0 where the magnitude is 0."""
    if beta == 0:
        return spectrum
    scale = np.zeros_like(magnitude)
    np.power(magnitude, -beta, out=scale, where=magnitude > 0)
    return spectrum * scale


def _taper(bins: int) -> np.ndarray:
    """1 up to TAPER[0] of the Nyquist frequency, falling as a raised cosine to 0 at TAPER[1], over `bins` bins of a
    real transform."""
    f = np.linspace(0.0, 1.0, bins)
    t = np.clip((f - TAPER[0]) / (TAPER[1] - TAPER[0]), 0.0, 1.0)
    return 0.5 + 0.5 * np.cos(np.pi * t)


def correlations(z, reference, starts, window, offset, reach, betas, shared, cancelled) -> list[np.ndarray]:
    """Each window's correlation at lags offset − reach … offset + reach (see _spectra), (windows, 2·reach + 1), for
    each of `betas`: each cross-spectrum is divided by its own magnitude^β (after Donohue et al.'s PHAT-β), or with
    `shared`, by the sum of all their magnitudes^β. β = 0 is plain correlation and β = 1 the phase transform. The
    shared weighting is that of the whole file's phase transform where the windows line up, but unlike it doesn't
    grow as they line up better, so it scores different lines alike.

    The top of the band is tapered off (see TAPER): there _kernel interpolates inexactly, and soxr's changes of speed
    roll off and alias, while the phase transform would weight it as much as the rest. A zero-phase weighting
    leaves a pure delay's peak where it was."""
    size, firsts, task = _spectra(z, reference, starts, window, offset, reach, cancelled)
    taper = _taper(size // 2 + 1)
    outs = [np.empty((len(starts), 2 * reach + 1)) for _ in betas]
    total = None
    if shared and any(betas):
        total = sum(parallel(lambda first: np.abs(task(first)).sum(axis=0), firsts))

    def finish(first: int) -> None:
        spectrum = task(first)
        magnitude = total if total is not None else np.abs(spectrum)
        for out, beta in zip(outs, betas, strict=True):
            out[first:first + len(spectrum)] = np.fft.irfft(whiten(spectrum, magnitude, beta) * taper, size,
                                                            axis=1)[:, :2 * reach + 1]

    parallel(finish, firsts)
    return outs
