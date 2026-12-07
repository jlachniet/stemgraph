import numpy as np
import pytest

from dsp.dynamics import limiter
from dsp.dynamics.limiter import Chain, gain_reduction, levels_db, output_levels, run, sliding_max
from dynamics_helpers import RATE, drive_to, drums


@pytest.mark.parametrize("width", [1, 2, 5, 66])
def test_sliding_max_is_the_maximum_of_each_window_ahead(width):
    v = np.random.default_rng(1).normal(size=500)
    assert np.array_equal(sliding_max(v, width), [v[n:n + width].max() for n in range(len(v))])


@pytest.mark.parametrize("threshold", [-12.0, -6.0, -1.0])
def test_limited_audio_never_goes_above_the_threshold(threshold):
    levels = levels_db(drums(5) * 8)
    limited = levels - gain_reduction(levels, threshold, RATE)
    assert limited.max() <= threshold + 1e-9 and limited.max() > threshold - 0.01


def test_audio_below_the_threshold_is_left_alone():
    x = drums(2)
    assert not gain_reduction(levels_db(x), 0.0, RATE).any()
    assert np.array_equal(run(x, Chain(0.0, 0.0, 0.0), RATE), x)


def test_the_limiter_turns_down_ahead_of_a_peak_and_lets_go_over_the_release():
    levels = np.full(RATE, -20.0)
    peak = RATE // 2
    levels[peak] = 0.0
    reduction = gain_reduction(levels, -10.0, RATE)
    lookahead = round(limiter.LOOKAHEAD * RATE)
    assert reduction[peak] == pytest.approx(10.0) and reduction[peak - lookahead + 1] > 0
    assert not reduction[:peak - lookahead + 1].any()
    later = peak + round(limiter.RELEASE * RATE)
    assert reduction[later] == pytest.approx(10 * np.exp(-1), rel=0.05)


def test_the_clipper_takes_the_peaks_past_the_ceiling_the_limiter_leaves():
    x = drums(5)
    y = run(x, Chain(drive_to(x, 9.0), -1.0, 4.0), RATE)
    ceiling = 10 ** (-1.0 / 20)
    assert np.abs(y).max() == ceiling
    assert np.sum(np.abs(y) == ceiling) > 100  # flattened peaks


def test_output_levels_are_those_of_the_audio_the_chain_makes():
    x = drums(5)
    chain = Chain(drive_to(x, 8.0), -0.5, 3.0)
    assert np.allclose(output_levels(levels_db(x), chain, RATE), levels_db(run(x, chain, RATE)), atol=1e-9)
