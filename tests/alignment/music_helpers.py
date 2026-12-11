"""Audio like music, for the alignment tests."""

import numpy as np

RATE = 44100


def music(rng, seconds: float, notes: int = 60) -> np.ndarray:
    """Something like a song: band-limited noise bursts ("notes") with sharp onsets and decays at random times, so
    that its envelopes have a shape, and a little noise between them."""
    frames = int(seconds * RATE)
    spectrum = np.fft.rfft(rng.standard_normal((frames, 2)), axis=0)
    f = np.linspace(0, 1, len(spectrum))[:, None]
    spectrum *= 1 / (1 + (f / 0.05) ** 2)  # mostly low, as music is
    tone = np.fft.irfft(spectrum, frames, axis=0)
    envelope = np.full(frames, 0.02)
    for start in rng.integers(0, frames, notes):
        length = int(rng.integers(RATE // 20, RATE // 2))
        stop = min(start + length, frames)
        envelope[start:stop] += np.exp(-np.arange(stop - start) / (length / 4))
    return tone * envelope[:, None] / np.abs(tone).max()
