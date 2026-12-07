import numpy as np
import pytest

from dsp.eq.smoothing import bulk_delay, delayed, octave_smooth


def test_no_smoothing_leaves_the_values_as_they_are():
    values = np.random.default_rng(1).uniform(0, 1, 100)
    smoothed = octave_smooth(values, None)
    assert np.array_equal(smoothed, values) and smoothed is not values


@pytest.mark.parametrize("fraction", [1 / 3, 1 / 12])
def test_each_bin_is_the_mean_of_its_band(fraction):
    values = np.random.default_rng(2).uniform(0, 1, 5000) + 1j * np.random.default_rng(3).uniform(0, 1, 5000)
    smoothed = octave_smooth(values, fraction)
    for k in (0, 1, 7, 100, 2345, 4999):
        low, high = k * 2 ** (-fraction / 2), k * 2 ** (fraction / 2)
        band = [i for i in range(len(values)) if low - 1e-9 <= i <= high + 1e-9] or [k]
        assert smoothed[k] == pytest.approx(np.mean(values[band]))


def test_a_constant_stays_constant():
    assert np.allclose(octave_smooth(np.full(1000, 3.0), 1 / 6), 3.0)


@pytest.mark.parametrize("lag, sign", [(37, 1), (-120, 1), (0, -1), (511, -1)])
def test_the_delay_is_where_the_correlation_peaks_in_either_polarity(lag, sign):
    frame = 1024
    x = np.fft.rfft(np.random.default_rng(4).normal(0, 1, frame))
    reference = sign * delayed(x, frame, lag)
    cross = x.conj() * reference
    assert bulk_delay(cross, frame) == lag
    assert np.allclose(delayed(cross, frame, -lag), sign * np.abs(x) ** 2)
