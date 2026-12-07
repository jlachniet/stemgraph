import numpy as np
import pytest

from dsp.audio import Cancelled
from dsp.convolve import convolve_same


@pytest.mark.parametrize("delay", [0, 7, 99])
def test_it_is_the_full_convolution_moved_earlier_and_cut_to_the_audio(delay):
    rng = np.random.default_rng(1)
    x, h = rng.normal(0, 1, (50000, 2)), rng.normal(0, 1, 100)  # several blocks
    full = np.column_stack([np.convolve(x[:, c], h) for c in range(2)])
    assert np.allclose(convolve_same(x, h, delay), full[delay:delay + len(x)])


def test_a_delayed_impulse_with_that_delay_leaves_the_audio_as_it_is():
    x = np.random.default_rng(2).normal(0, 1, (3000, 2))
    h = np.zeros(64)
    h[20] = 1
    before = x.copy()
    assert np.allclose(convolve_same(x, h, 20), x, atol=1e-12)
    assert np.array_equal(x, before)


def test_cancelling_stops_it():
    with pytest.raises(Cancelled):
        convolve_same(np.zeros((1000, 2)), np.ones(10), 0, lambda: True)
