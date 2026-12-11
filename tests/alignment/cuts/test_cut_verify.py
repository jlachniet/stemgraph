"""Whether moving a piece of a stem is heard in its residual (see verify.gain)."""

import math

import numpy as np

from alignment.cuts.verify import Span, gain
from alignment.lag.search import shift

FRAMES = 3 * 44100


def filtered(x: np.ndarray, low: float, high: float) -> np.ndarray:
    """x with only the frequencies from `low` to `high`, as shares of the rate, kept."""
    spectrum = np.fft.rfft(x, axis=0)
    share = np.arange(len(spectrum)) / (2 * (len(spectrum) - 1))
    spectrum[(share < low) | (share > high)] = 0
    return np.fft.irfft(spectrum, len(x), axis=0)


def noise(seed: int) -> np.ndarray:
    return np.random.default_rng(seed).normal(size=(FRAMES, 2))


def test_a_move_that_fits_some_frequencies_and_not_others_is_no_better_fit():
    stem = noise(1)
    mix = filtered(stem, 0, 0.05) + filtered(shift(stem, 30)[:FRAMES], 0.05, 0.5)
    assert gain(stem, mix, Span(0, FRAMES, 0.0), 30.0, 1).heard == -math.inf
    assert gain(stem, mix, Span(0, FRAMES, 30.0), 0.0, 1).heard == -math.inf


def test_a_quiet_stem_put_in_place_is_heard_where_it_is_loud():
    stem = filtered(noise(1), 0.2, 0.5)
    mix = stem + 20 * filtered(noise(2), 0, 0.05)
    found = gain(stem, mix, Span(0, FRAMES, 5000.0), 0.0, 1)
    assert found.total < 0.5 and found.heard > 3


def test_an_empty_piece_is_not_heard_wherever_it_goes():
    stem = noise(1)
    assert gain(stem, stem, Span(100, 100, 0.0), 3.5, 1).heard == -math.inf
