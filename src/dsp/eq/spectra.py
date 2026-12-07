"""The long-term power spectra of two signals and their cross spectrum, by Welch's method."""

import math
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from dsp.audio import Cancelled
from dsp.parallel import parallel

# 32768-sample frames at 44.1 and 48 kHz: bins 1.3 to 1.5 Hz apart, so that even 1/24 octave is a few bins wide from
# about 100 Hz up. Other rates scale the frame to last about as long (see analysis_frame).
FRAME = 32768
FRAME_RATE = 48000
BLOCK_FRAMES = 16  # frames per piece of work, which bounds the memory each worker's spectra take


@dataclass(frozen=True)
class Spectra:
    """Sums over every frame and both channels, one per rfft bin of a frame."""
    target: np.ndarray  # |X|², of the audio being matched
    reference: np.ndarray  # |R|²
    cross: np.ndarray | None  # conj(X)·R, if asked for
    frame: int


def analysis_frame(rate: int) -> int:
    """The frame length at `rate`: FRAME scaled by the power of two nearest rate/FRAME_RATE."""
    return FRAME * 2 ** max(0, round(math.log2(rate / FRAME_RATE)))


def cross_spectra(x: np.ndarray, reference: np.ndarray, frame: int, cross: bool,
                  cancelled: Callable[[], bool] | None = None) -> Spectra:
    """The spectra of (frames, 2) audio `x` and `reference` over the part they share (the shorter one's length), in
    Hann-windowed frames at 50% overlap. Every sample is in two frames, those at the ends padded with silence.

    Raises Cancelled if `cancelled` returns True while it runs."""
    frames = min(len(x), len(reference))
    x, reference = x[:frames], reference[:frames]
    hop = frame // 2
    count = max(1, -(-frames // hop))
    window = 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(frame) / frame)

    def piece(first: int) -> tuple:
        if cancelled and cancelled():
            raise Cancelled
        last = min(first + BLOCK_FRAMES, count)
        spectra = [np.fft.rfft(_frames(signal, first, last, hop) * window) for signal in (x, reference)]
        powers = [np.einsum("fcb,fcb->b", s.real, s.real) + np.einsum("fcb,fcb->b", s.imag, s.imag)
                  for s in spectra]
        products = np.einsum("fcb,fcb->b", spectra[0].conj(), spectra[1]) if cross else None
        return powers[0], powers[1], products

    pieces = parallel(piece, range(0, count, BLOCK_FRAMES))
    target, ref = sum(p[0] for p in pieces), sum(p[1] for p in pieces)
    products = sum(p[2] for p in pieces) if cross else None
    return Spectra(target, ref, products, frame)


def _frames(signal: np.ndarray, first: int, last: int, hop: int) -> np.ndarray:
    """Frames first … last − 1 of `signal`, as (frames, channels, 2·hop). Frame f starts at sample (f − 1)·hop."""
    start, stop = (first - 1) * hop, last * hop
    segment = np.zeros((stop - start, signal.shape[1]))
    low, high = max(start, 0), min(stop, len(signal))
    if low < high:
        segment[low - start:high - start] = signal[low:high]
    return np.lib.stride_tricks.sliding_window_view(segment, 2 * hop, axis=0)[::hop]
